"""Unit tests for Stage 4 benchmark metrics math, lock-hash guard, and dry-run harness."""

import csv
import json
from pathlib import Path

import pytest

from benchmark.analyze_errors import E_TAXONOMY, analyze_csv
from benchmark.llm_cache import RateLimiter
from benchmark.lock_split import lock_split
from benchmark.run_benchmark import (
    VERDICTS,
    cells_match,
    compute_metrics,
    run_benchmark,
    run_doc_configs_b_and_c,
)
from benchmark.schema import BenchmarkClaim, BenchmarkDocument, ExpectedCell
from benchmark.validate_dataset import validate_dataset
from schemas import (
    CanonicalDocument,
    CanonicalTable,
    LLMClaimVerificationItem,
    LLMEvidenceRef,
    TableCell,
)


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
        "locked_model_target": "gemini-3.1-flash-lite",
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


def _make_doc_and_benchmark_doc() -> tuple[CanonicalDocument, BenchmarkDocument]:
    rows = [["Model", "EN-DE BLEU"], ["Transformer (big)", "28.4"], ["ConvS2S", "25.2"]]
    cells = [
        TableCell(
            row_idx=r_i,
            col_idx=c_i,
            row_label=row[0],
            col_label=rows[0][c_i],
            text=text,
            is_column_header=(r_i == 0),
            is_row_header=(c_i == 0 and r_i > 0),
        )
        for r_i, row in enumerate(rows)
        for c_i, text in enumerate(row)
    ]
    tbl = CanonicalTable(
        table_id="Table 1",
        page_no=1,
        headers=rows[0],
        row_labels=[r[0] for r in rows],
        rows=rows,
        cells=cells,
        markdown="\n".join("| " + " | ".join(r) + " |" for r in rows),
    )
    canonical = CanonicalDocument(parse_time_sec=0.1, num_pages=2, num_tables=1, tables=[tbl])
    bdoc = BenchmarkDocument(
        document_id="doc_1",
        filename="doc_1.pdf",
        domain="AI_ML",
        format="pdf",
        claims=[
            BenchmarkClaim(
                claim_id="C1",
                claim_text="Transformer (big) achieves 28.4 EN-DE BLEU.",
                expected_verdict="SUPPORTED",
                expected_cells=[
                    ExpectedCell(
                        table_id="Table 1",
                        page_no=1,
                        row_label="Transformer (big)",
                        col_label="EN-DE BLEU",
                        cell_value="28.4",
                    )
                ],
                annotation_status="HUMAN_VERIFIED",
                annotator="tester",
            )
        ],
    )
    return canonical, bdoc


def test_cells_match_rejects_label_mismatch():
    expected = [
        {
            "table_id": "Table 1",
            "row_label": "Transformer (big)",
            "col_label": "EN-DE BLEU",
            "cell_value": "28.4",
        }
    ]
    # Wrong row/col labels despite identical table_id & value -> must reject
    wrong_labels = [
        {
            "table_id": "Table 1",
            "row_label": "ConvS2S Ensemble",
            "col_label": "EN-FR BLEU",
            "cell_value": "28.4",
        }
    ]
    assert cells_match(wrong_labels, expected) is False

    matching_labels = [
        {
            "table_id": "table 1",
            "row_label": "Transformer (big)",
            "col_label": "EN-DE BLEU",
            "cell_value": "28.4",
        }
    ]
    assert cells_match(matching_labels, expected) is True


def test_tabular_cell_attribution_accuracy_exposes_abstention_collapse():
    # 3 INSUFFICIENT_EVIDENCE + 2 tabular SUPPORTED claims; model collapses into 100% abstention
    records = [
        {
            "document_id": "d1",
            "expected_verdict": "INSUFFICIENT_EVIDENCE",
            "predicted_verdict": "INSUFFICIENT_EVIDENCE",
            "has_expected_cells": False,
            "cell_match": True,
            "raw_cell_match": True,
            "hallucinated_evidence": False,
            "input_tokens": 500,
            "output_tokens": 50,
            "latency_sec": 0.5,
        }
        for _ in range(3)
    ] + [
        {
            "document_id": "d1",
            "expected_verdict": "SUPPORTED",
            "predicted_verdict": "INSUFFICIENT_EVIDENCE",
            "has_expected_cells": True,
            "cell_match": False,
            "raw_cell_match": False,
            "hallucinated_evidence": False,
            "input_tokens": 500,
            "output_tokens": 50,
            "latency_sec": 0.5,
        }
        for _ in range(2)
    ]

    m = compute_metrics(records)
    assert m["tabular_claims_count"] == 2
    assert m["evidence_attribution_accuracy"] == 0.6
    assert m["tabular_cell_attribution_accuracy"] == 0.0


