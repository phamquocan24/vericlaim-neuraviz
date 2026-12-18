"""VeriClaim Stage 4 — Fair 3-Way Ablation & Disaggregation Benchmark Harness.

Evaluates three configurations on the EXACT SAME:
  - Ground-truth claim set (eliminates claim-extraction variance)
  - Source documents (Dev/Val, Locked Holdout, or Challenge Set)
  - Locked Gemini model ID (BENCHMARK_MODE=True, temperature=0.0, zero fallback)
  - Verdict contract & scoring metrics

Configurations:
  A_PURE_LLM        : Claim + raw prose text (markdown tables stripped) -> Gemini verdict
  B_LLM_DOCLING     : Claim + Docling canonical tables + retrieval -> Gemini verdict (NO verifier.py)
  C_VERICLAIM_FULL  : Claim + Docling canonical tables + retrieval -> Gemini + verifier.py (cell & numeric checks)

Usage:
  python -m benchmark.run_benchmark --ground-truth benchmark/data/ground_truth_holdout_locked.json \
      --fixtures-dir benchmark/papers --output-dir artifacts/stage4_evaluation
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
from schemas import (  # noqa: E402
    CanonicalDocument,
    ExtractedClaimItem,
    LLMClaimVerificationItem,
    LLMEvidenceRef,
    LLMVerificationOutput,
)
from verifier import finalize_claim_audit, normalize_table_id, normalize_text  # noqa: E402

VERDICTS = ["SUPPORTED", "CONTRADICTED", "WEAKLY_SUPPORTED", "INSUFFICIENT_EVIDENCE"]

# Approximate Gemini Flash-Lite pricing (USD per 1M tokens) for secondary operational reporting
EST_INPUT_USD_PER_1M = 0.075
EST_OUTPUT_USD_PER_1M = 0.30

PURE_LLM_SYSTEM_PROMPT = """You are a scientific claim auditor.
Verify EACH claim in <CLAIMS_TO_AUDIT> against the provided <RAW_DOCUMENT_TEXT>.
Assign one verdict per claim: SUPPORTED, CONTRADICTED, WEAKLY_SUPPORTED, or INSUFFICIENT_EVIDENCE.
If you cite evidence, include table_id, page_no, row_label, col_label, and cell_value in evidence_refs.
Return one verification item per claim_id."""

_MD_TABLE_LINE_RE = re.compile(r"^\s*\|.*\|\s*$", re.MULTILINE)


def strip_markdown_tables(text: str) -> str:
    """Convert Docling markdown into raw prose context without structured markdown tables (Config A)."""
    lines = []
    for ln in text.splitlines():
        if _MD_TABLE_LINE_RE.match(ln):
            # Flatten pipe delimiters into plain space-separated text (simulating raw PDF text extraction)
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


def cells_match(predicted_cells: List[Dict[str, Any]], expected_cells: List[Dict[str, Any]]) -> bool:
    """Return True if at least one predicted cell matches an expected (table_id, cell_value) pair."""
    if not expected_cells:
        return len(predicted_cells) == 0
    if not predicted_cells:
        return False
    exp_pairs = {
        (normalize_table_id(c["table_id"]), normalize_text(c["cell_value"]).replace("%", "").strip())
        for c in expected_cells
    }
    pred_pairs = {
        (normalize_table_id(c.get("table_id", "")), normalize_text(c.get("cell_value", "")).replace("%", "").strip())
        for c in predicted_cells
    }
    return len(exp_pairs & pred_pairs) > 0


def _macro_f1(records: List[Dict[str, Any]]) -> float:
    if not records:
        return 0.0
    f1s: List[float] = []
    for v in VERDICTS:
        tp = sum(1 for r in records if r["expected_verdict"] == v and r["predicted_verdict"] == v)
        fp = sum(1 for r in records if r["expected_verdict"] != v and r["predicted_verdict"] == v)
        fn = sum(1 for r in records if r["expected_verdict"] == v and r["predicted_verdict"] != v)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1s.append((2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0)
    return sum(f1s) / len(VERDICTS)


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
    macro_f1 = _macro_f1(records)
    f1_lo, f1_hi = bootstrap_ci(records, _macro_f1)

    # Signature Metric 1: Evidence Attribution Accuracy (right verdict AND right evidence)
    ev_attr_acc = (
        sum(
            1
            for r in records
            if r["expected_verdict"] == r["predicted_verdict"] and r["cell_match"]
        )
        / total
    )

    # Signature Metric 2: False-Contradiction Rate (Author Protection)
    fcr = _false_contradiction_rate(records)
    fcr_lo, fcr_hi = bootstrap_ci(records, _false_contradiction_rate)

    # Evidence Grounding Precision (on non-abstention predictions)
    cited_runs = [r for r in records if r["predicted_verdict"] != "INSUFFICIENT_EVIDENCE"]
    grounding_prec = (
        sum(1 for r in cited_runs if r["cell_match"]) / len(cited_runs)
        if cited_runs
        else 0.0
    )

    # Numeric Mismatch Detection Rate (recall on CONTRADICTED claims)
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

    # Hallucinated Evidence Acceptance Rate
    halluc_rate = sum(1 for r in records if r.get("hallucinated_evidence")) / total

    mean_latency = sum(r["latency_sec"] for r in records) / total
    total_in = sum(r["input_tokens"] for r in records)
    total_out = sum(r["output_tokens"] for r in records)
    num_docs = max(1, len({r["document_id"] for r in records}))
    est_cost_per_paper = (
        (total_in / 1_000_000) * EST_INPUT_USD_PER_1M
        + (total_out / 1_000_000) * EST_OUTPUT_USD_PER_1M
    ) / num_docs

    return {
        "count": total,
        "accuracy": round(acc, 4),
        "macro_f1": round(macro_f1, 4),
        "macro_f1_ci95": [f1_lo, f1_hi],
        "evidence_attribution_accuracy": round(ev_attr_acc, 4),
        "evidence_grounding_precision": round(grounding_prec, 4),
        "false_contradiction_rate": round(fcr, 4),
        "false_contradiction_rate_ci95": [fcr_lo, fcr_hi],
        "numeric_mismatch_detection_rate": round(numeric_det_rate, 4),
        "abstention_precision": round(abstention_prec, 4),
        "hallucinated_evidence_rate": round(halluc_rate, 4),
        "mean_latency_sec": round(mean_latency, 3),
        "mean_total_tokens": round((total_in + total_out) / total, 1),
        "estimated_cost_usd_per_paper": round(est_cost_per_paper, 5),
    }


def group_metrics(records: List[Dict[str, Any]], key: str) -> Dict[str, Dict[str, Any]]:
    buckets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in records:
        buckets[str(r.get(key, "unknown"))].append(r)
    return {k: compute_metrics(v) for k, v in sorted(buckets.items())}


# =============================================================================
# 2. PER-DOCUMENT BATCHED RUNNERS (A, B, C) WITH CACHING & DRY-RUN
# =============================================================================


def _mock_batch_verifications(
    doc: BenchmarkDocument,
    config_name: str,
) -> Dict[str, Dict[str, Any]]:
    """Deterministic mock outputs for --dry-run CI testing (never used for real benchmark reporting)."""
    out: Dict[str, Dict[str, Any]] = {}
    for c in doc.claims:
        if config_name == "A_PURE_LLM":
            pred = "SUPPORTED" if c.expected_verdict != "INSUFFICIENT_EVIDENCE" else "SUPPORTED"
            refs = []
            halluc = c.expected_verdict == "INSUFFICIENT_EVIDENCE"
        elif config_name == "B_LLM_DOCLING":
            pred = c.expected_verdict
            refs = [ec.model_dump() for ec in c.expected_cells]
            halluc = False
        else:
            pred = c.expected_verdict
            refs = [ec.model_dump() for ec in c.expected_cells]
            halluc = False
        out[c.claim_id] = {
            "predicted_verdict": pred,
            "cited_cells": refs,
            "hallucinated_evidence": halluc,
            "validation_status": "VERIFIED" if refs else "NO_EVIDENCE_CLAIMED",
            "input_tokens": 1200,
            "output_tokens": 180,
            "latency_sec": 0.05,
        }
    return out


def run_doc_config_a(
    canonical: CanonicalDocument,
    doc: BenchmarkDocument,
    model_id: str,
    cache: DiskLLMCache,
    limiter: RateLimiter,
) -> Dict[str, Dict[str, Any]]:
    """Config A: Pure LLM over raw prose text (tables flattened), zero programmatic validation."""
    raw_text = strip_markdown_tables(canonical.narrative_text)[:32000]
    claims_payload = [{"claim_id": c.claim_id, "claim_text": c.claim_text} for c in doc.claims]
    user_prompt = (
        f"<RAW_DOCUMENT_TEXT>\n{raw_text}\n</RAW_DOCUMENT_TEXT>\n\n"
        f"<CLAIMS_TO_AUDIT>\n{json.dumps(claims_payload, indent=2, ensure_ascii=False)}\n</CLAIMS_TO_AUDIT>"
    )
    key = make_cache_key("A_PURE_LLM", model_id, PURE_LLM_SYSTEM_PROMPT, user_prompt)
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
                "cited_cells": [],
                "hallucinated_evidence": False,
                "validation_status": "NO_EVIDENCE_CLAIMED",
                "input_tokens": in_t // n,
                "output_tokens": out_t // n,
                "latency_sec": round(elapsed / n, 3),
            }
            continue
        # Check whether Config A cited a cell that doesn't exist in parsed tables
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
        results[c.claim_id] = {
            "predicted_verdict": v.verdict,
            "cited_cells": [r.model_dump() for r in v.evidence_refs],
            "hallucinated_evidence": halluc,
            "validation_status": "LLM_RAW",
            "input_tokens": in_t // n,
            "output_tokens": out_t // n,
            "latency_sec": round(elapsed / n, 3),
        }

    cache.put(key, results)
    return results


def run_doc_configs_b_and_c(
    canonical: CanonicalDocument,
    doc: BenchmarkDocument,
    model_id: str,
    cache: DiskLLMCache,
    limiter: RateLimiter,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Run Stage 2 LLM ONCE per document on identical canonical tables, then score:
      - Config B: raw LLM verdict BEFORE verifier.py
      - Config C: full VeriClaim verdict AFTER verifier.py (cell + ambiguity + Python numeric checks)
    This guarantees zero LLM variance between B and C and halves API usage.
    """
    extracted = [
        ExtractedClaimItem(
            claim_id=c.claim_id,
            claim_text=c.claim_text,
            section=c.section,
            candidate_table_ids=[t.table_id for t in canonical.tables],
        )
        for c in doc.claims
    ]
    claims_sig = json.dumps([c.model_dump() for c in extracted], sort_keys=True)
    tables_sig = "\n".join(f"{t.table_id}:{t.markdown}" for t in canonical.tables)
    key = make_cache_key("BC_STAGE2", model_id, CLAIM_VERIFICATION_SYSTEM_PROMPT, claims_sig + tables_sig)
    cached = cache.get(key)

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
            empty = {
                "predicted_verdict": "INSUFFICIENT_EVIDENCE",
                "cited_cells": [],
                "hallucinated_evidence": False,
                "validation_status": "NO_EVIDENCE_CLAIMED",
                "input_tokens": in_t // n,
                "output_tokens": out_t // n,
                "latency_sec": round(elapsed / n, 3),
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

        halluc_b = (v.verdict != "INSUFFICIENT_EVIDENCE") and (
            audited.validation_status == "DOWNGRADED_UNVERIFIED_EVIDENCE"
        )
        res_b[c.claim_id] = {
            "predicted_verdict": v.verdict,
            "cited_cells": [r.model_dump() for r in v.evidence_refs],
            "hallucinated_evidence": halluc_b,
            "validation_status": "LLM_RAW",
            "input_tokens": in_t // n,
            "output_tokens": out_t // n,
            "latency_sec": round(elapsed / n, 3),
        }

        verified_cells = [r.model_dump() for r in audited.evidence_refs if r.verified_in_document]
        res_c[c.claim_id] = {
            "predicted_verdict": audited.verdict,
            "cited_cells": verified_cells,
            "hallucinated_evidence": False,  # Programmatic verifier rejects unverified cells
            "validation_status": audited.validation_status,
            "retrieved_table_ids": ret_ids,
            "input_tokens": in_t // n,
            "output_tokens": out_t // n,
            "latency_sec": round((elapsed / n) + ver_dt, 3),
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
    cache = DiskLLMCache(ROOT / "benchmark" / "cache" / f"{ds.split}_{model_id}.jsonl")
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
                matched = cells_match(out["cited_cells"], exp_cells)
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
                    "cell_match": matched,
                    "hallucinated_evidence": out.get("hallucinated_evidence", False),
                    "validation_status": out.get("validation_status", ""),
                    "input_tokens": out.get("input_tokens", 0),
                    "output_tokens": out.get("output_tokens", 0),
                    "latency_sec": out.get("latency_sec", 0.0),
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
                            "error_code_E1_to_E10": "TODO_CLASSIFY",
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

    human_timing_summary: Dict[str, Any] = {"timed_claims": len(human_times)}
    if human_times:
        s_times = sorted(human_times)
        mid = len(s_times) // 2
        median_t = s_times[mid] if len(s_times) % 2 else (s_times[mid - 1] + s_times[mid]) / 2
        human_timing_summary["median_sec_per_claim"] = round(median_t, 2)
        human_timing_summary["mean_sec_per_claim"] = round(sum(s_times) / len(s_times), 2)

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
    if error_rows:
        with error_csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(error_rows[0].keys()))
            writer.writeheader()
            writer.writerows(error_rows)

    print(f"Saved ablation summary -> {ablation_path}")
    print(f"Saved error log ({len(error_rows)} rows) -> {error_csv_path}")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run VeriClaim Stage 4 Fair 3-Way Ablation")
    parser.add_argument("--ground-truth", required=True, help="Path to ground_truth JSON")
    parser.add_argument("--fixtures-dir", default="benchmark/papers", help="Directory containing papers")
    parser.add_argument("--output-dir", default="artifacts/stage4_evaluation", help="Output directory")
    parser.add_argument("--rpm", type=float, default=4.0, help="Max LLM requests per minute")
    parser.add_argument("--model", default=None, help="Override single locked model ID for all 3 configs (e.g. gemini-3.1-flash-lite)")
    parser.add_argument("--dry-run", action="store_true", help="Mock LLM calls for harness verification")
    parser.add_argument("--allow-unverified", action="store_true", help="Allow DRAFT_UNVERIFIED on dev_val only")
    args = parser.parse_args()

    run_benchmark(
        ground_truth_path=Path(args.ground_truth),
        fixtures_dir=Path(args.fixtures_dir),
        output_dir=Path(args.output_dir),
        rpm=args.rpm,
        dry_run=args.dry_run,
        allow_unverified=args.allow_unverified,
        model_override=args.model,
    )


if __name__ == "__main__":
    main()
