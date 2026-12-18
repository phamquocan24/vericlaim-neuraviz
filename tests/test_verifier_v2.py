"""Stage 4 Verifier v2 & Layered Retrieval failure-mode regression tests."""

from retrieval import retrieve_candidate_tables
from schemas import (
    CanonicalDocument,
    CanonicalTable,
    LLMEvidenceRef,
    LLMNumericSpec,
    TableCell,
)
from verifier import finalize_claim_audit, validate_evidence_pointer, verify_numeric_claim


def _make_table(table_id: str, page_no: int, rows: list[list[str]], caption: str = "") -> CanonicalTable:
    headers = rows[0]
    cells = []
    for r_i, row in enumerate(rows):
        for c_i, text in enumerate(row):
            cells.append(
                TableCell(
                    row_idx=r_i,
                    col_idx=c_i,
                    row_label=row[0],
                    col_label=headers[c_i],
                    text=text,
                    is_column_header=(r_i == 0),
                    is_row_header=(c_i == 0 and r_i > 0),
                )
            )
    md = "\n".join("| " + " | ".join(r) + " |" for r in rows)
    return CanonicalTable(
        table_id=table_id,
        page_no=page_no,
        caption=caption,
        headers=headers,
        row_labels=[r[0] for r in rows],
        rows=rows,
        cells=cells,
        markdown=md,
    )


def test_duplicate_cell_value_triggers_ambiguity_abstention():
    table = _make_table(
        "Table 1",
        4,
        [
            ["Model", "Dataset A", "Dataset B"],
            ["Alpha", "85.0", "81.2"],
            ["Beta", "85.0", "85.0"],
        ],
    )
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=6, num_tables=1, tables=[table])

    # Vague row/col labels that fail to disambiguate the three '85.0' cells
    audit = finalize_claim_audit(
        doc=doc,
        claim_id="AMB1",
        claim_text="The model achieves 85.0.",
        section="Results",
        llm_verdict="SUPPORTED",
        confidence=0.8,
        explanation="Found 85.0 in Table 1.",
        llm_evidence_refs=[
            LLMEvidenceRef(
                table_id="Table 1",
                page_no=4,
                row_label="Proposed",
                col_label="Score",
                cell_value="85.0",
            )
        ],
        numeric_spec=LLMNumericSpec(comparison_type="absolute", claimed_value=85.0, target_cell_value="85.0"),
    )
    assert audit.verdict == "INSUFFICIENT_EVIDENCE"
    assert audit.validation_status == "AMBIGUOUS_EVIDENCE"


def test_layered_retrieval_selects_right_table_among_same_metric():
    t1 = _make_table(
        "Table 1",
        5,
        [["Model", "Accuracy (%)"], ["ResNet-50", "76.1"], ["ViT-B", "81.8"]],
        caption="ImageNet-1K classification accuracy",
    )
    t2 = _make_table(
        "Table 2",
        7,
        [["Model", "Accuracy (%)"], ["PubMedBERT", "84.5"], ["BioMistral-7B", "89.4"]],
        caption="MedQA clinical question answering accuracy",
    )
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=10, num_tables=2, tables=[t1, t2])
    ranked = retrieve_candidate_tables(doc, "On MedQA, BioMistral-7B reaches 89.4% accuracy.", top_k=2)
    assert ranked[0].table_id == "Table 2"
    assert "89.4" in ranked[0].matched_numbers


def test_inequality_operators_gt_lt_ge_le_approx():
    table = _make_table(
        "Table 2",
        8,
        [["Model", "EN-DE BLEU"], ["ConvS2S Ensemble", "26.36"], ["Transformer (big)", "28.4"]],
    )
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=10, num_tables=1, tables=[table])
    ref_big = validate_evidence_pointer(
        doc, LLMEvidenceRef(table_id="Table 2", page_no=8, row_label="Transformer (big)", col_label="EN-DE BLEU", cell_value="28.4")
    )
    ref_base = validate_evidence_pointer(
        doc, LLMEvidenceRef(table_id="Table 2", page_no=8, row_label="ConvS2S Ensemble", col_label="EN-DE BLEU", cell_value="26.36")
    )

    # "improves by over 2.0 BLEU" -> 28.4 - 26.36 = +2.04 > 2.0 -> MATCH
    gt_ok = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="percentage_points",
            comparison_operator="gt",
            claimed_value=2.0,
            target_cell_value="28.4",
            baseline_cell_value="26.36",
        ),
        [ref_big, ref_base],
    )
    assert gt_ok.performed and gt_ok.within_tolerance is True

    # "improves by over 3.0 BLEU" -> 2.04 is NOT > 3.0 -> MISMATCH
    gt_fail = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="percentage_points",
            comparison_operator="gt",
            claimed_value=3.0,
            target_cell_value="28.4",
            baseline_cell_value="26.36",
        ),
        [ref_big, ref_base],
    )
    assert gt_fail.performed and gt_fail.within_tolerance is False

    # "approximately 28 BLEU" -> within approx tolerance
    approx_ok = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="absolute",
            comparison_operator="approx",
            claimed_value=28.0,
            target_cell_value="28.4",
        ),
        [ref_big],
    )
    assert approx_ok.performed and approx_ok.within_tolerance is True


