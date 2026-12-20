"""Stage 4 Verifier v2 & Layered Retrieval failure-mode regression tests."""

from retrieval import retrieve_candidate_tables
from schemas import (
    CanonicalDocument,
    CanonicalTable,
    EvidencePointer,
    ExtractedClaimItem,
    LLMEvidenceRef,
    LLMClaimVerificationItem,
    LLMNumericSpec,
    LLMVerificationOutput,
    TableCell,
)
from verifier import (
    VERIFIER_VERSION,
    _cell_matches_value,
    _decimal_places,
    extract_compound_delta,
    extract_primary_number,
    extract_uncertainty,
    finalize_claim_audit,
    validate_evidence_pointer,
    verify_numeric_claim,
)
import json
import re
import pytest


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


@pytest.mark.parametrize(
    "raw_text,expected",
    [
        ("(12.4)", -12.4),
        ("($1,250.5)", -1250.5),
        ("(12.4%)", -12.4),
        ("1,250.5", 1250.5),
        ("85.2 (0.4)", 85.2),
    ],
)
def test_accounting_negatives_thousands_commas_and_stddev_preservation(raw_text: str, expected: float):
    parsed = extract_primary_number(raw_text)
    assert parsed == pytest.approx(expected)


def test_cell_matches_value_rejects_bare_paren_positive_match():
    matched, _ = _cell_matches_value("(12.4)", "12.4")
    assert matched is False

    table = _make_table("Table 1", 2, [["Metric", "Net Margin (%)"], ["Q4", "(12.4)"]])
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=4, num_tables=1, tables=[table])
    ptr_mismatch = validate_evidence_pointer(
        doc, LLMEvidenceRef(table_id="Table 1", page_no=2, row_label="Q4", col_label="Net Margin (%)", cell_value="12.4")
    )
    assert ptr_mismatch.verified_in_document is False

    ptr_match = validate_evidence_pointer(
        doc, LLMEvidenceRef(table_id="Table 1", page_no=2, row_label="Q4", col_label="Net Margin (%)", cell_value="-12.4")
    )
    assert ptr_match.verified_in_document is True


def test_verify_numeric_claim_bps_vs_percent_and_equivalent_conversion():
    ref_bps = EvidencePointer(
        table_id="Table 1",
        page_no=1,
        row_label="Portfolio A",
        col_label="Yield Spread (bps)",
        cell_value="50 bps",
        matched_row_idx=1,
        matched_col_idx=1,
        verified_in_document=True,
    )
    # 50 bps vs 50% -> unit mismatch must fail tolerance
    mismatch = verify_numeric_claim(
        LLMNumericSpec(comparison_type="absolute", claimed_value=50.0, target_cell_value="50 bps"),
        [ref_bps],
        claim_text="Portfolio A yield spread is 50%.",
    )
    assert mismatch.performed is True
    assert mismatch.within_tolerance is False

    # 50 bps == 0.5% -> equivalent conversion passes
    equiv = verify_numeric_claim(
        LLMNumericSpec(comparison_type="absolute", claimed_value=0.5, target_cell_value="50 bps"),
        [ref_bps],
        claim_text="Portfolio A yield spread is 0.5%.",
    )
    assert equiv.performed is True
    assert equiv.within_tolerance is True


