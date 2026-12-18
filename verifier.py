"""Programmatic evidence validation and deterministic Python numeric verification (Verifier v2)."""

from __future__ import annotations

import math
import re
from typing import List, Optional, Tuple

from schemas import (
    CanonicalDocument,
    CanonicalTable,
    ClaimAudit,
    EvidencePointer,
    LLMEvidenceRef,
    LLMNumericSpec,
    NumericCheckResult,
    NumericOperator,
    TableCell,
    Verdict,
)

# --- Normalization Helpers ---

_FOOTNOTE_RE = re.compile(r"[*†‡§¶]+$")
_MD_EMPH_RE = re.compile(r"(\*\*|__|\*|_|`)")
_WS_RE = re.compile(r"\s+")
_SCI_PARSE_RE = re.compile(r"([-+]?\d+(?:\.\d+)?)\s*(?:[·•×⋅\*xX]\s*10\^?|\s*[eE])\s*([+-]?\d+)")
_NUM_RE = re.compile(r"[-+]?\d{1,3}(?:,\d{3})*(?:\.\d+)?|[-+]?\d+(?:\.\d+)?")
_UNCERTAINTY_RE = re.compile(r"(?:±|\+/-)\s*(\d+(?:\.\d+)?)")

_MISSING_TOKENS = {"", "-", "—", "–", "--", "---", "n/a", "na", "nan", "none", "null", "n.a."}
AMBIGUITY_SCORE_EPS = 0.15


def is_missing_token(text: Optional[str]) -> bool:
    if text is None:
        return True
    cleaned = re.sub(r"(\*\*|__|`|\s+)", "", str(text)).strip().lower()
    return cleaned in _MISSING_TOKENS


def normalize_text(text: Optional[str]) -> str:
    """Normalize cell or label text for deterministic matching without losing numeric meaning."""
    if not text:
        return ""
    s = re.sub(r"(\*\*|__|`)", "", str(text)).strip()
    s = _FOOTNOTE_RE.sub("", s).strip()
    # Unify multiplication symbols in scientific notation (·, ×, •, ⋅ -> *)
    s = re.sub(r"[·•×⋅]", "*", s)
    s = _WS_RE.sub(" ", s)
    return s.lower()


def normalize_table_id(table_id: Optional[str]) -> str:
    if not table_id:
        return ""
    s = normalize_text(table_id)
    m = re.search(r"(\d+)", s)
    if m:
        return f"table {m.group(1)}"
    return s


def extract_uncertainty(text: Optional[str]) -> Optional[float]:
    """Extract the ± uncertainty margin from a cell string (e.g. '85.2 ± 0.4' -> 0.4)."""
    if not text:
        return None
    m = _UNCERTAINTY_RE.search(str(text))
    if not m:
        return None
    try:
        return abs(float(m.group(1)))
    except ValueError:
        return None


def extract_primary_number(text: Optional[str]) -> Optional[float]:
    """Extract the leading numeric value (including scientific notation like '3.3 · 10^18' -> 3.3e18)."""
    if text is None or is_missing_token(text):
        return None
    cleaned = re.sub(r"(\*\*|__|`)", "", str(text)).strip()
    # If uncertainty '±' or '+/-' is present, take the primary value before it
    for sep in ("±", "+/-", "± "):
        if sep in cleaned:
            cleaned = cleaned.split(sep, 1)[0].strip()
    sci_m = _SCI_PARSE_RE.search(cleaned)
    if sci_m:
        try:
            mantissa = float(sci_m.group(1))
            exponent = int(sci_m.group(2))
            return mantissa * (10.0 ** exponent)
        except (ValueError, OverflowError):
            pass
    cleaned = _MD_EMPH_RE.sub("", cleaned).strip()
    m = _NUM_RE.search(cleaned)
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _decimal_places(val_str: str) -> int:
    m = _NUM_RE.search(val_str)
    if not m:
        return 0
    num = m.group(0)
    if "." not in num:
        return 0
    return len(num.split(".", 1)[1])


def _token_overlap(a: str, b: str) -> float:
    ta = set(re.findall(r"[a-z0-9]+", normalize_text(a)))
    tb = set(re.findall(r"[a-z0-9]+", normalize_text(b)))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(1, len(ta | tb))


# --- 1. Programmatic Evidence Validation (with Multi-Cell Ambiguity Guardrail) ---


def find_table(doc: CanonicalDocument, table_id: Optional[str]) -> Optional[CanonicalTable]:
    target = normalize_table_id(table_id)
    if not target:
        return None
    for t in doc.tables:
        if normalize_table_id(t.table_id) == target:
            return t
    return None


