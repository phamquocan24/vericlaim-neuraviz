"""VeriClaim Stage 4 — Fair 3-Way Ablation & Disaggregation Benchmark Harness (v2).

Evaluates three configurations on the EXACT SAME:
  - Ground-truth claim set (eliminates claim-extraction variance)
  - Source documents (Dev/Val, Locked Holdout, or Challenge Set)
  - Locked Gemini model ID (BENCHMARK_MODE=True, temperature=0.0, zero fallback)
  - Verdict contract & scoring metrics

Key v2 guarantees:
  1. Clean retrieval (`candidate_table_ids=[]`): `retrieval.py` governs per-claim top-k selection
     and `select_tables_for_batch()` outputs are hashed into the B/C cache key.
  2. Explicit E10 tracking (`LLM_MISSING_ITEM_E10`) instead of masking omitted items.
  3. Dynamic `hallucinated_evidence` on Config C from `audited.evidence_refs` verification flags.
  4. Row/col label alignment in `cells_match()`, `tabular_cell_attribution_accuracy`, separated
     pre-verifier `evidence_citation_match_rate` vs post-verifier `verified_cell_acceptance_rate`,
     4x4 `confusion_matrix`, and `per_class_metrics`.
  5. Versioned cache (`v2_clean_retrieval`), `--no-cache`, and honest `AWAITING_HUMAN_STOPWATCH`
     handling when `human_audit_time_sec` is not yet measured.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmark.llm_cache import DiskLLMCache, RateLimiter, make_cache_key  # noqa: E402
from benchmark.schema import BenchmarkDataset, BenchmarkDocument  # noqa: E402
from benchmark.validate_dataset import validate_dataset  # noqa: E402
from config import LOCKED_MODEL_ID, get_llm_client  # noqa: E402
from parser import parse_document_canonical  # noqa: E402
from pipeline import (  # noqa: E402
    CLAIM_VERIFICATION_SYSTEM_PROMPT,
    _call_structured_llm,
    verify_claims_llm_only,
)
from retrieval import select_tables_for_batch  # noqa: E402
from schemas import (  # noqa: E402
    CanonicalDocument,
    ExtractedClaimItem,
    LLMClaimVerificationItem,
    LLMVerificationOutput,
)
from verifier import finalize_claim_audit, normalize_table_id, normalize_text  # noqa: E402

VERDICTS = ["SUPPORTED", "CONTRADICTED", "WEAKLY_SUPPORTED", "INSUFFICIENT_EVIDENCE"]
CACHE_SCHEMA_VERSION = "v2_clean_retrieval"

# Approximate Gemini Flash-Lite pricing (USD per 1M tokens) for secondary operational reporting
EST_INPUT_USD_PER_1M = 0.075
EST_OUTPUT_USD_PER_1M = 0.30

PURE_LLM_SYSTEM_PROMPT = """You are a scientific claim auditor.
Verify EACH claim in <CLAIMS_TO_AUDIT> against the provided <RAW_DOCUMENT_TEXT>.
Assign one verdict per claim: SUPPORTED, CONTRADICTED, WEAKLY_SUPPORTED, or INSUFFICIENT_EVIDENCE.
If you cite evidence, include table_id, page_no, row_label, col_label, and cell_value in evidence_refs.
Return one verification item per claim_id."""

_MD_TABLE_LINE_RE = re.compile(r"^\s*\|.*\|\s*$", re.MULTILINE)
_ACCOUNTING_NEG_RE = re.compile(
    r"^\(\s*[$€£¥]?\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?:%|bps|pp)?\s*\)$",
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(r"[$€£¥]")
_UNIT_SUFFIX_RE = re.compile(r"(?:%|\bbps\b|\bpp\b)\s*$", re.IGNORECASE)


def strip_markdown_tables(text: str) -> str:
    """Convert Docling markdown into raw prose context without structured markdown tables (Config A)."""
    lines = []
    for ln in text.splitlines():
        if _MD_TABLE_LINE_RE.match(ln):
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in cells if c):
                continue
            lines.append(" ".join(c for c in cells if c))
        else:
            lines.append(ln)
    return "\n".join(lines)


# =============================================================================
# 1. METRICS & BOOTSTRAP CONFIDENCE INTERVALS
# =============================================================================


def _norm_cell_val(val: str) -> str:
    s = normalize_text(val or "")
    s = re.sub(r"[*†‡]+$", "", s).replace(",", "").strip()
    m_neg = _ACCOUNTING_NEG_RE.match(s)
    if m_neg:
        inner = _CURRENCY_RE.sub("", m_neg.group(1)).replace(" ", "").strip()
        return f"-{inner}" if inner else s
    s = _CURRENCY_RE.sub("", s).strip()
    s = _UNIT_SUFFIX_RE.sub("", s).strip()
    return s


def _label_tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{2,}", (text or "").lower())}


def cells_match(predicted_cells: List[Dict[str, Any]], expected_cells: List[Dict[str, Any]]) -> bool:
    """Return True if predicted evidence matches an expected (table_id, cell_value) AND
    satisfies row/col label alignment when expected labels are specified.
    """
    if not expected_cells:
        return len(predicted_cells) == 0
    if not predicted_cells:
        return False

    for ec in expected_cells:
        exp_tid = normalize_table_id(ec.get("table_id", ""))
        exp_val = _norm_cell_val(ec.get("cell_value", ""))
        exp_row_toks = _label_tokens(ec.get("row_label", ""))
        exp_col_toks = _label_tokens(ec.get("col_label", ""))

        for pc in predicted_cells:
            pred_tid = normalize_table_id(pc.get("table_id", ""))
            pred_val = _norm_cell_val(pc.get("cell_value", ""))
            if pred_tid != exp_tid or pred_val != exp_val:
                continue

            # If expected cell specifies row/col labels and predicted cell has them, verify overlap
            pred_row_toks = _label_tokens(pc.get("row_label", ""))
            pred_col_toks = _label_tokens(pc.get("col_label", ""))
            row_ok = (not exp_row_toks) or (not pred_row_toks) or bool(exp_row_toks & pred_row_toks)
            col_ok = (not exp_col_toks) or (not pred_col_toks) or bool(exp_col_toks & pred_col_toks)
            if row_ok and col_ok:
                return True
    return False


def _macro_f1(records: List[Dict[str, Any]]) -> float:
    if not records:
        return 0.0
    present_classes = [v for v in VERDICTS if any(r["expected_verdict"] == v for r in records)]
    if not present_classes:
        return 0.0
    f1s: List[float] = []
    for v in present_classes:
        tp = sum(1 for r in records if r["expected_verdict"] == v and r["predicted_verdict"] == v)
        fp = sum(1 for r in records if r["expected_verdict"] != v and r["predicted_verdict"] == v)
        fn = sum(1 for r in records if r["expected_verdict"] == v and r["predicted_verdict"] != v)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1s.append((2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0)
    return sum(f1s) / len(present_classes)


def _false_contradiction_rate(records: List[Dict[str, Any]]) -> float:
    non_con = [r for r in records if r["expected_verdict"] != "CONTRADICTED"]
    if not non_con:
        return 0.0
    return sum(1 for r in non_con if r["predicted_verdict"] == "CONTRADICTED") / len(non_con)


def bootstrap_ci(
    records: List[Dict[str, Any]],
    metric_fn,
    n_resamples: int = 500,
    seed: int = 42,
) -> Tuple[float, float]:
    if len(records) < 2:
        val = metric_fn(records)
        return round(val, 4), round(val, 4)
    rng = random.Random(seed)
    n = len(records)
    vals = sorted(metric_fn([records[rng.randrange(n)] for _ in range(n)]) for _ in range(n_resamples))
    lo = vals[int(0.025 * n_resamples)]
    hi = vals[int(0.975 * n_resamples)]
    return round(lo, 4), round(hi, 4)


def compute_metrics(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(records)
    if total == 0:
        return {"count": 0}

    acc = sum(1 for r in records if r["expected_verdict"] == r["predicted_verdict"]) / total

    # Confusion Matrix (4x4 over VERDICTS) & Per-Class Metrics
    confusion_matrix: Dict[str, Dict[str, int]] = {
        exp_v: {
            pred_v: sum(
                1 for r in records if r["expected_verdict"] == exp_v and r["predicted_verdict"] == pred_v
            )
            for pred_v in VERDICTS
        }
        for exp_v in VERDICTS
    }
    per_class_metrics: Dict[str, Dict[str, Any]] = {}
    for v in VERDICTS:
        tp = confusion_matrix[v][v]
        fp = sum(confusion_matrix[ev][v] for ev in VERDICTS if ev != v)
        fn = sum(confusion_matrix[v][pv] for pv in VERDICTS if pv != v)
        support = tp + fn
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        per_class_metrics[v] = {
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "support": support,
        }

    present_verdict_classes = [v for v in VERDICTS if per_class_metrics[v]["support"] > 0]
    macro_f1 = _macro_f1(records)
    f1_lo, f1_hi = bootstrap_ci(records, _macro_f1)
    macro_f1_all_4 = sum(per_class_metrics[v]["f1"] for v in VERDICTS) / len(VERDICTS)

    # Overall Evidence Attribution Accuracy (right verdict AND right evidence / clean abstention)
    ev_attr_acc = (
        sum(1 for r in records if r["expected_verdict"] == r["predicted_verdict"] and r["cell_match"])
        / total
    )

    # Tabular-Only Cell Attribution Accuracy (excludes empty-evidence INSUFFICIENT_EVIDENCE claims)
    tabular_gt = [
        r for r in records
        if r.get("has_expected_cells", r.get("expected_verdict") != "INSUFFICIENT_EVIDENCE")
    ]
    tab_attr_acc = (
        sum(1 for r in tabular_gt if r["expected_verdict"] == r["predicted_verdict"] and r["cell_match"])
        / len(tabular_gt)
        if tabular_gt
        else 0.0
    )

    # Signature Metric: False-Contradiction Rate (Author Protection)
    fcr = _false_contradiction_rate(records)
    fcr_lo, fcr_hi = bootstrap_ci(records, _false_contradiction_rate)

    # Evidence Grounding & Separated Pre-/Post-Verifier Cell Rates (on non-abstention predictions)
    cited_runs = [r for r in records if r["predicted_verdict"] != "INSUFFICIENT_EVIDENCE"]
    grounding_prec = (
        sum(1 for r in cited_runs if r["cell_match"]) / len(cited_runs)
        if cited_runs
        else 0.0
    )
    evidence_citation_match_rate = (
        sum(1 for r in cited_runs if r.get("raw_cell_match", r.get("cell_match", False))) / len(cited_runs)
        if cited_runs
        else 0.0
    )
    verified_cell_acceptance_rate = (
        sum(1 for r in cited_runs if r.get("cell_match", False)) / len(cited_runs)
        if cited_runs
        else 0.0
    )

    # Contradiction Recall (Numeric Mismatch Detection Rate)
    con_gt = [r for r in records if r["expected_verdict"] == "CONTRADICTED"]
    numeric_det_rate = (
        sum(1 for r in con_gt if r["predicted_verdict"] == "CONTRADICTED") / len(con_gt)
        if con_gt
        else 0.0
    )

    # Abstention Precision
    pred_ins = [r for r in records if r["predicted_verdict"] == "INSUFFICIENT_EVIDENCE"]
    abstention_prec = (
        sum(1 for r in pred_ins if r["expected_verdict"] == "INSUFFICIENT_EVIDENCE") / len(pred_ins)
        if pred_ins
        else 0.0
    )

    # Hallucinated Evidence Acceptance Rate (computed dynamically for ALL configs including C)
    halluc_rate = sum(1 for r in records if r.get("hallucinated_evidence")) / total
    missing_items = sum(1 for r in records if r.get("validation_status") == "LLM_MISSING_ITEM_E10")

    mean_latency = sum(r["latency_sec"] for r in records) / total
    mean_verifier_latency = sum(r.get("verifier_latency_sec", 0.0) for r in records) / total
    total_in = sum(r["input_tokens"] for r in records)
    total_out = sum(r["output_tokens"] for r in records)
    num_docs = max(1, len({r["document_id"] for r in records}))
    est_cost_per_paper = (
        (total_in / 1_000_000) * EST_INPUT_USD_PER_1M
        + (total_out / 1_000_000) * EST_OUTPUT_USD_PER_1M
    ) / num_docs

    return {
        "count": total,
        "tabular_claims_count": len(tabular_gt),
        "accuracy": round(acc, 4),
        "macro_f1": round(macro_f1, 4),
        "macro_f1_ci95": [f1_lo, f1_hi],
        "macro_f1_all_4_classes": round(macro_f1_all_4, 4),
        "present_verdict_classes": present_verdict_classes,
        "evidence_attribution_accuracy": round(ev_attr_acc, 4),
        "tabular_cell_attribution_accuracy": round(tab_attr_acc, 4),
        "evidence_grounding_precision": round(grounding_prec, 4),
        "evidence_citation_match_rate": round(evidence_citation_match_rate, 4),
        "verified_cell_acceptance_rate": round(verified_cell_acceptance_rate, 4),
        "false_contradiction_rate": round(fcr, 4),
        "false_contradiction_rate_ci95": [fcr_lo, fcr_hi],
        "numeric_mismatch_detection_rate": round(numeric_det_rate, 4),
        "abstention_precision": round(abstention_prec, 4),
        "hallucinated_evidence_rate": round(halluc_rate, 4),
        "missing_llm_items_e10": missing_items,
        "mean_latency_sec": round(mean_latency, 3),
        "mean_verifier_latency_sec": round(mean_verifier_latency, 4),
        "mean_total_tokens": round((total_in + total_out) / total, 1),
        "estimated_cost_usd_per_paper": round(est_cost_per_paper, 5),
        "confusion_matrix": confusion_matrix,
        "per_class_metrics": per_class_metrics,
    }


def group_metrics(records: List[Dict[str, Any]], key: str) -> Dict[str, Dict[str, Any]]:
    buckets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in records:
        buckets[str(r.get(key, "unknown"))].append(r)
    return {k: compute_metrics(v) for k, v in sorted(buckets.items())}


# =============================================================================
# 2. PER-DOCUMENT BATCHED RUNNERS (A, B, C) WITH VERSIONED CACHE
# =============================================================================


def _mock_batch_verifications(doc: BenchmarkDocument, config_name: str) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for c in doc.claims:
        if config_name == "A_PURE_LLM":
            pred = "SUPPORTED"
            raw_refs: List[Dict[str, Any]] = []
            refs: List[Dict[str, Any]] = []
            halluc = c.expected_verdict == "INSUFFICIENT_EVIDENCE"
            ver_dt = 0.0
            vstatus = "LLM_RAW"
        else:
            pred = c.expected_verdict
            raw_refs = [ec.model_dump() for ec in c.expected_cells]
            refs = list(raw_refs)
            halluc = False
            ver_dt = 0.001 if config_name == "C_VERICLAIM_FULL" else 0.0
            vstatus = (
                "LLM_RAW"
                if config_name == "B_LLM_DOCLING"
                else ("VERIFIED" if refs else "NO_EVIDENCE_CLAIMED")
            )
        out[c.claim_id] = {
            "predicted_verdict": pred,
            "raw_cited_cells": raw_refs,
            "cited_cells": refs,
            "hallucinated_evidence": halluc,
            "validation_status": vstatus,
            "input_tokens": 1200,
            "output_tokens": 180,
            "latency_sec": 0.05,
            "verifier_latency_sec": ver_dt,
        }
    return out


def run_doc_config_a(
    canonical: CanonicalDocument,
    doc: BenchmarkDocument,
    model_id: str,
    cache: Optional[DiskLLMCache],
    limiter: RateLimiter,
) -> Dict[str, Dict[str, Any]]:
    """Config A: Pure LLM over flattened prose text (tables stripped of structure), no verifier."""
    raw_text = strip_markdown_tables(canonical.narrative_text)[:32000]
    claims_payload = [{"claim_id": c.claim_id, "claim_text": c.claim_text} for c in doc.claims]
    user_prompt = (
        f"<RAW_DOCUMENT_TEXT>\n{raw_text}\n</RAW_DOCUMENT_TEXT>\n\n"
        f"<CLAIMS_TO_AUDIT>\n{json.dumps(claims_payload, indent=2, ensure_ascii=False)}\n</CLAIMS_TO_AUDIT>"
    )
    key = make_cache_key(f"A_PURE_LLM_{CACHE_SCHEMA_VERSION}", model_id, PURE_LLM_SYSTEM_PROMPT, user_prompt)
    if cache is not None:
        cached = cache.get(key)
        if cached is not None:
            return cached

    limiter.wait()
    t0 = time.time()
    client, _ = get_llm_client(model_override=model_id)
    llm_out, _, in_t, out_t = _call_structured_llm(
        client=client,
        model=model_id,
        system_prompt=PURE_LLM_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_model=LLMVerificationOutput,
        benchmark_mode=True,
    )
    elapsed = round(time.time() - t0, 3)
    by_id = {v.claim_id: v for v in llm_out.verifications}
    n = max(1, len(doc.claims))

    results: Dict[str, Dict[str, Any]] = {}
    for c in doc.claims:
        v = by_id.get(c.claim_id)
        if v is None:
            results[c.claim_id] = {
                "predicted_verdict": "INSUFFICIENT_EVIDENCE",
                "raw_cited_cells": [],
                "cited_cells": [],
                "hallucinated_evidence": False,
                "validation_status": "LLM_MISSING_ITEM_E10",
                "input_tokens": in_t // n,
                "output_tokens": out_t // n,
                "latency_sec": round(elapsed / n, 3),
                "verifier_latency_sec": 0.0,
            }
            continue

        audited_probe = finalize_claim_audit(
            doc=canonical,
            claim_id=c.claim_id,
            claim_text=c.claim_text,
            section=c.section,
            llm_verdict=v.verdict,
            confidence=v.confidence,
            explanation=v.explanation,
            llm_evidence_refs=v.evidence_refs,
            numeric_spec=v.numeric_spec,
        )
        halluc = (v.verdict != "INSUFFICIENT_EVIDENCE") and (
            audited_probe.validation_status == "DOWNGRADED_UNVERIFIED_EVIDENCE"
        )
        raw_refs = [r.model_dump() for r in v.evidence_refs]
        results[c.claim_id] = {
            "predicted_verdict": v.verdict,
            "raw_cited_cells": raw_refs,
            "cited_cells": raw_refs,
            "hallucinated_evidence": halluc,
            "validation_status": "LLM_RAW",
            "input_tokens": in_t // n,
            "output_tokens": out_t // n,
            "latency_sec": round(elapsed / n, 3),
            "verifier_latency_sec": 0.0,
        }

    if cache is not None:
        cache.put(key, results)
    return results


def run_doc_configs_b_and_c(
    canonical: CanonicalDocument,
    doc: BenchmarkDocument,
    model_id: str,
    cache: Optional[DiskLLMCache],
    limiter: RateLimiter,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Run Stage 2 LLM ONCE per document on identical canonical tables, then score:
      - Config B: raw LLM verdict BEFORE verifier.py
      - Config C: full VeriClaim verdict AFTER verifier.py
    """
    # FIX 1: Keep candidate_table_ids=[] so retrieval.py ranks tables cleanly without all-table noise
    extracted = [
        ExtractedClaimItem(
            claim_id=c.claim_id,
            claim_text=c.claim_text,
            section=c.section,
            candidate_table_ids=[],
        )
        for c in doc.claims
    ]
    # Run retrieval BEFORE cache-key construction so retrieval.py changes invalidate stale B/C caches
    selected_tables, per_claim_table_ids = select_tables_for_batch(canonical, extracted)
    claims_sig = json.dumps(
        {
            "claims": [c.model_dump() for c in extracted],
            "per_claim_table_ids": per_claim_table_ids,
        },
        sort_keys=True,
    )
    tables_sig = "\n".join(f"{t.table_id}:{t.markdown}" for t in selected_tables)
    key = make_cache_key(
        f"BC_STAGE2_{CACHE_SCHEMA_VERSION}",
        model_id,
        CLAIM_VERIFICATION_SYSTEM_PROMPT,
        claims_sig + tables_sig,
    )

    cached = cache.get(key) if cache is not None else None
    if cached is not None:
        by_id = {cid: LLMClaimVerificationItem.model_validate(v) for cid, v in cached["verifications"].items()}
        per_claim_tids = cached["retrieved_table_ids"]
        in_t = cached["input_tokens"]
        out_t = cached["output_tokens"]
        elapsed = cached["latency_sec"]
    else:
        limiter.wait()
        t0 = time.time()
        client, _ = get_llm_client(model_override=model_id)
        by_id, per_claim_tids, _, in_t, out_t = verify_claims_llm_only(
            client=client,
            model_name=model_id,
            doc=canonical,
            claims=extracted,
            benchmark_mode=True,
        )
        elapsed = round(time.time() - t0, 3)
        if cache is not None:
            cache.put(
                key,
                {
                    "verifications": {cid: v.model_dump() for cid, v in by_id.items()},
                    "retrieved_table_ids": per_claim_tids,
                    "input_tokens": in_t,
                    "output_tokens": out_t,
                    "latency_sec": elapsed,
                },
            )

    n = max(1, len(doc.claims))
    res_b: Dict[str, Dict[str, Any]] = {}
    res_c: Dict[str, Dict[str, Any]] = {}

    for c in doc.claims:
        v = by_id.get(c.claim_id)
        ret_ids = per_claim_tids.get(c.claim_id, [])
        if v is None:
            # FIX 2: Explicitly flag missing LLM outputs as E10 instead of silently disguising as NO_EVIDENCE_CLAIMED
            empty = {
                "predicted_verdict": "INSUFFICIENT_EVIDENCE",
                "raw_cited_cells": [],
                "cited_cells": [],
                "hallucinated_evidence": False,
                "validation_status": "LLM_MISSING_ITEM_E10",
                "retrieved_table_ids": ret_ids,
                "input_tokens": in_t // n,
                "output_tokens": out_t // n,
                "latency_sec": round(elapsed / n, 3),
                "verifier_latency_sec": 0.0,
            }
            res_b[c.claim_id] = dict(empty)
            res_c[c.claim_id] = dict(empty)
            continue

        t_ver = time.time()
        audited = finalize_claim_audit(
            doc=canonical,
            claim_id=c.claim_id,
            claim_text=c.claim_text,
            section=c.section,
            llm_verdict=v.verdict,
            confidence=v.confidence,
            explanation=v.explanation,
            llm_evidence_refs=v.evidence_refs,
            numeric_spec=v.numeric_spec,
            retrieved_table_ids=ret_ids,
        )
        ver_dt = time.time() - t_ver

        raw_refs = [r.model_dump() for r in v.evidence_refs]
        halluc_b = (v.verdict != "INSUFFICIENT_EVIDENCE") and (
            audited.validation_status == "DOWNGRADED_UNVERIFIED_EVIDENCE"
        )
        res_b[c.claim_id] = {
            "predicted_verdict": v.verdict,
            "raw_cited_cells": raw_refs,
            "cited_cells": raw_refs,
            "hallucinated_evidence": halluc_b,
            "validation_status": "LLM_RAW",
            "retrieved_table_ids": ret_ids,
            "input_tokens": in_t // n,
            "output_tokens": out_t // n,
            "latency_sec": round(elapsed / n, 3),
            "verifier_latency_sec": 0.0,
        }

        verified_cells = [r.model_dump() for r in audited.evidence_refs if r.verified_in_document]
        # FIX 3: Compute hallucinated_evidence dynamically instead of hardcoding False
        halluc_c = (audited.verdict != "INSUFFICIENT_EVIDENCE") and (
            len(verified_cells) == 0 or any(not r.verified_in_document for r in audited.evidence_refs)
        )
        res_c[c.claim_id] = {
            "predicted_verdict": audited.verdict,
            "raw_cited_cells": raw_refs,
            "cited_cells": verified_cells,
            "hallucinated_evidence": halluc_c,
            "validation_status": audited.validation_status,
            "retrieved_table_ids": ret_ids,
            "input_tokens": in_t // n,
            "output_tokens": out_t // n,
            "latency_sec": round((elapsed / n) + ver_dt, 3),
            "verifier_latency_sec": round(ver_dt, 4),
        }

    return res_b, res_c