def test_llm_missing_item_e10_and_dynamic_hallucinated_evidence_on_config_c(monkeypatch):
    import benchmark.run_benchmark as rb

    canonical, bdoc = _make_doc_and_benchmark_doc()
    monkeypatch.setattr(rb, "get_llm_client", lambda model_override=None: (None, "gemini-3.1-flash-lite"))

    # Case 1: LLM omits claim C1 -> explicit LLM_MISSING_ITEM_E10 tracking
    monkeypatch.setattr(
        rb,
        "verify_claims_llm_only",
        lambda **kwargs: ({}, {"C1": ["Table 1"]}, "gemini-3.1-flash-lite", 100, 10),
    )
    res_b_miss, res_c_miss = run_doc_configs_b_and_c(
        canonical, bdoc, "gemini-3.1-flash-lite", cache=None, limiter=RateLimiter(600.0)
    )
    assert res_b_miss["C1"]["validation_status"] == "LLM_MISSING_ITEM_E10"
    assert res_c_miss["C1"]["validation_status"] == "LLM_MISSING_ITEM_E10"
    assert res_c_miss["C1"]["predicted_verdict"] == "INSUFFICIENT_EVIDENCE"

    m_miss = compute_metrics(
        [
            {
                "document_id": "doc_1",
                "expected_verdict": "SUPPORTED",
                "predicted_verdict": res_c_miss["C1"]["predicted_verdict"],
                "has_expected_cells": True,
                "cell_match": False,
                "hallucinated_evidence": res_c_miss["C1"]["hallucinated_evidence"],
                "validation_status": res_c_miss["C1"]["validation_status"],
                "input_tokens": 100,
                "output_tokens": 10,
                "latency_sec": 0.1,
            }
        ]
    )
    assert m_miss["missing_llm_items_e10"] == 1

    # Case 2: Config C cites one verified cell + one fabricated cell -> dynamic hallucinated_evidence=True
    mixed_item = LLMClaimVerificationItem(
        claim_id="C1",
        verdict="SUPPORTED",
        confidence=0.9,
        explanation="Matches Table 1.",
        evidence_refs=[
            LLMEvidenceRef(
                table_id="Table 1",
                page_no=1,
                row_label="Transformer (big)",
                col_label="EN-DE BLEU",
                cell_value="28.4",
            ),
            LLMEvidenceRef(
                table_id="Table 1",
                page_no=1,
                row_label="Phantom Model",
                col_label="EN-DE BLEU",
                cell_value="999.9",
            ),
        ],
    )
    monkeypatch.setattr(
        rb,
        "verify_claims_llm_only",
        lambda **kwargs: ({"C1": mixed_item}, {"C1": ["Table 1"]}, "gemini-3.1-flash-lite", 120, 20),
    )
    _, res_c_mixed = run_doc_configs_b_and_c(
        canonical, bdoc, "gemini-3.1-flash-lite", cache=None, limiter=RateLimiter(600.0)
    )
    assert res_c_mixed["C1"]["predicted_verdict"] == "SUPPORTED"
    assert res_c_mixed["C1"]["hallucinated_evidence"] is True