def _cell_matches_value(cell_text: str, claimed_cell_value: str) -> Tuple[bool, float]:
    """Return (is_match, match_score) checking if a parsed table cell genuinely matches claimed_cell_value."""
    if is_missing_token(cell_text) or is_missing_token(claimed_cell_value):
        return False, 0.0

    nc = normalize_text(cell_text)
    nv = normalize_text(claimed_cell_value)
    if not nc or not nv:
        return False, 0.0

    # Exact normalized match
    if nc == nv:
        return True, 1.0

    # Strip % sign or surrounding parentheses for exact string match
    nc_bare = nc.replace("%", "").strip("() ")
    nv_bare = nv.replace("%", "").strip("() ")
    if nc_bare and nc_bare == nv_bare:
        return True, 0.95

    # Substring match for cells with uncertainty/annotations like '28.4 ± 0.1' vs '28.4'
    if nv_bare and len(nv_bare) >= 2 and nv_bare in nc_bare:
        c_num = extract_primary_number(nc)
        v_num = extract_primary_number(nv)
        if c_num is not None and v_num is not None:
            if math.isclose(c_num, v_num, rel_tol=1e-6, abs_tol=1e-6):
                return True, 0.9
        else:
            return True, 0.8

    # Numeric equality match (e.g. '1,200' vs '1200', '28.40' vs '28.4', '3.3 * 10^18' vs '3.3e18')
    c_num = extract_primary_number(nc)
    v_num = extract_primary_number(nv)
    if c_num is not None and v_num is not None and math.isclose(c_num, v_num, rel_tol=1e-6, abs_tol=1e-6):
        return True, 0.85

    return False, 0.0


def validate_evidence_pointer(
    doc: CanonicalDocument,
    ref: LLMEvidenceRef,
) -> EvidencePointer:
    """Verify that an LLM-cited table, page, row/col, and cell value uniquely exist in the parsed document."""
    table = find_table(doc, ref.table_id)
    if table is None:
        return EvidencePointer(
            table_id=ref.table_id,
            page_no=ref.page_no,
            row_label=ref.row_label,
            col_label=ref.col_label,
            cell_value=ref.cell_value,
            verified_in_document=False,
            validation_note=f"Table '{ref.table_id}' does not exist in the parsed document.",
        )

    if is_missing_token(ref.cell_value):
        return EvidencePointer(
            table_id=table.table_id,
            page_no=table.page_no,
            row_label=ref.row_label,
            col_label=ref.col_label,
            cell_value=ref.cell_value,
            verified_in_document=False,
            validation_note=f"Cited cell value '{ref.cell_value}' is a missing/empty placeholder token.",
        )

    candidates: List[Tuple[float, float, TableCell]] = []

    for cell in table.cells:
        val_ok, val_score = _cell_matches_value(cell.text, ref.cell_value)
        if not val_ok:
            continue

        row_sim = _token_overlap(cell.row_label, ref.row_label)
        col_sim = _token_overlap(cell.col_label, ref.col_label)
        if row_sim == 0.0 and 0 <= cell.row_idx < len(table.rows):
            full_row_str = " ".join(table.rows[cell.row_idx])
            row_sim = _token_overlap(full_row_str, ref.row_label) * 0.8

        label_sim = row_sim + col_sim
        total_score = val_score * 2.0 + label_sim
        candidates.append((total_score, label_sim, cell))

    if not candidates:
        return EvidencePointer(
            table_id=table.table_id,
            page_no=table.page_no,
            row_label=ref.row_label,
            col_label=ref.col_label,
            cell_value=ref.cell_value,
            verified_in_document=False,
            candidate_match_count=0,
            validation_note=(
                f"Cell value '{ref.cell_value}' was not found in {table.table_id} "
                f"(Page {table.page_no})."
            ),
        )

    candidates.sort(key=lambda x: x[0], reverse=True)
    top_score, top_label_sim, best_cell = candidates[0]

    # Multi-cell ambiguity guardrail: if >=2 distinct cells tie closely and labels don't uniquely disambiguate
    if len(candidates) >= 2:
        second_score, _, second_cell = candidates[1]
        is_distinct = (best_cell.row_idx, best_cell.col_idx) != (second_cell.row_idx, second_cell.col_idx)
        if is_distinct and (top_score - second_score) <= AMBIGUITY_SCORE_EPS and top_label_sim < 1.2:
            return EvidencePointer(
                table_id=table.table_id,
                page_no=table.page_no,
                row_label=ref.row_label,
                col_label=ref.col_label,
                cell_value=ref.cell_value,
                matched_row_idx=best_cell.row_idx,
                matched_col_idx=best_cell.col_idx,
                verified_in_document=False,
                ambiguous_match=True,
                candidate_match_count=len(candidates),
                validation_note=(
                    f"Ambiguous cell match in {table.table_id}: {len(candidates)} cells matched "
                    f"'{ref.cell_value}' (e.g. [{best_cell.row_idx},{best_cell.col_idx}] vs "
                    f"[{second_cell.row_idx},{second_cell.col_idx}]) without clear row/column disambiguation."
                ),
            )

    notes: List[str] = []
    if ref.page_no != table.page_no:
        notes.append(f"Page corrected from {ref.page_no} to actual parsed page {table.page_no}.")
    notes.append(
        f"Verified cell [{best_cell.row_idx}, {best_cell.col_idx}] = '{best_cell.text}' in {table.table_id}."
    )

    return EvidencePointer(
        table_id=table.table_id,
        page_no=table.page_no,
        row_label=best_cell.row_label or ref.row_label,
        col_label=best_cell.col_label or ref.col_label,
        cell_value=best_cell.text,
        matched_row_idx=best_cell.row_idx,
        matched_col_idx=best_cell.col_idx,
        verified_in_document=True,
        ambiguous_match=False,
        candidate_match_count=len(candidates),
        validation_note=" ".join(notes),
    )