def test_uncertainty_margin_and_negative_delta():
    table = _make_table(
        "Table 1",
        3,
        [["Model", "F1 (%)"], ["Baseline", "85.0 ± 0.4"], ["Ablated", "80.0"]],
    )
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=5, num_tables=1, tables=[table])
    ref_base = validate_evidence_pointer(
        doc, LLMEvidenceRef(table_id="Table 1", page_no=3, row_label="Baseline", col_label="F1 (%)", cell_value="85.0 ± 0.4")
    )
    ref_abl = validate_evidence_pointer(
        doc, LLMEvidenceRef(table_id="Table 1", page_no=3, row_label="Ablated", col_label="F1 (%)", cell_value="80.0")
    )

    # 85.3 is within 85.0 ± 0.4
    unc_ok = verify_numeric_claim(
        LLMNumericSpec(comparison_type="absolute", claimed_value=85.3, target_cell_value="85.0 ± 0.4"),
        [ref_base],
    )
    assert unc_ok.within_tolerance is True

    # Negative delta: 80.0 - 85.0 = -5.0 pp
    neg_ok = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="percentage_points",
            claimed_value=-5.0,
            target_cell_value="80.0",
            baseline_cell_value="85.0 ± 0.4",
        ),
        [ref_abl, ref_base],
    )
    assert neg_ok.within_tolerance is True
    assert neg_ok.computed_delta_pp == -5.0


def test_missing_token_rejected_and_sci_exponent_mismatch_caught():
    table = _make_table(
        "Table 2",
        8,
        [["Model", "FLOPs", "Extra"], ["Transformer (base)", "3.3 · 10^18", "—"]],
    )
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=10, num_tables=1, tables=[table])

    # Missing dash token must never validate
    ptr_dash = validate_evidence_pointer(
        doc, LLMEvidenceRef(table_id="Table 2", page_no=8, row_label="Transformer (base)", col_label="Extra", cell_value="—")
    )
    assert ptr_dash.verified_in_document is False

    # Exponent swap 10^19 vs 10^18 must override SUPPORTED -> CONTRADICTED
    audit = finalize_claim_audit(
        doc=doc,
        claim_id="SCI1",
        claim_text="Transformer (base) requires 3.3 · 10^19 FLOPs.",
        section="Results",
        llm_verdict="SUPPORTED",
        confidence=0.9,
        explanation="Matches Table 2.",
        llm_evidence_refs=[
            LLMEvidenceRef(
                table_id="Table 2",
                page_no=8,
                row_label="Transformer (base)",
                col_label="FLOPs",
                cell_value="3.3 · 10^18",
            )
        ],
        numeric_spec=LLMNumericSpec(
            comparison_type="absolute",
            claimed_value=3.3e19,
            target_cell_value="3.3 · 10^18",
        ),
    )
    assert audit.verdict == "CONTRADICTED"
    assert audit.validation_status == "OVERRIDDEN_NUMERIC_MISMATCH"


def test_author_protection_overrides_false_contradiction():
    table = _make_table(
        "Table 2",
        8,
        [["Model", "BLEU"], ["Transformer (big)", "28.4"]],
    )
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=10, num_tables=1, tables=[table])
    # LLM erroneously says CONTRADICTED even though 28.4 == 28.4
    audit = finalize_claim_audit(
        doc=doc,
        claim_id="AP1",
        claim_text="Transformer (big) achieves 28.4 BLEU.",
        section="Abstract",
        llm_verdict="CONTRADICTED",
        confidence=0.7,
        explanation="Incorrectly flagged.",
        llm_evidence_refs=[
            LLMEvidenceRef(
                table_id="Table 2",
                page_no=8,
                row_label="Transformer (big)",
                col_label="BLEU",
                cell_value="28.4",
            )
        ],
        numeric_spec=LLMNumericSpec(
            comparison_type="absolute",
            claimed_value=28.4,
            target_cell_value="28.4",
        ),
    )
    assert audit.verdict == "INSUFFICIENT_EVIDENCE"
    assert audit.validation_status == "OVERRIDDEN_FALSE_CONTRADICTION"


def test_deep_audit_prioritizes_quantitative_results_over_background():
    from pipeline import _score_section_for_deep_audit
    from schemas import DocumentSection

    intro = DocumentSection(
        heading="Page 2",
        text="Recurrent neural networks factor computation along symbol positions of the input and output sequences.",
        priority=1,
    )
    results = DocumentSection(
        heading="Page 8",
        text="Table 2 shows Transformer (big) achieves 28.4 BLEU on EN-DE and 41.8 BLEU on EN-FR, improving by 2.04 BLEU.",
        priority=1,
    )
    assert _score_section_for_deep_audit(results) > _score_section_for_deep_audit(intro)
