"""
VeriClaim Stage 4 — Fair 3-Way Ablation & Disaggregation Benchmark Harness

Evaluates three configurations on the EXACT SAME:
  - Ground-truth claim set (no claim-extraction confounding)
  - Source documents (Dev/Val or Locked Holdout)
  - Locked Gemini model ID (temperature = 0.0)
  - Verdict contract & scoring script

Configurations:
  A_PURE_LLM        : Claim + raw document text/context -> LLM verdict
  B_LLM_DOCLING     : Claim + Docling structured tables -> LLM verdict (no Python verifier)
  C_VERICLAIM_FULL  : Claim + candidate retrieval + Docling tables + cell validation + Python verifier

Usage:
  python run_benchmark.py --ground-truth artifacts/stage4_evaluation/ground_truth_holdout_locked.json \
                          --fixtures-dir tests/fixtures \
                          --output-dir artifacts/stage4_evaluation
"""

import argparse
import csv
import json
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List

VERDICTS = ["SUPPORTED", "CONTRADICTED", "WEAKLY_SUPPORTED", "INSUFFICIENT_EVIDENCE"]


# =============================================================================
# 1. ADAPTER HOOKS — Connect directly to your existing VeriClaim modules
# =============================================================================

def run_config_a_pure_llm(doc_path: Path, claim_text: str, model_id: str) -> Dict[str, Any]:
    """
    Baseline A: Raw extracted text/PDF context -> Gemini verdict (no Docling tables, no Python verifier).
    Replace the stub body with your direct raw-text Gemini call using config.py.
    """
    t0 = time.time()
    # TODO: Wire to your raw text extractor + Gemini structured call (temperature=0.0)
    return {
        "predicted_verdict": "INSUFFICIENT_EVIDENCE",
        "cited_cells": [],
        "numeric_mismatch_caught": False,
        "hallucinated_evidence": False,
        "input_tokens": 0,
        "output_tokens": 0,
        "latency_sec": round(time.time() - t0, 3),
    }


def run_config_b_llm_docling(doc_path: Path, claim_text: str, model_id: str) -> Dict[str, Any]:
    """
    Baseline B: Docling canonical tables -> Gemini verdict (WITHOUT verifier.py cell/numeric overrides).
    Replace the stub body with parser.py + pipeline.py Stage 2 LLM output BEFORE verifier.py.
    """
    t0 = time.time()
    # TODO: Wire to parser.py + Stage 2 LLM call (use llm_verdict before verifier.py)
    return {
        "predicted_verdict": "INSUFFICIENT_EVIDENCE",
        "cited_cells": [],
        "numeric_mismatch_caught": False,
        "hallucinated_evidence": False,
        "input_tokens": 0,
        "output_tokens": 0,
        "latency_sec": round(time.time() - t0, 3),
    }


def run_config_c_vericlaim_full(doc_path: Path, claim_text: str, model_id: str) -> Dict[str, Any]:
    """
    System C: Full VeriClaim pipeline (Docling + candidate retrieval + Gemini + verifier.py).
    Replace the stub body with your Custom Claims call in pipeline.py.
    """
    t0 = time.time()
    # TODO: Wire to pipeline.run_audit(str(doc_path), custom_claims=[claim_text])
    return {
        "predicted_verdict": "INSUFFICIENT_EVIDENCE",
        "cited_cells": [],
        "numeric_mismatch_caught": False,
        "hallucinated_evidence": False,
        "input_tokens": 0,
        "output_tokens": 0,
        "latency_sec": round(time.time() - t0, 3),
    }


CONFIG_RUNNERS = {
    "A_PURE_LLM": run_config_a_pure_llm,
    "B_LLM_DOCLING": run_config_b_llm_docling,
    "C_VERICLAIM_FULL": run_config_c_vericlaim_full,
}


# =============================================================================
# 2. METRICS COMPUTATION (Macro-F1, Grounding, False-Contradiction, Abstention)
# =============================================================================

def normalize_val(val: str) -> str:
    return "".join(str(val).strip().lower().split())


def cells_match(predicted_cells: List[Dict], expected_cells: List[Dict]) -> bool:
    if not expected_cells:
        return len(predicted_cells) == 0
    exp_pairs = {(c["table_id"].lower(), normalize_val(c["cell_value"])) for c in expected_cells}
    pred_pairs = {(c.get("table_id", "").lower(), normalize_val(c.get("cell_value", ""))) for c in predicted_cells}
    return len(exp_pairs.intersection(pred_pairs)) > 0