# --- 2. Deterministic Python Numeric Verification (v2: Inequalities, ±, Approx, Negative Deltas) ---


def _evaluate_operator(
    actual: float,
    claimed: float,
    operator: NumericOperator,
    tolerance: float,
) -> Tuple[bool, float]:
    """Evaluate actual <op> claimed with rounding tolerance. Returns (satisfied, difference)."""
    diff = abs(actual - claimed)
    if diff < 1e-9:
        diff = 0.0

    if operator == "eq":
        return diff <= tolerance, diff
    if operator == "approx":
        approx_tol = max(tolerance, abs(claimed) * 0.05, 0.5)
        return diff <= approx_tol, diff
    if operator == "gt":
        return actual > claimed - 1e-9, diff
    if operator == "ge":
        return actual >= claimed - tolerance, diff
    if operator == "lt":
        return actual < claimed + 1e-9, diff
    if operator == "le":
        return actual <= claimed + tolerance, diff
    return diff <= tolerance, diff


def verify_numeric_claim(
    numeric_spec: Optional[LLMNumericSpec],
    verified_refs: List[EvidencePointer],
) -> NumericCheckResult:
    """Deterministically verify absolute values, pp deltas, relative %, inequalities, ±, and rounding."""
    if numeric_spec is None or numeric_spec.comparison_type == "none":
        return NumericCheckResult(performed=False, comparison_type="none")

    if numeric_spec.claimed_value is None:
        return NumericCheckResult(
            performed=False,
            comparison_type=numeric_spec.comparison_type,
            comparison_operator=numeric_spec.comparison_operator,
            note="No numeric claimed_value provided for deterministic check.",
        )

    claimed = float(numeric_spec.claimed_value)
    operator: NumericOperator = numeric_spec.comparison_operator or "eq"

    claimed_str = f"{claimed:g}"
    dec = _decimal_places(claimed_str)
    base_tolerance = max((0.5 * (10 ** (-dec))) + 1e-6, 0.05 if dec >= 1 else 0.5)
    # Relative tolerance for large scientific notation values (e.g. 3.3e18)
    if abs(claimed) >= 1e5:
        base_tolerance = max(base_tolerance, abs(claimed) * 0.02)

    verified_values = [
        (ref, extract_primary_number(ref.cell_value), extract_uncertainty(ref.cell_value))
        for ref in verified_refs
        if ref.verified_in_document
    ]
    verified_values = [(r, v, u) for r, v, u in verified_values if v is not None]

    if not verified_values:
        return NumericCheckResult(
            performed=False,
            comparison_type=numeric_spec.comparison_type,
            comparison_operator=operator,
            claimed_value=claimed,
            note="No verified numeric table cells available for arithmetic check.",
        )

    # Case A: Absolute value match (or inequality / approx)
    if numeric_spec.comparison_type == "absolute":
        target_num = extract_primary_number(numeric_spec.target_cell_value)
        matched_val = None
        matched_unc = None
        if target_num is not None:
            for _, v, u in verified_values:
                if math.isclose(v, target_num, rel_tol=1e-6, abs_tol=1e-6):
                    matched_val, matched_unc = v, u
                    break
        if matched_val is None:
            _, matched_val, matched_unc = verified_values[0]

        tolerance = max(base_tolerance, matched_unc or 0.0)
        ok, diff = _evaluate_operator(matched_val, claimed, operator, tolerance)
        return NumericCheckResult(
            performed=True,
            comparison_type="absolute",
            comparison_operator=operator,
            claimed_value=claimed,
            evidence_value=matched_val,
            difference=round(diff, 4),
            tolerance=round(tolerance, 4),
            within_tolerance=ok,
            note=(
                f"Absolute check ({operator}): verified cell {matched_val:g} vs claimed {claimed:g} "
                f"(|diff|={diff:.4g}, tol={tolerance:.4g}) -> {'MATCH' if ok else 'MISMATCH'}."
            ),
        )

    # Case B: Percentage points or relative percent change (requires 2 verified cells)
    target_num = extract_primary_number(numeric_spec.target_cell_value)
    base_num = extract_primary_number(numeric_spec.baseline_cell_value)

    verified_nums = [v for _, v, _ in verified_values]
    if target_num is None or not any(math.isclose(v, target_num, rel_tol=1e-6, abs_tol=1e-6) for v in verified_nums):
        target_num = verified_nums[0]
    if base_num is None or not any(math.isclose(v, base_num, rel_tol=1e-6, abs_tol=1e-6) for v in verified_nums):
        base_num = verified_nums[1] if len(verified_nums) >= 2 else None

    if base_num is None:
        return NumericCheckResult(
            performed=False,
            comparison_type=numeric_spec.comparison_type,
            comparison_operator=operator,
            claimed_value=claimed,
            evidence_value=target_num,
            note="Comparative numeric check requires both target and baseline verified cells.",
        )

    delta_pp = target_num - base_num
    rel_pct = ((target_num - base_num) / abs(base_num) * 100.0) if base_num != 0 else None

    if numeric_spec.comparison_type == "percentage_points":
        # Support both signed delta (-5.0) and unsigned magnitude (5.0 for "drops by 5.0 pp")
        actual_for_op = delta_pp if claimed < 0 else abs(delta_pp)
        ok, diff = _evaluate_operator(actual_for_op, claimed, operator, base_tolerance)
        # If claimed is positive but delta_pp is negative, still verify sign when operator is gt/ge
        rel_str = f"{rel_pct:+.2f}%" if rel_pct is not None else "N/A"
        return NumericCheckResult(
            performed=True,
            comparison_type="percentage_points",
            comparison_operator=operator,
            claimed_value=claimed,
            evidence_value=target_num,
            baseline_value=base_num,
            computed_delta_pp=round(delta_pp, 4),
            computed_relative_pct=round(rel_pct, 4) if rel_pct is not None else None,
            difference=round(diff, 4),
            tolerance=round(base_tolerance, 4),
            within_tolerance=ok,
            note=(
                f"Delta (pp, {operator}) check: {target_num:g} - {base_num:g} = {delta_pp:+.4g} pp "
                f"(relative change: {rel_str}); claimed {claimed:g} "
                f"(|diff|={diff:.4g}, tol={base_tolerance:.4g}) -> {'MATCH' if ok else 'MISMATCH'}."
            ),
        )

    if numeric_spec.comparison_type == "relative_percent":
        if rel_pct is None:
            return NumericCheckResult(
                performed=False,
                comparison_type="relative_percent",
                comparison_operator=operator,
                claimed_value=claimed,
                evidence_value=target_num,
                baseline_value=base_num,
                note="Cannot compute relative percentage change with baseline = 0.",
            )
        rel_tol = max(base_tolerance, 0.15)
        actual_for_op = rel_pct if claimed < 0 else abs(rel_pct)
        ok, diff = _evaluate_operator(actual_for_op, claimed, operator, rel_tol)
        return NumericCheckResult(
            performed=True,
            comparison_type="relative_percent",
            comparison_operator=operator,
            claimed_value=claimed,
            evidence_value=target_num,
            baseline_value=base_num,
            computed_delta_pp=round(delta_pp, 4),
            computed_relative_pct=round(rel_pct, 4),
            difference=round(diff, 4),
            tolerance=round(rel_tol, 4),
            within_tolerance=ok,
            note=(
                f"Relative % ({operator}) check: ({target_num:g} - {base_num:g}) / |{base_num:g}| = {rel_pct:+.2f}% "
                f"(additive delta: {delta_pp:+.4g} pp); claimed {claimed:g}% "
                f"(|diff|={diff:.4g}, tol={rel_tol:.4g}) -> {'MATCH' if ok else 'MISMATCH'}."
            ),
        )

    return NumericCheckResult(performed=False, comparison_type="none")