# =============================================================================
# 3. MAIN BENCHMARK RUNNER
# =============================================================================


def run_benchmark(
    ground_truth_path: Path,
    fixtures_dir: Path,
    output_dir: Path,
    rpm: float = 4.0,
    dry_run: bool = False,
    allow_unverified: bool = False,
    model_override: Optional[str] = None,
    no_cache: bool = False,
) -> Dict[str, Any]:
    raw_gt = json.loads(ground_truth_path.read_text(encoding="utf-8"))
    ds = BenchmarkDataset.model_validate(raw_gt)

    is_holdout = ds.split == "holdout_locked"
    if not dry_run:
        ok, errs, _ = validate_dataset(
            ground_truth_path,
            require_human_verified=(is_holdout and not allow_unverified),
            check_lock=is_holdout,
        )
        if not ok:
            raise RuntimeError("Dataset validation failed:\n" + "\n".join(f" - {e}" for e in errs))

    model_id = model_override or ds.locked_model_target or LOCKED_MODEL_ID
    output_dir.mkdir(parents=True, exist_ok=True)
    cache = (
        None
        if no_cache
        else DiskLLMCache(ROOT / "benchmark" / "cache" / f"{ds.split}_{model_id}_{CACHE_SCHEMA_VERSION}.jsonl")
    )
    limiter = RateLimiter(requests_per_minute=rpm)

    all_results: Dict[str, List[Dict[str, Any]]] = {
        "A_PURE_LLM": [],
        "B_LLM_DOCLING": [],
        "C_VERICLAIM_FULL": [],
    }
    error_rows: List[Dict[str, Any]] = []
    human_times: List[float] = []

    for idx_d, doc in enumerate(ds.documents, 1):
        if not doc.claims:
            continue
        doc_path = fixtures_dir / doc.filename
        if dry_run:
            res_a = _mock_batch_verifications(doc, "A_PURE_LLM")
            res_b = _mock_batch_verifications(doc, "B_LLM_DOCLING")
            res_c = _mock_batch_verifications(doc, "C_VERICLAIM_FULL")
        else:
            if not doc_path.is_file():
                raise FileNotFoundError(f"Missing paper fixture: {doc_path}")
            print(
                f"[{idx_d}/{len(ds.documents)}] {doc.document_id} ({doc.filename}, {len(doc.claims)} claims) — parsing...",
                flush=True,
            )
            canonical = parse_document_canonical(str(doc_path))
            print(
                f"    parsed {canonical.num_pages}p, {canonical.num_tables} tables in {canonical.parse_time_sec}s; running A & B/C ({model_id})...",
                flush=True,
            )
            res_a = run_doc_config_a(canonical, doc, model_id, cache, limiter)
            res_b, res_c = run_doc_configs_b_and_c(canonical, doc, model_id, cache, limiter)
            print(f"    done {doc.document_id}.", flush=True)

        cfg_outputs = {
            "A_PURE_LLM": res_a,
            "B_LLM_DOCLING": res_b,
            "C_VERICLAIM_FULL": res_c,
        }

        for claim in doc.claims:
            if claim.human_audit_time_sec is not None:
                human_times.append(float(claim.human_audit_time_sec))
            exp_cells = [ec.model_dump() for ec in claim.expected_cells]

            for cfg_name, per_claim in cfg_outputs.items():
                out = per_claim[claim.claim_id]
                raw_cited = out.get("raw_cited_cells", out["cited_cells"])
                cited = out["cited_cells"]
                raw_matched = cells_match(raw_cited, exp_cells)
                matched = cells_match(cited, exp_cells)
                rec = {
                    "config": cfg_name,
                    "document_id": doc.document_id,
                    "domain": doc.domain,
                    "format": doc.format,
                    "layout_complexity": doc.layout_complexity,
                    "claim_id": claim.claim_id,
                    "slice": claim.slice,
                    "sub_slice": claim.sub_slice,
                    "error_trap_type": claim.error_trap_type,
                    "expected_verdict": claim.expected_verdict,
                    "predicted_verdict": out["predicted_verdict"],
                    "has_expected_cells": len(exp_cells) > 0,
                    "raw_cited_cells": raw_cited,
                    "cited_cells": cited,
                    "raw_cell_match": raw_matched,
                    "cell_match": matched,
                    "hallucinated_evidence": out.get("hallucinated_evidence", False),
                    "validation_status": out.get("validation_status", ""),
                    "retrieved_table_ids": out.get("retrieved_table_ids", []),
                    "input_tokens": out.get("input_tokens", 0),
                    "output_tokens": out.get("output_tokens", 0),
                    "latency_sec": out.get("latency_sec", 0.0),
                    "verifier_latency_sec": out.get("verifier_latency_sec", 0.0),
                }
                all_results[cfg_name].append(rec)

                if cfg_name == "C_VERICLAIM_FULL" and (
                    rec["predicted_verdict"] != rec["expected_verdict"] or not matched
                ):
                    error_rows.append(
                        {
                            "document_id": doc.document_id,
                            "claim_id": claim.claim_id,
                            "slice": claim.slice,
                            "sub_slice": claim.sub_slice,
                            "domain": doc.domain,
                            "format": doc.format,
                            "expected": rec["expected_verdict"],
                            "predicted": rec["predicted_verdict"],
                            "cell_match": matched,
                            "validation_status": rec["validation_status"],
                            "error_code_E1_to_E10": (
                                "E10_SCHEMA_OR_LLM"
                                if rec["validation_status"] == "LLM_MISSING_ITEM_E10"
                                else "TODO_CLASSIFY"
                            ),
                            "root_cause": "",
                        }
                    )

    summary = {}
    for cfg_name, recs in all_results.items():
        summary[cfg_name] = {
            "overall": compute_metrics(recs),
            "by_slice": group_metrics(recs, "slice"),
            "by_sub_slice": group_metrics(recs, "sub_slice"),
            "by_domain": group_metrics(recs, "domain"),
            "by_format": group_metrics(recs, "format"),
            "by_layout": group_metrics(recs, "layout_complexity"),
        }

    # Sanity alert if Config B and C collapse into near-total abstention
    c_recs = all_results["C_VERICLAIM_FULL"]
    if c_recs:
        c_ins_rate = sum(1 for r in c_recs if r["predicted_verdict"] == "INSUFFICIENT_EVIDENCE") / len(c_recs)
        if c_ins_rate > 0.70:
            print(
                f"\n[SANITY WARNING] Config C predicted INSUFFICIENT_EVIDENCE on {c_ins_rate*100:.1f}% of claims! "
                "Run `python -m benchmark.audit_ground_truth` to check for junk tables or non-tabular GT claims.",
                flush=True,
            )

    if human_times:
        s_times = sorted(human_times)
        n_t = len(s_times)
        mid = n_t // 2
        median_t = s_times[mid] if n_t % 2 else (s_times[mid - 1] + s_times[mid]) / 2
        p25 = s_times[max(0, int(0.25 * (n_t - 1)))]
        p75 = s_times[min(n_t - 1, int(0.75 * (n_t - 1)))]
        human_timing_summary: Dict[str, Any] = {
            "timed_claims": n_t,
            "status": "MEASURED",
            "median_sec_per_claim": round(median_t, 2),
            "iqr_sec_per_claim": [round(p25, 2), round(p75, 2)],
            "mean_sec_per_claim": round(sum(s_times) / n_t, 2),
        }
    else:
        human_timing_summary = {
            "timed_claims": 0,
            "status": "AWAITING_HUMAN_STOPWATCH",
        }

    payload = {
        "benchmark_version": ds.benchmark_version,
        "split": ds.split,
        "model_id": model_id,
        "dry_run": dry_run,
        "human_timing": human_timing_summary,
        "summary": summary,
        "raw": all_results,
    }

    ablation_path = output_dir / "ablation_results.json"
    ablation_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    error_csv_path = output_dir / "error_analysis_log.csv"
    error_fieldnames = [
        "document_id",
        "claim_id",
        "slice",
        "sub_slice",
        "domain",
        "format",
        "expected",
        "predicted",
        "cell_match",
        "validation_status",
        "error_code_E1_to_E10",
        "root_cause",
    ]
    with error_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=error_fieldnames)
        writer.writeheader()
        if error_rows:
            writer.writerows(error_rows)

    print(f"Saved ablation summary -> {ablation_path}")
    print(f"Saved error log ({len(error_rows)} rows) -> {error_csv_path}")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run VeriClaim Stage 4 Fair 3-Way Ablation (v2)")
    parser.add_argument("--ground-truth", required=True, help="Path to ground_truth JSON")
    parser.add_argument("--fixtures-dir", default="benchmark/papers", help="Directory containing papers")
    parser.add_argument("--output-dir", default="artifacts/stage4_evaluation", help="Output directory")
    parser.add_argument("--rpm", type=float, default=4.0, help="Max LLM requests per minute")
    parser.add_argument("--model", default=None, help="Override single locked model ID for all 3 configs")
    parser.add_argument("--dry-run", action="store_true", help="Mock LLM calls for harness verification")
    parser.add_argument("--allow-unverified", action="store_true", help="Allow DRAFT_UNVERIFIED on dev_val only")
    parser.add_argument("--no-cache", action="store_true", help="Bypass disk LLM cache for fresh runs")
    args = parser.parse_args()

    run_benchmark(
        ground_truth_path=Path(args.ground_truth),
        fixtures_dir=Path(args.fixtures_dir),
        output_dir=Path(args.output_dir),
        rpm=args.rpm,
        dry_run=args.dry_run,
        allow_unverified=args.allow_unverified,
        model_override=args.model,
        no_cache=args.no_cache,
    )


if __name__ == "__main__":
    main()