def test_evidence_citation_match_rate_vs_verified_cell_acceptance_and_confusion_matrix():
    records = [
        {
            "document_id": "d1",
            "expected_verdict": "SUPPORTED",
            "predicted_verdict": "SUPPORTED",
            "has_expected_cells": True,
            "raw_cell_match": True,
            "cell_match": True,
            "hallucinated_evidence": False,
            "input_tokens": 500,
            "output_tokens": 50,
            "latency_sec": 0.5,
        },
        {
            "document_id": "d1",
            "expected_verdict": "SUPPORTED",
            "predicted_verdict": "SUPPORTED",
            "has_expected_cells": True,
            "raw_cell_match": True,
            "cell_match": False,
            "hallucinated_evidence": True,
            "input_tokens": 500,
            "output_tokens": 50,
            "latency_sec": 0.5,
        },
        {
            "document_id": "d1",
            "expected_verdict": "CONTRADICTED",
            "predicted_verdict": "CONTRADICTED",
            "has_expected_cells": True,
            "raw_cell_match": True,
            "cell_match": True,
            "hallucinated_evidence": False,
            "input_tokens": 500,
            "output_tokens": 50,
            "latency_sec": 0.5,
        },
        {
            "document_id": "d1",
            "expected_verdict": "WEAKLY_SUPPORTED",
            "predicted_verdict": "CONTRADICTED",
            "has_expected_cells": True,
            "raw_cell_match": True,
            "cell_match": True,
            "hallucinated_evidence": False,
            "input_tokens": 500,
            "output_tokens": 50,
            "latency_sec": 0.5,
        },
        {
            "document_id": "d1",
            "expected_verdict": "INSUFFICIENT_EVIDENCE",
            "predicted_verdict": "INSUFFICIENT_EVIDENCE",
            "has_expected_cells": False,
            "raw_cell_match": True,
            "cell_match": True,
            "hallucinated_evidence": False,
            "input_tokens": 500,
            "output_tokens": 50,
            "latency_sec": 0.5,
        },
    ]

    m = compute_metrics(records)
    # 4 non-abstaining citations: all 4 matched raw_cell_match, 3 accepted post-verifier
    assert m["evidence_citation_match_rate"] == 1.0
    assert m["verified_cell_acceptance_rate"] == 0.75
    assert m["evidence_citation_match_rate"] > m["verified_cell_acceptance_rate"]

    # 4x4 confusion_matrix across VERDICTS
    cm = m["confusion_matrix"]
    if isinstance(cm, dict) and "matrix" in cm:
        mat = cm["matrix"]
        assert len(mat) == 4 and all(len(row) == 4 for row in mat)
        assert sum(sum(row) for row in mat) == 5
    elif isinstance(cm, dict):
        assert set(cm.keys()) == set(VERDICTS)
        for v in VERDICTS:
            assert set(cm[v].keys()) == set(VERDICTS)
        assert cm["SUPPORTED"]["SUPPORTED"] == 2
        assert cm["CONTRADICTED"]["CONTRADICTED"] == 1
        assert cm["WEAKLY_SUPPORTED"]["CONTRADICTED"] == 1
        assert cm["INSUFFICIENT_EVIDENCE"]["INSUFFICIENT_EVIDENCE"] == 1
    else:
        assert isinstance(cm, list) and len(cm) == 4 and all(len(row) == 4 for row in cm)
        assert sum(sum(row) for row in cm) == 5

    # per_class_metrics for all 4 verdict classes
    pcm = m["per_class_metrics"]
    assert set(pcm.keys()) == set(VERDICTS)
    assert pcm["SUPPORTED"]["support"] == 2
    assert pcm["SUPPORTED"]["precision"] == 1.0
    assert pcm["SUPPORTED"]["recall"] == 1.0
    assert pcm["CONTRADICTED"]["support"] == 1
    assert pcm["CONTRADICTED"]["precision"] == 0.5
    assert pcm["CONTRADICTED"]["recall"] == 1.0
    assert pcm["WEAKLY_SUPPORTED"]["support"] == 1
    assert pcm["WEAKLY_SUPPORTED"]["recall"] == 0.0
    assert pcm["INSUFFICIENT_EVIDENCE"]["support"] == 1
    assert pcm["INSUFFICIENT_EVIDENCE"]["f1"] == 1.0


def test_human_timing_awaiting_stopwatch_when_null(tmp_path: Path):
    gt_payload = {
        "benchmark_version": "stage4_v2.0",
        "split": "dev_val",
        "locked_model_target": "gemini-3.1-flash-lite",
        "documents": [
            {
                "document_id": "doc_untimed",
                "filename": "untimed.pdf",
                "domain": "AI_ML",
                "format": "pdf",
                "claims": [
                    {
                        "claim_id": "U1",
                        "claim_text": "Achieves 28.4 BLEU.",
                        "expected_verdict": "SUPPORTED",
                        "expected_cells": [{"table_id": "Table 1", "page_no": 1, "cell_value": "28.4"}],
                        "human_audit_time_sec": None,
                        "annotation_status": "HUMAN_VERIFIED",
                        "annotator": "tester",
                    }
                ],
            }
        ],
    }
    gt_path = tmp_path / "gt_untimed.json"
    gt_path.write_text(json.dumps(gt_payload), encoding="utf-8")

    out_dir = tmp_path / "out_untimed"
    payload = run_benchmark(gt_path, tmp_path, out_dir, dry_run=True)
    assert payload["human_timing"]["timed_claims"] == 0
    assert payload["human_timing"]["status"] == "AWAITING_HUMAN_STOPWATCH"