# --- 3. Combine LLM Output + Programmatic Grounding & Author Protection ---


def finalize_claim_audit(
    doc: CanonicalDocument,
    claim_id: str,
    claim_text: str,
    section: str,
    llm_verdict: Verdict,
    confidence: float,
    explanation: str,
    llm_evidence_refs: List[LLMEvidenceRef],
    numeric_spec: Optional[LLMNumericSpec],
    retrieved_table_ids: Optional[List[str]] = None,
) -> ClaimAudit:
    """Validate LLM evidence pointers and numeric reasoning against parsed document ground truth."""
    validated_refs = [validate_evidence_pointer(doc, ref) for ref in llm_evidence_refs]
    verified_refs = [r for r in validated_refs if r.verified_in_document]
    ambiguous_refs = [r for r in validated_refs if r.ambiguous_match]

    final_verdict: Verdict = llm_verdict
    final_explanation = explanation.strip()
    validation_status = "NO_EVIDENCE_CLAIMED"

    # Rule 1: Multi-cell ambiguity guardrail -> conservative abstention
    if llm_verdict != "INSUFFICIENT_EVIDENCE" and ambiguous_refs and not verified_refs:
        final_verdict = "INSUFFICIENT_EVIDENCE"
        validation_status = "AMBIGUOUS_EVIDENCE"
        reasons = "; ".join(r.validation_note or "Ambiguous cell pointer" for r in ambiguous_refs)
        final_explanation = (
            f"[Abstained from {llm_verdict} -> INSUFFICIENT_EVIDENCE due to multi-cell ambiguity] "
            f"{reasons} Original reasoning: {final_explanation}"
        )
    # Rule 2: Never allow SUPPORTED / CONTRADICTED / WEAKLY_SUPPORTED without verified document evidence
    elif llm_verdict != "INSUFFICIENT_EVIDENCE":
        if not verified_refs:
            final_verdict = "INSUFFICIENT_EVIDENCE"
            validation_status = "DOWNGRADED_UNVERIFIED_EVIDENCE"
            reasons = "; ".join(r.validation_note or "Unverified pointer" for r in validated_refs)
            if not reasons:
                reasons = "LLM did not provide any evidence pointer."
            final_explanation = (
                f"[Downgraded from {llm_verdict} -> INSUFFICIENT_EVIDENCE] "
                f"Referenced evidence could not be verified in the parsed tables ({reasons}). "
                f"Original reasoning: {final_explanation}"
            )
        else:
            validation_status = "VERIFIED"

    # Rule 3: Deterministic Python numeric verification on verified cells
    numeric_check = verify_numeric_claim(numeric_spec, verified_refs)

    if (
        numeric_check.performed
        and numeric_check.within_tolerance is False
        and final_verdict == "SUPPORTED"
    ):
        final_verdict = "CONTRADICTED"
        validation_status = "OVERRIDDEN_NUMERIC_MISMATCH"
        final_explanation = (
            f"[Overridden from SUPPORTED -> CONTRADICTED by deterministic numeric check] "
            f"{numeric_check.note} Original reasoning: {final_explanation}"
        )
    # Rule 4 (Author Protection): Prevent false contradiction when Python confirms values match
    elif (
        numeric_check.performed
        and numeric_check.within_tolerance is True
        and final_verdict == "CONTRADICTED"
    ):
        final_verdict = "INSUFFICIENT_EVIDENCE"
        validation_status = "OVERRIDDEN_FALSE_CONTRADICTION"
        final_explanation = (
            f"[Author-protection override: CONTRADICTED -> INSUFFICIENT_EVIDENCE for human review] "
            f"Deterministic numeric check found values within tolerance ({numeric_check.note}). "
            f"Original reasoning: {final_explanation}"
        )

    primary_evidence = verified_refs[0] if verified_refs else (validated_refs[0] if validated_refs else None)

    return ClaimAudit(
        claim_id=claim_id,
        claim_text=claim_text,
        section=section,
        verdict=final_verdict,
        llm_verdict=llm_verdict,
        confidence=round(float(confidence), 3),
        explanation=final_explanation,
        evidence=primary_evidence,
        evidence_refs=validated_refs,
        numeric_check=numeric_check if numeric_check.performed else None,
        validation_status=validation_status,
        retrieved_table_ids=retrieved_table_ids or [],
    )