def test_verify_numeric_claim_directional_sign_and_distinct_cells():
    table = _make_table(
        "Table 1",
        3,
        [["Model", "F1 (%)"], ["Baseline", "85.0"], ["Proposed", "80.0"]],
    )
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=5, num_tables=1, tables=[table])
    ref_base = validate_evidence_pointer(
        doc, LLMEvidenceRef(table_id="Table 1", page_no=3, row_label="Baseline", col_label="F1 (%)", cell_value="85.0")
    )
    ref_prop = validate_evidence_pointer(
        doc, LLMEvidenceRef(table_id="Table 1", page_no=3, row_label="Proposed", col_label="F1 (%)", cell_value="80.0")
    )

    # delta_pp = 80.0 - 85.0 = -5.0, but claim states an increase -> must fail tolerance
    conflict = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="percentage_points",
            claimed_value=5.0,
            target_cell_value="80.0",
            baseline_cell_value="85.0",
        ),
        [ref_prop, ref_base],
        claim_text="Proposed increases by 5.0 pp over Baseline.",
    )
    assert conflict.performed is True
    assert conflict.computed_delta_pp == pytest.approx(-5.0)
    assert conflict.within_tolerance is False

    # Matching decrease direction passes tolerance
    aligned = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="percentage_points",
            claimed_value=5.0,
            target_cell_value="80.0",
            baseline_cell_value="85.0",
        ),
        [ref_prop, ref_base],
        claim_text="Proposed decreases by 5.0 pp compared to Baseline.",
    )
    assert aligned.performed is True
    assert aligned.within_tolerance is True

    # Distinct (row_idx, col_idx) cells required: duplicate pointer to same cell cannot satisfy comparative check
    same_cell = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="percentage_points",
            claimed_value=0.0,
            target_cell_value="80.0",
            baseline_cell_value="80.0",
        ),
        [ref_prop, ref_prop],
        claim_text="Proposed changes by 0.0 pp.",
    )
    assert not (same_cell.performed and same_cell.within_tolerance)


def test_overridden_false_contradiction_strict_guards():
    table = _make_table(
        "Table 1",
        3,
        [["Model", "F1 (%)", "Spread (bps)"], ["Baseline", "80.0", "50 bps"], ["Proposed", "85.0", "50 bps"]],
    )
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=5, num_tables=1, tables=[table])

    # 1. Comparative sign conflict -> CONTRADICTED is genuine; must NOT override to OVERRIDDEN_FALSE_CONTRADICTION
    audit_sign_conflict = finalize_claim_audit(
        doc=doc,
        claim_id="FC_GUARD_1",
        claim_text="Proposed decreases by 5.0 pp compared to Baseline.",
        section="Results",
        llm_verdict="CONTRADICTED",
        confidence=0.9,
        explanation="Proposed actually increases (+5.0 pp), contradicting the claimed decrease.",
        llm_evidence_refs=[
            LLMEvidenceRef(table_id="Table 1", page_no=3, row_label="Proposed", col_label="F1 (%)", cell_value="85.0"),
            LLMEvidenceRef(table_id="Table 1", page_no=3, row_label="Baseline", col_label="F1 (%)", cell_value="80.0"),
        ],
        numeric_spec=LLMNumericSpec(
            comparison_type="percentage_points",
            claimed_value=5.0,
            target_cell_value="85.0",
            baseline_cell_value="80.0",
        ),
    )
    assert audit_sign_conflict.verdict == "CONTRADICTED"
    assert audit_sign_conflict.validation_status != "OVERRIDDEN_FALSE_CONTRADICTION"

    # 2. Comparative claim with only 1 ref (missing distinct baseline) -> must NOT override
    audit_single_ref = finalize_claim_audit(
        doc=doc,
        claim_id="FC_GUARD_2",
        claim_text="Proposed increases by 5.0 pp over Baseline.",
        section="Results",
        llm_verdict="CONTRADICTED",
        confidence=0.85,
        explanation="Missing baseline.",
        llm_evidence_refs=[
            LLMEvidenceRef(table_id="Table 1", page_no=3, row_label="Proposed", col_label="F1 (%)", cell_value="85.0"),
        ],
        numeric_spec=LLMNumericSpec(
            comparison_type="percentage_points",
            claimed_value=5.0,
            target_cell_value="85.0",
            baseline_cell_value="80.0",
        ),
    )
    assert audit_single_ref.verdict == "CONTRADICTED"
    assert audit_single_ref.validation_status != "OVERRIDDEN_FALSE_CONTRADICTION"

    # 3. Valid comparative match with 2 distinct cells and matching sign -> DOES trigger OVERRIDDEN_FALSE_CONTRADICTION
    audit_valid_override = finalize_claim_audit(
        doc=doc,
        claim_id="FC_GUARD_3",
        claim_text="Proposed increases by 5.0 pp over Baseline.",
        section="Results",
        llm_verdict="CONTRADICTED",
        confidence=0.7,
        explanation="LLM falsely flagged a contradiction.",
        llm_evidence_refs=[
            LLMEvidenceRef(table_id="Table 1", page_no=3, row_label="Proposed", col_label="F1 (%)", cell_value="85.0"),
            LLMEvidenceRef(table_id="Table 1", page_no=3, row_label="Baseline", col_label="F1 (%)", cell_value="80.0"),
        ],
        numeric_spec=LLMNumericSpec(
            comparison_type="percentage_points",
            claimed_value=5.0,
            target_cell_value="85.0",
            baseline_cell_value="80.0",
        ),
    )
    assert audit_valid_override.verdict == "INSUFFICIENT_EVIDENCE"
    assert audit_valid_override.validation_status == "OVERRIDDEN_FALSE_CONTRADICTION"


