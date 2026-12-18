"""Unit tests for programmatic evidence validation and deterministic numeric verification."""

from schemas import (
    CanonicalDocument,
    CanonicalTable,
    LLMEvidenceRef,
    LLMNumericSpec,
    TableCell,
)
from verifier import finalize_claim_audit, validate_evidence_pointer, verify_numeric_claim


def _sample_doc() -> CanonicalDocument:
    rows = [
        ["Model", "EN-DE BLEU", "EN-FR BLEU", "Accuracy (%)"],
        ["Baseline", "26.1", "39.2", "80.0"],
        ["Ours (Base)", "27.3 ± 0.1", "40.5", "85.0"],
        ["Ours (Big)", "**28.4***", "41.8", "88.4"],
    ]
    headers = rows[0]
    cells = []
    for r_idx, row in enumerate(rows):
        for c_idx, text in enumerate(row):
            cells.append(
                TableCell(
                    row_idx=r_idx,
                    col_idx=c_idx,
                    row_label=row[0],
                    col_label=headers[c_idx],
                    text=text,
                    is_column_header=(r_idx == 0),
                    is_row_header=(c_idx == 0 and r_idx > 0),
                )
            )
    table = CanonicalTable(
        table_id="Table 1",
        page_no=8,
        headers=headers,
        row_labels=[r[0] for r in rows],
        rows=rows,
        cells=cells,
        markdown="| Model | EN-DE BLEU | EN-FR BLEU | Accuracy (%) |\n|---|---|---|---|\n",
    )
    return CanonicalDocument(
        parse_time_sec=0.5,
        num_pages=10,
        num_tables=1,
        tables=[table],
        narrative_text="Sample paper text.",
    )


def test_validate_existing_cell_with_markdown_and_footnote():
    doc = _sample_doc()
    ref = LLMEvidenceRef(
        table_id="Table 1",
        page_no=8,
        row_label="Ours (Big)",
        col_label="EN-DE BLEU",
        cell_value="28.4",
    )
    ptr = validate_evidence_pointer(doc, ref)
    assert ptr.verified_in_document is True
    assert ptr.matched_row_idx == 3
    assert ptr.matched_col_idx == 1
    assert ptr.page_no == 8


def test_validate_cell_with_uncertainty_and_page_correction():
    doc = _sample_doc()
    ref = LLMEvidenceRef(
        table_id="Table 1",
        page_no=5,  # wrong page returned by LLM
        row_label="Ours (Base)",
        col_label="EN-DE BLEU",
        cell_value="27.3",
    )
    ptr = validate_evidence_pointer(doc, ref)
    assert ptr.verified_in_document is True
    assert ptr.page_no == 8  # corrected to actual parsed page
    assert "Page corrected" in (ptr.validation_note or "")


def test_hallucinated_cell_downgrades_to_insufficient_evidence():
    doc = _sample_doc()
    audit = finalize_claim_audit(
        doc=doc,
        claim_id="C1",
        claim_text="Ours (Big) achieves 31.5 BLEU on EN-DE.",
        section="Abstract",
        llm_verdict="SUPPORTED",
        confidence=0.92,
        explanation="Table 1 shows 31.5 BLEU.",
        llm_evidence_refs=[
            LLMEvidenceRef(
                table_id="Table 1",
                page_no=8,
                row_label="Ours (Big)",
                col_label="EN-DE BLEU",
                cell_value="31.5",  # fabricated!
            )
        ],
        numeric_spec=LLMNumericSpec(
            comparison_type="absolute",
            claimed_value=31.5,
            target_cell_value="31.5",
        ),
    )
    assert audit.verdict == "INSUFFICIENT_EVIDENCE"
    assert audit.llm_verdict == "SUPPORTED"
    assert audit.validation_status == "DOWNGRADED_UNVERIFIED_EVIDENCE"


