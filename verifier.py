"""Programmatic evidence validation and deterministic Python numeric verification."""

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
    TableCell,
    Verdict,
)

# --- Normalization Helpers ---

_FOOTNOTE_RE = re.compile(r"[*†‡§¶]+$")
_MD_EMPH_RE = re.compile(r"(\*\*|__|\*|_|`)")
_WS_RE = re.compile(r"\s+")
_SCI_PARSE_RE = re.compile(r"([-+]?\d+(?:\.\d+)?)\s*(?:[·•×⋅\*xX]\s*10\^?|\s*[eE])\s*([+-]?\d+)")
_NUM_RE = re.compile(r"[-+]?\d{1,3}(?:,\d{3})*(?:\.\d+)?|[-+]?\d+(?:\.\d+)?")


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


def extract_primary_number(text: Optional[str]) -> Optional[float]:
    """Extract the leading numeric value (including scientific notation like '3.3 · 10^18' -> 3.3e18)."""
    if text is None:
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


# --- 1. Programmatic Evidence Validation ---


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

    # Numeric equality match (e.g. '1,200' vs '1200' or '28.40' vs '28.4')
    c_num = extract_primary_number(nc)
    v_num = extract_primary_number(nv)
    if c_num is not None and v_num is not None and math.isclose(c_num, v_num, rel_tol=1e-6, abs_tol=1e-6):
        return True, 0.85

    return False, 0.0