def test_verify_claims_llm_only_serializes_per_claim_table_ids(monkeypatch):
    import pipeline

    t1 = _make_table(
        "Table 1",
        3,
        [["Model", "Accuracy (%)"], ["ResNet-50", "76.1"]],
        caption="ImageNet classification accuracy",
    )
    t2 = _make_table(
        "Table 2",
        7,
        [["Model", "Accuracy (%)"], ["BioMistral-7B", "89.4"]],
        caption="MedQA clinical question answering accuracy",
    )
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=10, num_tables=2, tables=[t1, t2])
    claims = [
        ExtractedClaimItem(
            claim_id="C1",
            claim_text="On MedQA, BioMistral-7B achieves 89.4% accuracy.",
            section="Results",
            candidate_table_ids=[],
        )
    ]

    captured = {}

    def fake_call_structured_llm(*, client, model, system_prompt, user_prompt, response_model, benchmark_mode=None):
        captured["user_prompt"] = user_prompt
        return (
            LLMVerificationOutput(
                verifications=[
                    LLMClaimVerificationItem(
                        claim_id="C1",
                        verdict="SUPPORTED",
                        confidence=0.95,
                        explanation="Matches Table 2.",
                        evidence_refs=[],
                    )
                ]
            ),
            model,
            100,
            25,
        )

    monkeypatch.setattr(pipeline, "_call_structured_llm", fake_call_structured_llm)
    _, per_claim_table_ids, _, _, _ = pipeline.verify_claims_llm_only(
        client=None,
        model_name="gemini-3.1-flash-lite",
        doc=doc,
        claims=claims,
        benchmark_mode=True,
    )

    m = re.search(r"<CLAIMS_TO_AUDIT>\s*(.*?)\s*</CLAIMS_TO_AUDIT>", captured["user_prompt"], re.DOTALL)
    assert m is not None
    serialized_claims = json.loads(m.group(1))
    assert serialized_claims[0]["claim_id"] == "C1"
    assert "Table 2" in per_claim_table_ids["C1"]
    assert serialized_claims[0]["candidate_table_ids"] == per_claim_table_ids["C1"]


def test_verifier_v21_leading_dot_decimals_and_uncertainty():
    assert VERIFIER_VERSION == "v2.1"

    assert extract_primary_number(".98785") == pytest.approx(0.98785)
    assert extract_primary_number(".94629") == pytest.approx(0.94629)
    assert extract_primary_number(".99345") == pytest.approx(0.99345)
    assert extract_primary_number("(.98785)") == pytest.approx(-0.98785)
    assert extract_primary_number("90.6±.2") == pytest.approx(90.6)
    assert extract_uncertainty("90.6±.2") == pytest.approx(0.2)
    assert extract_primary_number("70.4±.1") == pytest.approx(70.4)
    assert extract_uncertainty("70.4±.1") == pytest.approx(0.1)
    assert extract_primary_number("1.5e-4") == pytest.approx(1.5e-4)
    assert extract_primary_number(".5e-3") == pytest.approx(5e-4)

    assert _decimal_places(".98785") == 5
    assert _cell_matches_value(".98785", "0.98785") == (True, 0.85)

    table = _make_table(
        "Table 3",
        6,
        [["Model", "R2", "MAE"], ["Transformer-FNSPID", ".98785", ".94629"], ["Linear", ".99345", "90.6±.2"]],
    )
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=8, num_tables=1, tables=[table])

    ref = validate_evidence_pointer(
        doc,
        LLMEvidenceRef(
            table_id="Table 3",
            page_no=6,
            row_label="Transformer-FNSPID",
            col_label="R2",
            cell_value="0.98785",
        ),
    )
    assert ref.verified_in_document is True
    assert ref.cell_value == ".98785"

    res = verify_numeric_claim(
        LLMNumericSpec(comparison_type="absolute", claimed_value=0.98785, target_cell_value=".98785"),
        [ref],
        claim_text="Transformer-FNSPID reaches an R2 of 0.98785.",
    )
    assert res.performed is True
    assert res.within_tolerance is True
    assert res.evidence_value == pytest.approx(0.98785)

    audit = finalize_claim_audit(
        doc=doc,
        claim_id="LD1",
        claim_text="Transformer-FNSPID achieves 0.98785 R2.",
        section="Results",
        llm_verdict="SUPPORTED",
        confidence=0.95,
        explanation="Matches Table 3.",
        llm_evidence_refs=[
            LLMEvidenceRef(
                table_id="Table 3",
                page_no=6,
                row_label="Transformer-FNSPID",
                col_label="R2",
                cell_value="0.98785",
            )
        ],
        numeric_spec=LLMNumericSpec(comparison_type="absolute", claimed_value=0.98785, target_cell_value=".98785"),
    )
    assert audit.verdict == "SUPPORTED"
    assert audit.validation_status == "VERIFIED"