def compute_metrics(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(records)
    if total == 0:
        return {"count": 0}

    # Macro-F1 across the 4 verdicts
    f1_scores = []
    for v in VERDICTS:
        tp = sum(1 for r in records if r["expected_verdict"] == v and r["predicted_verdict"] == v)
        fp = sum(1 for r in records if r["expected_verdict"] != v and r["predicted_verdict"] == v)
        fn = sum(1 for r in records if r["expected_verdict"] == v and r["predicted_verdict"] != v)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        f1_scores.append(f1)

    # Author-Protection Metric: False-Contradiction Rate
    non_con = [r for r in records if r["expected_verdict"] != "CONTRADICTED"]
    false_con = sum(1 for r in non_con if r["predicted_verdict"] == "CONTRADICTED")
    false_con_rate = false_con / len(non_con) if non_con else 0.0

    # Abstention Precision
    pred_ins = [r for r in records if r["predicted_verdict"] == "INSUFFICIENT_EVIDENCE"]
    abstention_prec = (
        sum(1 for r in pred_ins if r["expected_verdict"] == "INSUFFICIENT_EVIDENCE") / len(pred_ins)
        if pred_ins else 0.0
    )

    # Evidence Grounding Precision (on non-abstention predictions)
    cited_runs = [r for r in records if r["predicted_verdict"] != "INSUFFICIENT_EVIDENCE"]
    grounding_prec = (
        sum(1 for r in cited_runs if r["cell_match"]) / len(cited_runs)
        if cited_runs else 0.0
    )

    # Hallucinated Evidence Acceptance Rate
    halluc_rate = sum(1 for r in records if r.get("hallucinated_evidence")) / total

    mean_latency = sum(r["latency_sec"] for r in records) / total
    mean_tokens = sum(r["input_tokens"] + r["output_tokens"] for r in records) / total

    return {
        "count": total,
        "accuracy": round(sum(1 for r in records if r["expected_verdict"] == r["predicted_verdict"]) / total, 4),
        "macro_f1": round(sum(f1_scores) / len(VERDICTS), 4),
        "evidence_grounding_precision": round(grounding_prec, 4),
        "false_contradiction_rate": round(false_con_rate, 4),
        "abstention_precision": round(abstention_prec, 4),
        "hallucinated_evidence_rate": round(halluc_rate, 4),
        "mean_latency_sec": round(mean_latency, 3),
        "mean_total_tokens": round(mean_tokens, 1),
    }


def group_metrics(records: List[Dict[str, Any]], key: str) -> Dict[str, Dict[str, Any]]:
    buckets = defaultdict(list)
    for r in records:
        buckets[r[key]].append(r)
    return {k: compute_metrics(v) for k, v in sorted(buckets.items())}


# =============================================================================
# 3. MAIN BENCHMARK RUNNER
# =============================================================================

def main():
    parser = argparse.ArgumentParser(description="Run VeriClaim Stage 4 Fair 3-Way Ablation")
    parser.add_argument("--ground-truth", required=True, help="Path to ground_truth JSON")
    parser.add_argument("--fixtures-dir", required=True, help="Directory containing test papers")
    parser.add_argument("--output-dir", default="artifacts/stage4_evaluation", help="Output directory")
    args = parser.parse_args()

    gt_data = json.loads(Path(args.ground_truth).read_text(encoding="utf-8"))
    model_id = gt_data.get("locked_model_target", "gemini-3.5-flash-lite")
    fixtures_dir = Path(args.fixtures_dir)
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    all_results: Dict[str, List[Dict[str, Any]]] = {cfg: [] for cfg in CONFIG_RUNNERS}
    error_rows: List[Dict[str, Any]] = []

    for doc in gt_data["documents"]:
        doc_path = fixtures_dir / doc["filename"]
        for claim in doc["claims"]:
            for cfg_name, runner in CONFIG_RUNNERS.items():
                out = runner(doc_path, claim["claim_text"], model_id)
                matched = cells_match(out["cited_cells"], claim["expected_cells"])

                rec = {
                    "config": cfg_name,
                    "document_id": doc["document_id"],
                    "domain": doc["domain"],
                    "format": doc["format"],
                    "claim_id": claim["claim_id"],
                    "slice": claim["slice"],
                    "sub_slice": claim["sub_slice"],
                    "expected_verdict": claim["expected_verdict"],
                    "predicted_verdict": out["predicted_verdict"],
                    "cell_match": matched,
                    "hallucinated_evidence": out.get("hallucinated_evidence", False),
                    "input_tokens": out.get("input_tokens", 0),
                    "output_tokens": out.get("output_tokens", 0),
                    "latency_sec": out.get("latency_sec", 0.0),
                }
                all_results[cfg_name].append(rec)

                # Log errors for VeriClaim Full into E1-E10 Error Analysis CSV
                if cfg_name == "C_VERICLAIM_FULL" and rec["predicted_verdict"] != rec["expected_verdict"]:
                    error_rows.append({
                        "document_id": doc["document_id"],
                        "claim_id": claim["claim_id"],
                        "slice": claim["slice"],
                        "domain": doc["domain"],
                        "format": doc["format"],
                        "expected": rec["expected_verdict"],
                        "predicted": rec["predicted_verdict"],
                        "error_code_E1_to_E10": "TODO_CLASSIFY",
                        "root_cause": "",
                    })

    summary = {}
    for cfg_name, recs in all_results.items():
        summary[cfg_name] = {
            "overall": compute_metrics(recs),
            "by_slice": group_metrics(recs, "slice"),
            "by_domain": group_metrics(recs, "domain"),
            "by_format": group_metrics(recs, "format"),
        }

    # Save structured ablation JSON
    ablation_path = out_dir / "ablation_results.json"
    ablation_path.write_text(
        json.dumps({"model_id": model_id, "split": gt_data.get("split"), "summary": summary, "raw": all_results}, indent=2),
        encoding="utf-8",
    )

    # Save E1-E10 error analysis template CSV
    error_csv_path = out_dir / "error_analysis_log.csv"
    if error_rows:
        with error_csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(error_rows[0].keys()))
            writer.writeheader()
            writer.writerows(error_rows)

    print(f"Saved ablation summary -> {ablation_path}")
    print(f"Saved error log ({len(error_rows)} rows) -> {error_csv_path}")


if __name__ == "__main__":
    main()