def test_run_benchmark_overwrites_stale_error_csv_and_analyze_empty(tmp_path: Path):
    gt_payload = {
        "benchmark_version": "stage4_v2.1",
        "split": "dev_val",
        "locked_model_target": "gemini-3.1-flash-lite",
        "documents": [
            {
                "document_id": "doc_clean",
                "filename": "clean.pdf",
                "domain": "AI_ML",
                "format": "pdf",
                "claims": [
                    {
                        "claim_id": "CL1",
                        "claim_text": "Achieves 28.4 BLEU.",
                        "expected_verdict": "SUPPORTED",
                        "expected_cells": [
                            {"table_id": "Table 1", "page_no": 1, "cell_value": "28.4"}
                        ],
                        "human_audit_time_sec": None,
                        "annotation_status": "HUMAN_VERIFIED",
                        "annotator": "tester",
                    }
                ],
            }
        ],
    }
    gt_path = tmp_path / "gt_clean.json"
    gt_path.write_text(json.dumps(gt_payload), encoding="utf-8")

    out_dir = tmp_path / "out_clean"
    out_dir.mkdir(parents=True, exist_ok=True)
    stale_csv = out_dir / "error_analysis_log.csv"
    stale_csv.write_text(
        "document_id,claim_id,expected,predicted\nstale_doc,STALE_1,SUPPORTED,CONTRADICTED\n",
        encoding="utf-8",
    )

    run_benchmark(gt_path, tmp_path, out_dir, dry_run=True)

    assert stale_csv.is_file()
    with stale_csv.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames is not None and "claim_id" in reader.fieldnames
        csv_rows = list(reader)
    assert csv_rows == []

    out_md = out_dir / "error_analysis_summary.md"
    out_json = out_dir / "error_analysis_summary.json"
    summary_payload = analyze_csv(stale_csv, out_md, out_json)

    assert summary_payload["total_errors"] == 0
    assert summary_payload["all_rows"] == []
    assert summary_payload["exemplars"] == []
    assert set(summary_payload["counts"].keys()) == set(E_TAXONOMY.keys())
    assert all(count == 0 for count in summary_payload["counts"].values())

    disk_json = json.loads(out_json.read_text(encoding="utf-8"))
    assert disk_json["total_errors"] == 0
    assert disk_json["all_rows"] == []
    assert disk_json["exemplars"] == []