@pytest.mark.parametrize(
    "raw_cell,expected_primary,expected_delta",
    [
        ("51.8 \r\n\n+1.5", 51.8, 1.5),
        ("46.9 \r\n\n-3.4", 46.9, -3.4),
        ("50.0 \r\n\n-0.3", 50.0, -0.3),
        ("51.7  +1.4", 51.7, 1.4),
        ("51.8 (+1.5)", 51.8, 1.5),
        ("46.9 (-3.4)", 46.9, -3.4),
    ],
)
def test_extract_compound_delta_positive_cases(raw_cell: str, expected_primary: float, expected_delta: float):
    assert extract_primary_number(raw_cell) == pytest.approx(expected_primary)
    assert extract_compound_delta(raw_cell) == pytest.approx(expected_delta)


@pytest.mark.parametrize(
    "raw_cell",
    [
        None,
        "",
        "—",
        "Top-1 +1.5",
        "Model-A +2.0",
        "0.0016 - 0.12",
        "0.0016-0.12",
        "85.2 (0.4)",
        "60.9 \r\n\n±1.5",
        "60.9 +/- 1.5",
        "3.3 · 10^18",
        "1.5 × 10^-4",
        "2.36e-4",
        "363B Finance tokens + 345B public tokens",
    ],
)
def test_extract_compound_delta_non_regression_guards(raw_cell):
    assert extract_compound_delta(raw_cell) is None


def test_cell_matches_value_compound_signed_delta():
    assert _cell_matches_value("51.8 \r\n\n+1.5", "+1.5") == (True, 0.85)
    assert _cell_matches_value("46.9 \r\n\n-3.4", "-3.4") == (True, 0.85)
    # Unsigned claim value should not match compound delta via sign shortcut
    assert _cell_matches_value("51.8 \r\n\n+1.5", "1.5") == (False, 0.0)
    # Exact cell match keeps 1.0 priority
    assert _cell_matches_value("+1.5", "+1.5") == (True, 1.0)