def validate_evidence_pointer(
    doc: CanonicalDocument,
    ref: LLMEvidenceRef,
) -> EvidencePointer:
    """Verify that an LLM-cited table, page, row/col, and cell value actually exist in the parsed document."""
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

    best_cell: Optional[TableCell] = None
    best_score: float = -1.0

    for cell in table.cells:
        val_ok, val_score = _cell_matches_value(cell.text, ref.cell_value)
        if not val_ok:
            continue

        row_sim = _token_overlap(cell.row_label, ref.row_label)
        col_sim = _token_overlap(cell.col_label, ref.col_label)
        # Also check full row text in case row_label was in a different column
        if row_sim == 0.0 and 0 <= cell.row_idx < len(table.rows):
            full_row_str = " ".join(table.rows[cell.row_idx])
            row_sim = _token_overlap(full_row_str, ref.row_label) * 0.8

        total_score = val_score * 2.0 + row_sim + col_sim
        if total_score > best_score:
            best_score = total_score
            best_cell = cell

    if best_cell is None:
        return EvidencePointer(
            table_id=table.table_id,
            page_no=table.page_no,
            row_label=ref.row_label,
            col_label=ref.col_label,
            cell_value=ref.cell_value,
            verified_in_document=False,
            validation_note=(
                f"Cell value '{ref.cell_value}' was not found in {table.table_id} "
                f"(Page {table.page_no})."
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
        validation_note=" ".join(notes),
    )


# --- 2. Deterministic Python Numeric Verification ---


def verify_numeric_claim(
    numeric_spec: Optional[LLMNumericSpec],
    verified_refs: List[EvidencePointer],
) -> NumericCheckResult:
    """Deterministically verify absolute values, percentage points, relative % change, and rounding."""
    if numeric_spec is None or numeric_spec.comparison_type == "none":
        return NumericCheckResult(performed=False, comparison_type="none")

    if numeric_spec.claimed_value is None:
        return NumericCheckResult(
            performed=False,
            comparison_type=numeric_spec.comparison_type,
            note="No numeric claimed_value provided for deterministic check.",
        )

    claimed = float(numeric_spec.claimed_value)
    # Determine rounding tolerance from precision of claimed value
    claimed_str = f"{claimed:g}"
    dec = _decimal_places(claimed_str)
    # Standard half-ULP rounding tolerance plus small epsilon
    tolerance = (0.5 * (10 ** (-dec))) + 1e-6
    # For integer claims like "28", allow 0.5 rounding; for "28.4", allow 0.05
    tolerance = max(tolerance, 0.05 if dec >= 1 else 0.5)

    verified_values = [
        (ref, extract_primary_number(ref.cell_value))
        for ref in verified_refs
        if ref.verified_in_document
    ]
    verified_values = [(r, v) for r, v in verified_values if v is not None]

    if not verified_values:
        return NumericCheckResult(
            performed=False,
            comparison_type=numeric_spec.comparison_type,
            claimed_value=claimed,
            note="No verified numeric table cells available for arithmetic check.",
        )

    # Case A: Absolute value match
    if numeric_spec.comparison_type == "absolute":
        target_num = extract_primary_number(numeric_spec.target_cell_value)
        # Ensure target_num actually comes from one of the verified cells
        matched_val = None
        if target_num is not None:
            for _, v in verified_values:
                if math.isclose(v, target_num, rel_tol=1e-6, abs_tol=1e-6):
                    matched_val = v
                    break
        if matched_val is None:
            matched_val = verified_values[0][1]

        diff = abs(claimed - matched_val)
        if diff < 1e-9:
            diff = 0.0
        ok = diff <= tolerance
        return NumericCheckResult(
            performed=True,
            comparison_type="absolute",
            claimed_value=claimed,
            evidence_value=matched_val,
            difference=round(diff, 4),
            tolerance=round(tolerance, 4),
            within_tolerance=ok,
            note=(
                f"Absolute check: claimed {claimed:g} vs verified cell {matched_val:g} "
                f"(|diff|={diff:.4g}, tol={tolerance:.4g}) -> {'MATCH' if ok else 'MISMATCH'}."
            ),
        )

    # Case B: Percentage points or relative percent change (requires 2 verified cells)
    target_num = extract_primary_number(numeric_spec.target_cell_value)
    base_num = extract_primary_number(numeric_spec.baseline_cell_value)

    verified_nums = [v for _, v in verified_values]
    if target_num is None or not any(math.isclose(v, target_num, rel_tol=1e-6, abs_tol=1e-6) for v in verified_nums):
        target_num = verified_nums[0]
    if base_num is None or not any(math.isclose(v, base_num, rel_tol=1e-6, abs_tol=1e-6) for v in verified_nums):
        base_num = verified_nums[1] if len(verified_nums) >= 2 else None

    if base_num is None:
        return NumericCheckResult(
            performed=False,
            comparison_type=numeric_spec.comparison_type,
            claimed_value=claimed,
            evidence_value=target_num,
            note="Comparative numeric check requires both target and baseline verified cells.",
        )

    delta_pp = target_num - base_num
    rel_pct = ((target_num - base_num) / abs(base_num) * 100.0) if base_num != 0 else None

    if numeric_spec.comparison_type == "percentage_points":
        diff = min(abs(claimed - delta_pp), abs(claimed - abs(delta_pp)))
        if diff < 1e-9:
            diff = 0.0
        ok = diff <= tolerance
        rel_str = f"{rel_pct:+.2f}%" if rel_pct is not None else "N/A"
        return NumericCheckResult(
            performed=True,
            comparison_type="percentage_points",
            claimed_value=claimed,
            evidence_value=target_num,
            baseline_value=base_num,
            computed_delta_pp=round(delta_pp, 4),
            computed_relative_pct=round(rel_pct, 4) if rel_pct is not None else None,
            difference=round(diff, 4),
            tolerance=round(tolerance, 4),
            within_tolerance=ok,
            note=(
                f"Delta (pp) check: {target_num:g} - {base_num:g} = {delta_pp:+.4g} pp "
                f"(relative change: {rel_str}); claimed {claimed:g} "
                f"(|diff|={diff:.4g}, tol={tolerance:.4g}) -> {'MATCH' if ok else 'MISMATCH'}."
            ),
        )

    if numeric_spec.comparison_type == "relative_percent":
        if rel_pct is None:
            return NumericCheckResult(
                performed=False,
                comparison_type="relative_percent",
                claimed_value=claimed,
                evidence_value=target_num,
                baseline_value=base_num,
                note="Cannot compute relative percentage change with baseline = 0.",
            )
        diff = min(abs(claimed - rel_pct), abs(claimed - abs(rel_pct)))
        if diff < 1e-9:
            diff = 0.0
        ok = diff <= max(tolerance, 0.15)
        return NumericCheckResult(
            performed=True,
            comparison_type="relative_percent",
            claimed_value=claimed,
            evidence_value=target_num,
            baseline_value=base_num,
            computed_delta_pp=round(delta_pp, 4),
            computed_relative_pct=round(rel_pct, 4),
            difference=round(diff, 4),
            tolerance=round(max(tolerance, 0.15), 4),
            within_tolerance=ok,
            note=(
                f"Relative % check: ({target_num:g} - {base_num:g}) / |{base_num:g}| = {rel_pct:+.2f}% "
                f"(additive delta: {delta_pp:+.4g} pp); claimed {claimed:g}% "
                f"(|diff|={diff:.4g}, tol={max(tolerance, 0.15):.4g}) -> {'MATCH' if ok else 'MISMATCH'}."
            ),
        )

    return NumericCheckResult(performed=False, comparison_type="none")


# --- 3. Combine LLM Output + Programmatic Grounding ---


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
) -> ClaimAudit:
    """Validate LLM evidence pointers and numeric reasoning against parsed document ground truth."""
    validated_refs = [validate_evidence_pointer(doc, ref) for ref in llm_evidence_refs]
    verified_refs = [r for r in validated_refs if r.verified_in_document]

    final_verdict: Verdict = llm_verdict
    final_explanation = explanation.strip()
    validation_status = "NO_EVIDENCE_CLAIMED"

    # Rule 1: Never allow SUPPORTED / CONTRADICTED / WEAKLY_SUPPORTED without verified document evidence
    if llm_verdict != "INSUFFICIENT_EVIDENCE":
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

    # Rule 2: Deterministic Python numeric verification on verified cells
    numeric_check = verify_numeric_claim(numeric_spec, verified_refs)

    if (
        numeric_check.performed
        and numeric_check.within_tolerance is False
        and final_verdict == "SUPPORTED"
    ):
        # Programmatically catch LLM arithmetic/hallucinated-match errors
        final_verdict = "CONTRADICTED"
        validation_status = "OVERRIDDEN_NUMERIC_MISMATCH"
        final_explanation = (
            f"[Overridden from SUPPORTED -> CONTRADICTED by deterministic numeric check] "
            f"{numeric_check.note} Original reasoning: {final_explanation}"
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
    )