def test_analyze_csv_returns_all_rows_for_multi_row_csv(tmp_path: Path):
    fieldnames = [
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
    input_rows = [
        {
            "document_id": "d1",
            "claim_id": "C1",
            "slice": "natural",
            "sub_slice": "1A",
            "domain": "AI_ML",
            "format": "pdf",
            "expected": "SUPPORTED",
            "predicted": "INSUFFICIENT_EVIDENCE",
            "cell_match": "False",
            "validation_status": "LLM_MISSING_ITEM_E10",
            "error_code_E1_to_E10": "TODO_CLASSIFY",
            "root_cause": "",
        },
        {
            "document_id": "d1",
            "claim_id": "C2",
            "slice": "natural",
            "sub_slice": "1A",
            "domain": "AI_ML",
            "format": "pdf",
            "expected": "SUPPORTED",
            "predicted": "CONTRADICTED",
            "cell_match": "True",
            "validation_status": "OVERRIDDEN_NUMERIC_MISMATCH",
            "error_code_E1_to_E10": "TODO_CLASSIFY",
            "root_cause": "",
        },
        {
            "document_id": "d2",
            "claim_id": "C3",
            "slice": "natural",
            "sub_slice": "1A",
            "domain": "Biomedical",
            "format": "html",
            "expected": "CONTRADICTED",
            "predicted": "SUPPORTED",
            "cell_match": "False",
            "validation_status": "VERIFIED",
            "error_code_E1_to_E10": "TODO_CLASSIFY",
            "root_cause": "",
        },
        {
            "document_id": "d2",
            "claim_id": "C4",
            "slice": "natural",
            "sub_slice": "1A",
            "domain": "Biomedical",
            "format": "docx",
            "expected": "SUPPORTED",
            "predicted": "INSUFFICIENT_EVIDENCE",
            "cell_match": "False",
            "validation_status": "AMBIGUOUS_EVIDENCE",
            "error_code_E1_to_E10": "TODO_CLASSIFY",
            "root_cause": "",
        },
        {
            "document_id": "d3",
            "claim_id": "C5",
            "slice": "natural",
            "sub_slice": "1A",
            "domain": "Finance_Economics",
            "format": "docx",
            "expected": "SUPPORTED",
            "predicted": "INSUFFICIENT_EVIDENCE",
            "cell_match": "False",
            "validation_status": "DOWNGRADED_UNVERIFIED_EVIDENCE",
            "error_code_E1_to_E10": "TODO_CLASSIFY",
            "root_cause": "",
        },
        {
            "document_id": "d3",
            "claim_id": "C6",
            "slice": "natural",
            "sub_slice": "1A",
            "domain": "Finance_Economics",
            "format": "pdf",
            "expected": "WEAKLY_SUPPORTED",
            "predicted": "SUPPORTED",
            "cell_match": "True",
            "validation_status": "VERIFIED",
            "error_code_E1_to_E10": "TODO_CLASSIFY",
            "root_cause": "",
        },
    ]

    csv_path = tmp_path / "error_analysis_log.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(input_rows)

    out_md = tmp_path / "error_analysis_summary.md"
    out_json = tmp_path / "error_analysis_summary.json"
    summary_payload = analyze_csv(csv_path, out_md, out_json)

    assert summary_payload["total_errors"] == len(input_rows)
    assert len(summary_payload["all_rows"]) == len(input_rows)
    assert [r["claim_id"] for r in summary_payload["all_rows"]] == [r["claim_id"] for r in input_rows]
    assert len(summary_payload["exemplars"]) == 4
    assert sum(summary_payload["counts"].values()) == len(input_rows)
    assert all(r["error_code_E1_to_E10"] != "TODO_CLASSIFY" for r in summary_payload["all_rows"])
    assert all(r["root_cause"].strip() for r in summary_payload["all_rows"])

    disk_json = json.loads(out_json.read_text(encoding="utf-8"))
    assert len(disk_json["all_rows"]) == len(input_rows)


def test_stress_scorecard_buckets_partition_all_36_claims_and_deliverable_copy_invariants(tmp_path: Path):
    from deliverables.build_deliverables import (
        DEFAULT_PYTEST_COUNT,
        MODULE_TEST_SPECS,
        STRESS_BUCKETS,
        STRESS_GT_PATH,
        build_appendix_html,
        build_deck_html,
        build_report_html,
    )

    assert DEFAULT_PYTEST_COUNT == 87
    assert sum(cnt for _, cnt, _ in MODULE_TEST_SPECS) == DEFAULT_PYTEST_COUNT

    stress_gt = json.loads(STRESS_GT_PATH.read_text(encoding="utf-8"))
    all_cids = [
        c["claim_id"]
        for d in stress_gt["documents"]
        for c in d["claims"]
    ]
    assert len(all_cids) == 36

    bucket_hits = []
    for cid in all_cids:
        matches = [label for label, prefixes, _ in STRESS_BUCKETS if any(cid.startswith(px) for px in prefixes)]
        assert len(matches) == 1, f"{cid} matched {matches}"
        bucket_hits.append(matches[0])
    assert len(bucket_hits) == 36

    html_docs = [
        build_report_html(None, None, None, None, None, tmp_path, pytest_count=DEFAULT_PYTEST_COUNT),
        build_deck_html(None, None, None, tmp_path, pytest_count=DEFAULT_PYTEST_COUNT),
        build_appendix_html(None, None, None, None, None, pytest_count=DEFAULT_PYTEST_COUNT),
    ]
    forbidden = [
        "AWAITING_HUMAN_STOPWATCH",
        "sub-millisecond",
        "sub-ms",
        "Production-Ready PoC",
        "Zero Hallucinated Cells",
        "Cut from 4.4%",
    ]
    for doc_html in html_docs:
        for bad in forbidden:
            assert bad not in doc_html, f"Forbidden phrase '{bad}' found in generated HTML"