def test_compound_delta_verify_numeric_claim_and_finalize_audit():
    table = _make_table(
        "Table 4",
        7,
        [
            ["Model", "Avg. (%)", "Spread (bps)"],
            ["Mistral-7B", "46.9 \r\n\n-3.4", "50 bps"],
            ["BioMistral-7B", "51.8 \r\n\n+1.5", "150 bps"],
        ],
    )
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=9, num_tables=1, tables=[table])

    ref_bio = validate_evidence_pointer(
        doc,
        LLMEvidenceRef(table_id="Table 4", page_no=7, row_label="BioMistral-7B", col_label="Avg. (%)", cell_value="51.8 \r\n\n+1.5"),
    )
    ref_mis = validate_evidence_pointer(
        doc,
        LLMEvidenceRef(table_id="Table 4", page_no=7, row_label="Mistral-7B", col_label="Avg. (%)", cell_value="46.9 \r\n\n-3.4"),
    )
    assert ref_bio.verified_in_document is True
    assert ref_mis.verified_in_document is True

    # Case A (absolute): primary 51.8, positive delta +1.5, negative delta -3.4
    abs_primary = verify_numeric_claim(
        LLMNumericSpec(comparison_type="absolute", claimed_value=51.8, target_cell_value="51.8 \r\n\n+1.5"),
        [ref_bio],
        claim_text="BioMistral-7B achieves 51.8% average accuracy.",
    )
    assert abs_primary.performed and abs_primary.within_tolerance is True
    assert abs_primary.evidence_value == pytest.approx(51.8)

    abs_pos_delta = verify_numeric_claim(
        LLMNumericSpec(comparison_type="absolute", claimed_value=1.5, target_cell_value="+1.5"),
        [ref_mis, ref_bio],
        claim_text="BioMistral-7B improves by +1.5%.",
    )
    assert abs_pos_delta.performed and abs_pos_delta.within_tolerance is True
    assert abs_pos_delta.evidence_value == pytest.approx(1.5)

    abs_neg_delta = verify_numeric_claim(
        LLMNumericSpec(comparison_type="absolute", claimed_value=-3.4, target_cell_value="-3.4"),
        [ref_bio, ref_mis],
        claim_text="Mistral-7B shows a -3.4 delta.",
    )
    assert abs_neg_delta.performed and abs_neg_delta.within_tolerance is True
    assert abs_neg_delta.evidence_value == pytest.approx(-3.4)

    # Case B 1-cell (baseline_cell_value=None): positive & directional drop
    one_cell_pos = verify_numeric_claim(
        LLMNumericSpec(comparison_type="percentage_points", claimed_value=1.5, target_cell_value="51.8 \r\n\n+1.5"),
        [ref_bio],
        claim_text="BioMistral-7B improves by 1.5 percentage points.",
    )
    assert one_cell_pos.performed and one_cell_pos.within_tolerance is True
    assert one_cell_pos.baseline_value is None
    assert one_cell_pos.computed_delta_pp == pytest.approx(1.5)

    one_cell_drop = verify_numeric_claim(
        LLMNumericSpec(comparison_type="percentage_points", claimed_value=3.4, target_cell_value="46.9 \r\n\n-3.4"),
        [ref_mis],
        claim_text="Mistral-7B drops by 3.4 percentage points.",
    )
    assert one_cell_drop.performed and one_cell_drop.within_tolerance is True
    assert one_cell_drop.computed_delta_pp == pytest.approx(-3.4)

    # Case B 2-cell fallback when baseline_cell_value is omitted or unmatched (target_cell_value="+1.5" resolves ref_bio)
    two_cell_fallback = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="percentage_points",
            claimed_value=1.5,
            target_cell_value="+1.5",
            baseline_cell_value=None,
        ),
        [ref_mis, ref_bio],
        claim_text="BioMistral-7B gains 1.5 pp.",
    )
    assert two_cell_fallback.performed and two_cell_fallback.within_tolerance is True
    assert two_cell_fallback.computed_delta_pp == pytest.approx(1.5)
    assert two_cell_fallback.baseline_value == pytest.approx(46.9)

    # Case B 2-cell explicit baseline matched -> MUST NOT use compound delta fallback
    explicit_two_cell = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="percentage_points",
            claimed_value=1.5,
            target_cell_value="51.8 \r\n\n+1.5",
            baseline_cell_value="46.9 \r\n\n-3.4",
        ),
        [ref_bio, ref_mis],
        claim_text="BioMistral-7B outperforms Mistral-7B by 1.5 pp.",
    )
    assert explicit_two_cell.performed and explicit_two_cell.within_tolerance is False
    assert explicit_two_cell.computed_delta_pp == pytest.approx(4.9)

    # Operators (gt, approx) on compound deltas
    op_gt = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="percentage_points",
            comparison_operator="gt",
            claimed_value=1.0,
            target_cell_value="51.8 \r\n\n+1.5",
        ),
        [ref_bio],
        claim_text="BioMistral-7B improves by over 1.0 pp.",
    )
    assert op_gt.performed and op_gt.within_tolerance is True

    op_approx = verify_numeric_claim(
        LLMNumericSpec(
            comparison_type="percentage_points",
            comparison_operator="approx",
            claimed_value=1.4,
            target_cell_value="51.8 \r\n\n+1.5",
        ),
        [ref_bio],
        claim_text="BioMistral-7B improves by approximately 1.4 pp.",
    )
    assert op_approx.performed and op_approx.within_tolerance is True

    # Unit mismatch rejection & valid bps <-> pp conversion on compound deltas
    bps_mismatch = verify_numeric_claim(
        LLMNumericSpec(comparison_type="percentage_points", claimed_value=1.5, target_cell_value="51.8 \r\n\n+1.5"),
        [ref_bio],
        claim_text="BioMistral-7B improves by 1.5 bps.",
    )
    assert bps_mismatch.performed and bps_mismatch.within_tolerance is False

    bps_equiv = verify_numeric_claim(
        LLMNumericSpec(comparison_type="percentage_points", claimed_value=150.0, target_cell_value="51.8 \r\n\n+1.5"),
        [ref_bio],
        claim_text="BioMistral-7B improves by 150 bps.",
    )
    assert bps_equiv.performed and bps_equiv.within_tolerance is True

    # Sign-conflict & wrong-value rejections
    sign_drop_vs_pos = verify_numeric_claim(
        LLMNumericSpec(comparison_type="percentage_points", claimed_value=1.5, target_cell_value="51.8 \r\n\n+1.5"),
        [ref_bio],
        claim_text="BioMistral-7B drops by 1.5 pp.",
    )
    assert sign_drop_vs_pos.performed and sign_drop_vs_pos.within_tolerance is False

    sign_pos_vs_neg = verify_numeric_claim(
        LLMNumericSpec(comparison_type="percentage_points", claimed_value=3.4, target_cell_value="46.9 \r\n\n-3.4"),
        [ref_mis],
        claim_text="Mistral-7B changes by 3.4 pp.",
    )
    assert sign_pos_vs_neg.performed and sign_pos_vs_neg.within_tolerance is False

    wrong_val = verify_numeric_claim(
        LLMNumericSpec(comparison_type="percentage_points", claimed_value=2.9, target_cell_value="51.8 \r\n\n+1.5"),
        [ref_bio],
        claim_text="BioMistral-7B improves by 2.9 pp.",
    )
    assert wrong_val.performed and wrong_val.within_tolerance is False

    # finalize_claim_audit: SUPPORTED compound claim stays SUPPORTED; 1-cell CONTRADICTED is NOT overridden by Rule 4
    audit_supported = finalize_claim_audit(
        doc=doc,
        claim_id="CD_SUP",
        claim_text="BioMistral-7B improves by +1.5 pp.",
        section="Results",
        llm_verdict="SUPPORTED",
        confidence=0.92,
        explanation="Table 4 shows +1.5.",
        llm_evidence_refs=[
            LLMEvidenceRef(table_id="Table 4", page_no=7, row_label="BioMistral-7B", col_label="Avg. (%)", cell_value="+1.5")
        ],
        numeric_spec=LLMNumericSpec(comparison_type="percentage_points", claimed_value=1.5, target_cell_value="+1.5"),
    )
    assert audit_supported.verdict == "SUPPORTED"
    assert audit_supported.validation_status == "VERIFIED"

    audit_1cell_contra = finalize_claim_audit(
        doc=doc,
        claim_id="CD_GUARD_1CELL",
        claim_text="BioMistral-7B improves by 1.5 pp.",
        section="Results",
        llm_verdict="CONTRADICTED",
        confidence=0.8,
        explanation="Single ref only.",
        llm_evidence_refs=[
            LLMEvidenceRef(table_id="Table 4", page_no=7, row_label="BioMistral-7B", col_label="Avg. (%)", cell_value="51.8 \r\n\n+1.5")
        ],
        numeric_spec=LLMNumericSpec(comparison_type="percentage_points", claimed_value=1.5, target_cell_value="51.8 \r\n\n+1.5"),
    )
    assert audit_1cell_contra.verdict == "CONTRADICTED"
    assert audit_1cell_contra.validation_status != "OVERRIDDEN_FALSE_CONTRADICTION"