def test_hallucinated_table_downgrades_to_insufficient_evidence():
    doc = _sample_doc()
    audit = finalize_claim_audit(
        doc=doc,
        claim_id="C2",
        claim_text="Table 9 reports 99.1% accuracy.",
        section="Results",
        llm_verdict="SUPPORTED",
        confidence=0.88,
        explanation="See Table 9.",
        llm_evidence_refs=[
            LLMEvidenceRef(
                table_id="Table 9",
                page_no=9,
                row_label="Ours",
                col_label="Accuracy",
                cell_value="99.1%",
            )
        ],
        numeric_spec=None,
    )
    assert audit.verdict == "INSUFFICIENT_EVIDENCE"
    assert audit.validation_status == "DOWNGRADED_UNVERIFIED_EVIDENCE"


def test_deterministic_absolute_numeric_override():
    doc = _sample_doc()
    # LLM cites a real cell (28.4) but wrongly marks claim "29.4" as SUPPORTED
    audit = finalize_claim_audit(
        doc=doc,
        claim_id="C3",
        claim_text="Ours (Big) achieves 29.4 BLEU on EN-DE.",
        section="Abstract",
        llm_verdict="SUPPORTED",
        confidence=0.85,
        explanation="Matches Table 1.",
        llm_evidence_refs=[
            LLMEvidenceRef(
                table_id="Table 1",
                page_no=8,
                row_label="Ours (Big)",
                col_label="EN-DE BLEU",
                cell_value="28.4",
            )
        ],
        numeric_spec=LLMNumericSpec(
            comparison_type="absolute",
            claimed_value=29.4,
            target_cell_value="28.4",
        ),
    )
    assert audit.verdict == "CONTRADICTED"
    assert audit.validation_status == "OVERRIDDEN_NUMERIC_MISMATCH"
    assert audit.numeric_check is not None
    assert audit.numeric_check.within_tolerance is False


def test_percentage_points_vs_relative_percent():
    doc = _sample_doc()
    ref_target = validate_evidence_pointer(
        doc,
        LLMEvidenceRef(
            table_id="Table 1",
            page_no=8,
            row_label="Ours (Base)",
            col_label="Accuracy (%)",
            cell_value="85.0",
        ),
    )
    ref_base = validate_evidence_pointer(
        doc,
        LLMEvidenceRef(
            table_id="Table 1",
            page_no=8,
            row_label="Baseline",
            col_label="Accuracy (%)",
            cell_value="80.0",
        ),
    )

    # 80.0 -> 85.0 is +5.0 percentage points, NOT +5.0% relative (+6.25% relative)
    pp_check = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="percentage_points",
            claimed_value=5.0,
            target_cell_value="85.0",
            baseline_cell_value="80.0",
        ),
        [ref_target, ref_base],
    )
    assert pp_check.performed is True
    assert pp_check.within_tolerance is True
    assert pp_check.computed_delta_pp == 5.0
    assert pp_check.computed_relative_pct == 6.25

    rel_wrong = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="relative_percent",
            claimed_value=5.0,
            target_cell_value="85.0",
            baseline_cell_value="80.0",
        ),
        [ref_target, ref_base],
    )
    assert rel_wrong.performed is True
    assert rel_wrong.within_tolerance is False

    rel_right = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="relative_percent",
            claimed_value=6.25,
            target_cell_value="85.0",
            baseline_cell_value="80.0",
        ),
        [ref_target, ref_base],
    )
    assert rel_right.performed is True
    assert rel_right.within_tolerance is True


def test_scientific_notation_repair_and_parsing():
    import math
    from parser import repair_scientific_notation
    from verifier import extract_primary_number

    assert repair_scientific_notation("3.3 · 1018") == "3.3 · 10^18"
    assert repair_scientific_notation("2.3 · 1019") == "2.3 · 10^19"
    assert repair_scientific_notation("1.5 × 10-4") == "1.5 × 10^-4"
    # Normal integers must not be corrupted
    assert repair_scientific_notation("1024") == "1024"
    assert repair_scientific_notation("2017") == "2017"

    assert math.isclose(extract_primary_number("3.3 · 10^18"), 3.3e18, rel_tol=1e-9)
    assert math.isclose(extract_primary_number("2.3 * 10^19"), 2.3e19, rel_tol=1e-9)
    assert math.isclose(extract_primary_number("1.5 × 10^-4"), 1.5e-4, rel_tol=1e-9)
