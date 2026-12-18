"""Unit tests for Stage 4 benchmark metrics math, lock-hash guard, and dry-run harness."""

import json
from pathlib import Path

import pytest

from benchmark.lock_split import lock_split
from benchmark.run_benchmark import cells_match, compute_metrics, run_benchmark
from benchmark.validate_dataset import validate_dataset


def test_hand_computed_metrics_and_evidence_attribution_accuracy():
    records = [
        # 1. Right verdict + right cell -> counts for accuracy AND evidence_attribution_accuracy
        {
            "document_id": "d1",
            "expected_verdict": "SUPPORTED",
            "predicted_verdict": "SUPPORTED",
            "cell_match": True,
            "hallucinated_evidence": False,
            "input_tokens": 1000,
            "output_tokens": 100,
            "latency_sec": 1.0,
        },
        # 2. Right verdict + WRONG cell -> accuracy OK, evidence_attribution_accuracy FAILS!
        {
            "document_id": "d1",
            "expected_verdict": "SUPPORTED",
            "predicted_verdict": "SUPPORTED",
            "cell_match": False,
            "hallucinated_evidence": True,
            "input_tokens": 1000,
            "output_tokens": 100,
            "latency_sec": 1.0,
        },
        # 3. False contradiction (expected WEAKLY_SUPPORTED, predicted CONTRADICTED)
        {
            "document_id": "d1",
            "expected_verdict": "WEAKLY_SUPPORTED",
            "predicted_verdict": "CONTRADICTED",
            "cell_match": True,
            "hallucinated_evidence": False,
            "input_tokens": 1000,
            "output_tokens": 100,
            "latency_sec": 1.0,
        },
        # 4. True abstention
        {
            "document_id": "d1",
            "expected_verdict": "INSUFFICIENT_EVIDENCE",
            "predicted_verdict": "INSUFFICIENT_EVIDENCE",
            "cell_match": True,
            "hallucinated_evidence": False,
            "input_tokens": 1000,
            "output_tokens": 100,
            "latency_sec": 1.0,
        },
    ]

    m = compute_metrics(records)
    assert m["count"] == 4
    assert m["accuracy"] == 0.75
    # Only 2 of 4 have BOTH right verdict AND right cell
    assert m["evidence_attribution_accuracy"] == 0.5
    # 1 false contradiction out of 4 non-CONTRADICTED ground-truth items = 0.25
    assert m["false_contradiction_rate"] == 0.25
    assert m["abstention_precision"] == 1.0
    assert m["hallucinated_evidence_rate"] == 0.25


def test_cells_match_normalizes_table_id_and_percent():
    assert cells_match(
        [{"table_id": "table 2", "cell_value": "89.4%"}],
        [{"table_id": "Table 2", "cell_value": "89.4"}],
    ) is True
    assert cells_match([], []) is True
    assert cells_match([{"table_id": "Table 1", "cell_value": "10"}], []) is False


def test_lock_split_and_dry_run_end_to_end(tmp_path: Path):
    sample_gt = {
        "benchmark_version": "stage4_v1.0",
        "split": "draft",
        "locked_model_target": "gemini-3.5-flash-lite",
        "documents": [
            {
                "document_id": "doc_a",
                "filename": "a.pdf",
                "domain": "AI_ML",
                "format": "pdf",
                "claims": [
                    {
                        "claim_id": "A1",
                        "claim_text": "Achieves 28.4 BLEU.",
                        "expected_verdict": "SUPPORTED",
                        "expected_cells": [{"table_id": "Table 1", "page_no": 1, "cell_value": "28.4"}],
                        "human_audit_time_sec": 30.0,
                        "annotation_status": "HUMAN_VERIFIED",
                        "annotator": "tester",
                    }
                ],
            },
            {
                "document_id": "doc_b",
                "filename": "b.pdf",
                "domain": "AI_ML",
                "format": "pdf",
                "claims": [
                    {
                        "claim_id": "B1",
                        "claim_text": "Consumes 420 kWh.",
                        "slice": "audit_stress",
                        "sub_slice": "2C_out_of_table_abstention",
                        "expected_verdict": "INSUFFICIENT_EVIDENCE",
                        "expected_cells": [],
                        "human_audit_time_sec": 20.0,
                        "annotation_status": "HUMAN_VERIFIED",
                        "annotator": "tester",
                    }
                ],
            },
        ],
    }
    draft_path = tmp_path / "verified.json"
    draft_path.write_text(json.dumps(sample_gt), encoding="utf-8")

    split_dir = tmp_path / "splits"
    lock_split(draft_path, split_dir, seed=42, require_verified=True)

    holdout_path = split_dir / "ground_truth_holdout_locked.json"
    ok, errs, stats = validate_dataset(holdout_path, require_human_verified=True, check_lock=True)
    assert ok is True and not errs
    assert stats["num_claims"] == 1

    # Tampering with locked holdout must fail lock-hash verification
    out_dir = tmp_path / "out"
    payload = run_benchmark(holdout_path, tmp_path, out_dir, dry_run=True)
    assert payload["dry_run"] is True
    assert (out_dir / "ablation_results.json").is_file()

    tampered = holdout_path.read_text(encoding="utf-8") + " "
    holdout_path.write_text(tampered, encoding="utf-8")
    ok2, errs2, _ = validate_dataset(holdout_path, require_human_verified=True, check_lock=True)
    assert ok2 is False
    assert any("Lock hash mismatch" in e for e in errs2)
