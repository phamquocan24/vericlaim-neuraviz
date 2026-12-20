"""Programmatic evidence validation and deterministic Python numeric verification (Verifier v2.1).

Changelog:
- v2.1:
  - Support leading-dot decimal numbers (e.g. '.98785', '(.98785)', '90.6±.2', '.5e-3') in
    _NUM_RE, _SCI_PARSE_RE, _ACCOUNTING_NEG_RE, and _UNCERTAINTY_RE.
  - Add extract_compound_delta() and _evaluate_compound_delta() for compound table cells with
    inline signed deltas (e.g. '51.8 \\r\\n\\n+1.5', '46.9 \\r\\n\\n-3.4', '51.8 (+1.5)'),
    with start-anchored matching, uncertainty/scientific/range guards, sign/direction preservation,
    bps <-> pct conversion, and 1-cell/2-cell compound fallback while preserving Rule 4's
    2-distinct-cell guard.
"""

from __future__ import annotations

import math
import re
from typing import List, Optional, Tuple

VERIFIER_VERSION = "v2.1"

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
_SCI_PARSE_RE = re.compile(
    r"([-+]?(?:\d+(?:\.\d+)?|\.\d+))\s*(?:[·•×⋅\*xX]\s*10\^?|\s*[eE])\s*([+-]?\d+)"
)
_NUM_RE = re.compile(r"[-+]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)")
_ACCOUNTING_NEG_RE = re.compile(
    r"^\(\s*([$€£¥]?\s*(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+))\s*(?:%|bps|pp)?\s*\)$",
    re.IGNORECASE,
)
_UNCERTAINTY_RE = re.compile(r"(?:±|\+/-)\s*((?:\d+(?:\.\d+)?|\.\d+))")
_NUM_BODY_RE = r"(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)"
_COMPOUND_DELTA_RE = re.compile(
    rf"^"
    rf"(?:"
    rf"\(\s*[$€£¥]?\s*({_NUM_BODY_RE})\s*(?:%|pp|bps)?\s*\)"
    rf"|"
    rf"(?:[$€£¥]\s*)?([-+]?{_NUM_BODY_RE})(?:\s*(?:%|pp|bps))?"
    rf")"
    rf"\s+"
    rf"(?:"
    rf"([+-]{_NUM_BODY_RE})(?:\s*(?:%|pp|bps))?"
    rf"|"
    rf"\(\s*([+-]{_NUM_BODY_RE})(?:\s*(?:%|pp|bps))?\s*\)"
    rf")"
    rf"\s*$",
    re.IGNORECASE,
)
_BPS_UNIT_RE = re.compile(r"\bbps\b|\bbasis\s+points?\b", re.IGNORECASE)
_PCT_UNIT_RE = re.compile(r"(?:%|\bpp\b|\bpercentage\s+points?\b|\bpercent\b)", re.IGNORECASE)
_POS_DIR_RE = re.compile(
    r"\b(?:increas\w*|improv\w*|gain\w*|higher|outperform\w*|ris(?:e|es|ing|en)|rose|grow\w*|grew|expand\w*|boost\w*|exceed\w*)\b",
    re.IGNORECASE,
)
_NEG_DIR_RE = re.compile(
    r"\b(?:decreas\w*|drop\w*|reduc\w*|lower\w*|declin\w*|fall\w*|fell|shrink\w*|shrank|worse\w*|underperform\w*)\b",
    re.IGNORECASE,
)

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


def extract_compound_delta(text: Optional[str]) -> Optional[float]:
    """Extract an inline signed delta from a compound cell (e.g. '51.8 \\r\\n\\n+1.5' -> 1.5)."""
    if text is None or is_missing_token(text):
        return None
    cleaned = re.sub(r"(\*\*|__|`)", "", str(text)).strip()
    cleaned = _FOOTNOTE_RE.sub("", cleaned).strip()
    if not cleaned or "±" in cleaned or "+/-" in cleaned:
        return None
    if _SCI_PARSE_RE.search(cleaned):
        return None
    cleaned = _MD_EMPH_RE.sub("", cleaned).strip()
    m = _COMPOUND_DELTA_RE.match(cleaned)
    if not m:
        return None
    primary_raw = m.group(1) or m.group(2)
    delta_raw = m.group(3) or m.group(4)
    if not primary_raw or not delta_raw:
        return None
    try:
        primary_val = float(primary_raw.replace(",", ""))
        delta_val = float(delta_raw.replace(",", ""))
    except ValueError:
        return None
    if not (math.isfinite(primary_val) and math.isfinite(delta_val)):
        return None
    return 0.0 if delta_val == 0.0 else delta_val


def extract_primary_number(text: Optional[str]) -> Optional[float]:
    """Extract the leading numeric value (including scientific notation and accounting negatives)."""
    if text is None or is_missing_token(text):
        return None
    cleaned = re.sub(r"(\*\*|__|`)", "", str(text)).strip()
    cleaned = _FOOTNOTE_RE.sub("", cleaned).strip()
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
    acct_m = _ACCOUNTING_NEG_RE.match(cleaned)
    if acct_m:
        inner = re.sub(r"[$€£¥,\s]", "", acct_m.group(1))
        try:
            val = abs(float(inner))
            return 0.0 if val == 0.0 else -val
        except ValueError:
            return None
    # Strip currency symbols and trailing unit tokens (% / bps / pp) while keeping inline std-dev like "85.2 (0.4)" -> 85.2
    norm = re.sub(r"[$€£¥]\s*", "", cleaned)
    norm = re.sub(r"\s*(?:%|bps|pp)\b", "", norm, flags=re.IGNORECASE).strip()
    m = _NUM_RE.search(norm)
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


def _normalize_numeric_surface(s: str) -> str:
    """Normalize accounting negatives, thousands commas, currency, and trailing units without blind paren stripping."""
    s = s.strip()
    acct_m = _ACCOUNTING_NEG_RE.match(s)
    if acct_m:
        inner = re.sub(r"[$€£¥,\s]", "", acct_m.group(1))
        return f"-{inner}"
    out = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    out = re.sub(r"[$€£¥]\s*", "", out)
    out = re.sub(r"\s*(?:%|bps|pp)\s*$", "", out, flags=re.IGNORECASE).strip()
    return out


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

    # Normalize accounting negatives, commas, currency, and units WITHOUT blindly stripping parentheses
    nc_bare = _normalize_numeric_surface(nc)
    nv_bare = _normalize_numeric_surface(nv)
    if nc_bare and nc_bare == nv_bare:
        return True, 0.95

    c_num = extract_primary_number(nc)
    v_num = extract_primary_number(nv)

    # Substring match for cells with uncertainty/annotations like '28.4 ± 0.1' vs '28.4' or '85.2 (0.4)' vs '85.2'
    if nv_bare and len(nv_bare) >= 2 and nv_bare in nc_bare:
        if c_num is not None and v_num is not None:
            if math.isclose(c_num, v_num, rel_tol=1e-6, abs_tol=1e-6):
                return True, 0.9
        elif c_num is None and v_num is None:
            return True, 0.8

    # Numeric equality match (e.g. '1,200' vs '1200', '(12.4)' vs '-12.4', '28.40' vs '28.4', '3.3 * 10^18' vs '3.3e18')
    if c_num is not None and v_num is not None and math.isclose(c_num, v_num, rel_tol=1e-6, abs_tol=1e-6):
        return True, 0.85

    # Compound cell inline signed delta match when claimed_cell_value has an explicit leading '+' or '-'
    if nv_bare and nv_bare[0] in ("+", "-") and v_num is not None and math.isfinite(v_num):
        c_delta = extract_compound_delta(nc)
        if c_delta is not None and math.isfinite(c_delta) and math.isclose(c_delta, v_num, rel_tol=1e-6, abs_tol=1e-6):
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

    cap_sim = _token_overlap(table.caption or "", f"{ref.row_label} {ref.col_label}") * 0.25
    candidates: List[Tuple[float, float, float, float, TableCell]] = []

    for cell in table.cells:
        val_ok, val_score = _cell_matches_value(cell.text, ref.cell_value)
        if not val_ok:
            continue

        row_sim = _token_overlap(cell.row_label, ref.row_label)
        col_sim = _token_overlap(cell.col_label, ref.col_label)
        if row_sim == 0.0 and 0 <= cell.row_idx < len(table.rows):
            full_row_str = " ".join(table.rows[cell.row_idx])
            row_sim = _token_overlap(full_row_str, ref.row_label) * 0.8

        label_sim = row_sim + col_sim + cap_sim
        total_score = val_score * 2.0 + label_sim
        candidates.append((total_score, label_sim, row_sim, col_sim, cell))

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

    candidates.sort(key=lambda x: (x[0], x[2] + x[3], x[1]), reverse=True)
    top_score, _, top_row_sim, top_col_sim, best_cell = candidates[0]

    # Multi-cell ambiguity guardrail: if >=2 distinct cells tie closely without clear exact row+col disambiguation
    if len(candidates) >= 2:
        second_entry = None
        for cand in candidates[1:]:
            if (cand[4].row_idx, cand[4].col_idx) != (best_cell.row_idx, best_cell.col_idx):
                second_entry = cand
                break
        if second_entry is not None:
            second_score, _, sec_row_sim, sec_col_sim, second_cell = second_entry
            clear_top_disambig = (
                top_row_sim >= 0.8
                and top_col_sim >= 0.8
                and not (sec_row_sim >= 0.8 and sec_col_sim >= 0.8)
            )
            if (top_score - second_score) <= AMBIGUITY_SCORE_EPS and not clear_top_disambig:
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


def _detect_unit_cue(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    has_bps = bool(_BPS_UNIT_RE.search(text))
    has_pct = bool(_PCT_UNIT_RE.search(text))
    if has_bps and not has_pct:
        return "bps"
    if has_pct and not has_bps:
        return "pct"
    return None


def _detect_claim_unit(claim_text: Optional[str], claimed: float) -> Optional[str]:
    if not claim_text:
        return None
    num_pat = re.escape(f"{claimed:g}")
    adj_m = re.search(
        rf"(?:^|\W){num_pat}\s*(bps|basis\s+points?|%|pp|percentage\s+points?|percent)\b",
        claim_text,
        flags=re.IGNORECASE,
    )
    if adj_m:
        u = adj_m.group(1).lower()
        return "bps" if ("bps" in u or "basis" in u) else "pct"
    adj_pct = re.search(rf"(?:^|\W){num_pat}\s*%", claim_text)
    if adj_pct:
        return "pct"
    return _detect_unit_cue(claim_text)


def _detect_ref_unit(refs: List[EvidencePointer]) -> Optional[str]:
    units = set()
    for r in refs:
        u = _detect_unit_cue(f"{r.cell_value or ''} {r.col_label or ''}")
        if u is None and r.row_label:
            u = _detect_unit_cue(r.row_label)
        if u is not None:
            units.add(u)
    if len(units) == 1:
        return next(iter(units))
    return None


def _detect_claim_direction(claim_text: Optional[str], claimed: float) -> Optional[int]:
    if claimed < 0:
        return -1
    if not claim_text:
        return None
    has_pos = bool(_POS_DIR_RE.search(claim_text))
    has_neg = bool(_NEG_DIR_RE.search(claim_text))
    num_pat = re.escape(f"{abs(claimed):g}")
    if re.search(rf"(?:^|[\s(])\+\s*{num_pat}\b", claim_text):
        has_pos = True
    if re.search(rf"(?:^|[\s(])-\s*{num_pat}\b", claim_text):
        has_neg = True
    if has_pos and not has_neg:
        return 1
    if has_neg and not has_pos:
        return -1
    if has_pos and has_neg:
        if re.search(rf"(?:^|[\s(])\+\s*{num_pat}\b", claim_text):
            return 1
        if re.search(rf"(?:^|[\s(])-\s*{num_pat}\b", claim_text):
            return -1
    return None


def _cell_identity(ref: EvidencePointer, fallback_idx: int) -> Tuple:
    tid = normalize_table_id(ref.table_id)
    if ref.matched_row_idx is not None and ref.matched_col_idx is not None:
        return (tid, ref.matched_row_idx, ref.matched_col_idx)
    return (tid, ref.row_label, ref.col_label, fallback_idx)


def _evaluate_compound_delta(
    delta_val: float,
    claimed: float,
    operator: NumericOperator,
    base_tolerance: float,
    claim_unit: Optional[str],
    cell_unit: Optional[str],
    claim_text: Optional[str],
) -> Tuple[bool, float, float, str, str]:
    """Evaluate a compound-cell signed delta against claimed value with direction, operator, and unit checks."""
    sign_conflict = False
    dir_note = ""
    if claimed < 0:
        actual_for_op = delta_val
        if delta_val > 1e-9:
            sign_conflict = True
            dir_note = f" [Directional sign conflict: negative claim {claimed:g} contradicts positive delta {delta_val:+.4g}]"
    else:
        expected_dir = _detect_claim_direction(claim_text, claimed)
        if expected_dir == 1 and delta_val < -1e-9:
            sign_conflict = True
            actual_for_op = delta_val
            dir_note = f" [Directional sign conflict: claim direction contradicts delta {delta_val:+.4g}]"
        elif expected_dir is None and delta_val < -1e-9:
            sign_conflict = True
            actual_for_op = delta_val
            dir_note = (
                f" [Directional sign conflict: unsigned positive claim {claimed:g} "
                f"cannot match negative delta {delta_val:+.4g}]"
            )
        elif expected_dir == -1 and delta_val > 1e-9:
            sign_conflict = True
            actual_for_op = delta_val
            dir_note = f" [Directional sign conflict: decrease claim contradicts positive delta {delta_val:+.4g}]"
        elif expected_dir == -1 and delta_val < -1e-9:
            actual_for_op = abs(delta_val)
        else:
            actual_for_op = delta_val

    eff_tol = base_tolerance
    unit_note = ""
    if claim_unit and cell_unit and claim_unit != cell_unit:
        if claim_unit == "bps" and cell_unit == "pct":
            converted = claimed / 100.0
            eff_tol = max(base_tolerance / 100.0, 0.01)
            ok, diff = _evaluate_operator(
                actual_for_op,
                converted if claimed >= 0 else -abs(converted),
                operator,
                eff_tol,
            )
            unit_note = (
                f" [Unit conversion: {claimed:g} bps == {converted:g} pp]"
                if ok
                else f" [Unit mismatch: claim uses bps while table uses %/pp ({claimed:g} bps vs {delta_val:+.4g} pp)]"
            )
        elif claim_unit == "pct" and cell_unit == "bps":
            converted = claimed * 100.0
            eff_tol = max(base_tolerance * 100.0, 0.5)
            ok, diff = _evaluate_operator(
                actual_for_op,
                converted if claimed >= 0 else -abs(converted),
                operator,
                eff_tol,
            )
            unit_note = (
                f" [Unit conversion: {claimed:g} pp == {converted:g} bps]"
                if ok
                else f" [Unit mismatch: claim uses %/pp while table uses bps ({claimed:g} pp vs {delta_val:+.4g} bps)]"
            )
        else:
            ok, diff = False, abs(actual_for_op - claimed)
            unit_note = f" [Unit mismatch: {claim_unit} vs {cell_unit}]"
    else:
        ok, diff = _evaluate_operator(actual_for_op, claimed, operator, eff_tol)

    if sign_conflict:
        ok = False

    return ok, diff, eff_tol, unit_note, dir_note


def verify_numeric_claim(
    numeric_spec: Optional[LLMNumericSpec],
    verified_refs: List[EvidencePointer],
    claim_text: Optional[str] = None,
) -> NumericCheckResult:
    """Deterministically verify absolute values, pp deltas, relative %, inequalities, ±, units, and direction."""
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

    claim_unit = _detect_claim_unit(claim_text, claimed)

    # Case A: Absolute value match (or inequality / approx)
    if numeric_spec.comparison_type == "absolute":
        target_num = extract_primary_number(numeric_spec.target_cell_value)
        matched_ref, matched_val, matched_unc = verified_values[0]
        if target_num is not None:
            found_primary = False
            for r, v, u in verified_values:
                if math.isclose(v, target_num, rel_tol=1e-6, abs_tol=1e-6):
                    matched_ref, matched_val, matched_unc = r, v, u
                    found_primary = True
                    break
            if not found_primary:
                for r, v, u in verified_values:
                    c_delta = extract_compound_delta(r.cell_value)
                    if c_delta is not None and math.isclose(c_delta, target_num, rel_tol=1e-6, abs_tol=1e-6):
                        matched_ref, matched_val, matched_unc = r, v, u
                        break

        tolerance = max(base_tolerance, matched_unc or 0.0)
        cell_unit = _detect_ref_unit([matched_ref])
        unit_note = ""
        if claim_unit and cell_unit and claim_unit != cell_unit:
            if claim_unit == "bps" and cell_unit == "pct":
                converted = claimed / 100.0
                conv_tol = max(base_tolerance / 100.0, matched_unc or 0.0, 0.01)
                ok, diff = _evaluate_operator(matched_val, converted, operator, conv_tol)
                tolerance = conv_tol
                unit_note = (
                    f" [Unit conversion: {claimed:g} bps == {converted:g}%]"
                    if ok
                    else f" [Unit mismatch: claim uses bps while table uses %/pp ({claimed:g} bps != {matched_val:g}%)]"
                )
            elif claim_unit == "pct" and cell_unit == "bps":
                converted = claimed * 100.0
                conv_tol = max(base_tolerance * 100.0, matched_unc or 0.0)
                ok, diff = _evaluate_operator(matched_val, converted, operator, conv_tol)
                tolerance = conv_tol
                unit_note = (
                    f" [Unit conversion: {claimed:g}% == {converted:g} bps]"
                    if ok
                    else f" [Unit mismatch: claim uses %/pp while table uses bps ({claimed:g}% != {matched_val:g} bps)]"
                )
            else:
                ok, diff = False, abs(matched_val - claimed)
                unit_note = f" [Unit mismatch: {claim_unit} vs {cell_unit}]"
        else:
            ok, diff = _evaluate_operator(matched_val, claimed, operator, tolerance)

        if not ok:
            delta_val = extract_compound_delta(matched_ref.cell_value)
            if delta_val is not None:
                comp_ok, comp_diff, comp_tol, comp_unit_note, comp_dir_note = _evaluate_compound_delta(
                    delta_val=delta_val,
                    claimed=claimed,
                    operator=operator,
                    base_tolerance=base_tolerance,
                    claim_unit=claim_unit,
                    cell_unit=cell_unit,
                    claim_text=claim_text,
                )
                if comp_ok:
                    return NumericCheckResult(
                        performed=True,
                        comparison_type="absolute",
                        comparison_operator=operator,
                        claimed_value=claimed,
                        evidence_value=delta_val,
                        difference=round(comp_diff, 4),
                        tolerance=round(comp_tol, 4),
                        within_tolerance=True,
                        note=(
                            f"Absolute check ({operator}) via compound inline delta: verified cell delta "
                            f"{delta_val:+.4g} (from '{matched_ref.cell_value}') vs claimed {claimed:g} "
                            f"(|diff|={comp_diff:.4g}, tol={comp_tol:.4g}) -> MATCH."
                            f"{comp_unit_note}{comp_dir_note}"
                        ),
                    )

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
                f"(|diff|={diff:.4g}, tol={tolerance:.4g}) -> {'MATCH' if ok else 'MISMATCH'}.{unit_note}"
            ),
        )

    # Case B: Percentage points or relative percent change (requires 2 distinct verified cells)
    target_num_spec = extract_primary_number(numeric_spec.target_cell_value)
    base_num_spec = extract_primary_number(numeric_spec.baseline_cell_value)

    target_idx = 0
    if target_num_spec is not None:
        found_primary = False
        for i, (_, v, _) in enumerate(verified_values):
            if math.isclose(v, target_num_spec, rel_tol=1e-6, abs_tol=1e-6):
                target_idx = i
                found_primary = True
                break
        if not found_primary:
            for i, (r, _, _) in enumerate(verified_values):
                c_delta = extract_compound_delta(r.cell_value)
                if c_delta is not None and math.isclose(c_delta, target_num_spec, rel_tol=1e-6, abs_tol=1e-6):
                    target_idx = i
                    break

    target_ref, target_num, _ = verified_values[target_idx]
    target_key = _cell_identity(target_ref, target_idx)

    distinct_remaining = [
        (i, entry)
        for i, entry in enumerate(verified_values)
        if _cell_identity(entry[0], i) != target_key
    ]

    base_entry = None
    base_matched_explicitly = False
    if distinct_remaining:
        if base_num_spec is not None:
            for _, entry in distinct_remaining:
                if math.isclose(entry[1], base_num_spec, rel_tol=1e-6, abs_tol=1e-6):
                    base_entry = entry
                    base_matched_explicitly = True
                    break
        if base_entry is None:
            base_entry = distinct_remaining[0][1]

    if base_entry is None:
        if base_num_spec is None and numeric_spec.comparison_type == "percentage_points":
            target_delta = extract_compound_delta(target_ref.cell_value)
            if target_delta is not None:
                cell_unit_single = _detect_ref_unit([target_ref])
                comp_ok, comp_diff, comp_tol, comp_unit_note, comp_dir_note = _evaluate_compound_delta(
                    delta_val=target_delta,
                    claimed=claimed,
                    operator=operator,
                    base_tolerance=base_tolerance,
                    claim_unit=claim_unit,
                    cell_unit=cell_unit_single,
                    claim_text=claim_text,
                )
                return NumericCheckResult(
                    performed=True,
                    comparison_type="percentage_points",
                    comparison_operator=operator,
                    claimed_value=claimed,
                    evidence_value=target_num,
                    baseline_value=None,
                    computed_delta_pp=round(target_delta, 4),
                    difference=round(comp_diff, 4),
                    tolerance=round(comp_tol, 4),
                    within_tolerance=comp_ok,
                    note=(
                        f"Delta (pp, {operator}) check via 1-cell compound inline delta: verified cell delta "
                        f"{target_delta:+.4g} pp (from '{target_ref.cell_value}'); claimed {claimed:g} "
                        f"(|diff|={comp_diff:.4g}, tol={comp_tol:.4g}) -> "
                        f"{'MATCH' if comp_ok else 'MISMATCH'}.{comp_unit_note}{comp_dir_note}"
                    ),
                )
        msg = (
            "Comparative numeric check requires distinct verified cells for target and baseline."
            if len(verified_values) >= 2
            else "Comparative numeric check requires both target and baseline verified cells."
        )
        return NumericCheckResult(
            performed=False,
            comparison_type=numeric_spec.comparison_type,
            comparison_operator=operator,
            claimed_value=claimed,
            evidence_value=target_num,
            note=msg,
        )

    base_ref, base_num, _ = base_entry
    delta_pp = target_num - base_num
    rel_pct = ((target_num - base_num) / abs(base_num) * 100.0) if base_num != 0 else None

    expected_dir = _detect_claim_direction(claim_text, claimed)
    sign_conflict = False
    if expected_dir == 1 and delta_pp < -1e-9:
        sign_conflict = True
    elif expected_dir == -1 and delta_pp > 1e-9:
        sign_conflict = True
    elif claimed < 0 and delta_pp > 1e-9:
        sign_conflict = True

    cell_unit = _detect_ref_unit([target_ref, base_ref])

    if numeric_spec.comparison_type == "percentage_points":
        actual_for_op = delta_pp if claimed < 0 else abs(delta_pp)
        eff_tol = base_tolerance
        unit_note = ""
        if claim_unit and cell_unit and claim_unit != cell_unit:
            if claim_unit == "bps" and cell_unit == "pct":
                converted = claimed / 100.0
                eff_tol = max(base_tolerance / 100.0, 0.01)
                ok, diff = _evaluate_operator(actual_for_op, converted if claimed >= 0 else -abs(converted), operator, eff_tol)
                unit_note = (
                    f" [Unit conversion: {claimed:g} bps == {converted:g} pp]"
                    if ok
                    else f" [Unit mismatch: claim uses bps while table uses %/pp ({claimed:g} bps vs {delta_pp:+.4g} pp)]"
                )
            elif claim_unit == "pct" and cell_unit == "bps":
                converted = claimed * 100.0
                eff_tol = max(base_tolerance * 100.0, 0.5)
                ok, diff = _evaluate_operator(actual_for_op, converted if claimed >= 0 else -abs(converted), operator, eff_tol)
                unit_note = (
                    f" [Unit conversion: {claimed:g} pp == {converted:g} bps]"
                    if ok
                    else f" [Unit mismatch: claim uses %/pp while table uses bps ({claimed:g} pp vs {delta_pp:+.4g} bps)]"
                )
            else:
                ok, diff = False, abs(actual_for_op - claimed)
                unit_note = f" [Unit mismatch: {claim_unit} vs {cell_unit}]"
        else:
            ok, diff = _evaluate_operator(actual_for_op, claimed, operator, eff_tol)

        dir_note = ""
        if sign_conflict:
            ok = False
            dir_note = f" [Directional sign conflict: claim direction contradicts delta {delta_pp:+.4g}]"

        if not ok and not base_matched_explicitly:
            target_delta = extract_compound_delta(target_ref.cell_value)
            if target_delta is not None:
                comp_ok, comp_diff, comp_tol, comp_unit_note, comp_dir_note = _evaluate_compound_delta(
                    delta_val=target_delta,
                    claimed=claimed,
                    operator=operator,
                    base_tolerance=base_tolerance,
                    claim_unit=claim_unit,
                    cell_unit=cell_unit,
                    claim_text=claim_text,
                )
                if comp_ok:
                    return NumericCheckResult(
                        performed=True,
                        comparison_type="percentage_points",
                        comparison_operator=operator,
                        claimed_value=claimed,
                        evidence_value=target_num,
                        baseline_value=base_num,
                        computed_delta_pp=round(target_delta, 4),
                        computed_relative_pct=round(rel_pct, 4) if rel_pct is not None else None,
                        difference=round(comp_diff, 4),
                        tolerance=round(comp_tol, 4),
                        within_tolerance=True,
                        note=(
                            f"Delta (pp, {operator}) check via compound inline delta: verified cell delta "
                            f"{target_delta:+.4g} pp (from '{target_ref.cell_value}'); claimed {claimed:g} "
                            f"(|diff|={comp_diff:.4g}, tol={comp_tol:.4g}) -> MATCH."
                            f"{comp_unit_note}{comp_dir_note}"
                        ),
                    )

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
            tolerance=round(eff_tol, 4),
            within_tolerance=ok,
            note=(
                f"Delta (pp, {operator}) check: {target_num:g} - {base_num:g} = {delta_pp:+.4g} pp "
                f"(relative change: {rel_str}); claimed {claimed:g} "
                f"(|diff|={diff:.4g}, tol={eff_tol:.4g}) -> {'MATCH' if ok else 'MISMATCH'}.{unit_note}{dir_note}"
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
        unit_note = ""
        if claim_unit == "bps":
            ok = False
            unit_note = " [Unit mismatch: claim specifies bps rather than relative %]"
        dir_note = ""
        if sign_conflict:
            ok = False
            dir_note = f" [Directional sign conflict: claim direction contradicts relative change {rel_pct:+.2f}%]"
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
                f"(|diff|={diff:.4g}, tol={rel_tol:.4g}) -> {'MATCH' if ok else 'MISMATCH'}.{unit_note}{dir_note}"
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
    numeric_check = verify_numeric_claim(numeric_spec, verified_refs, claim_text=claim_text)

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
    # Rule 4 (Author Protection): Strict guards before overriding CONTRADICTED -> INSUFFICIENT_EVIDENCE
    else:
        can_override_false_contradiction = (
            numeric_check.performed is True
            and numeric_check.within_tolerance is True
            and final_verdict == "CONTRADICTED"
            and len(verified_refs) >= 1
        )
        if can_override_false_contradiction and numeric_check.comparison_type in ("percentage_points", "relative_percent"):
            distinct_cells = {_cell_identity(r, idx) for idx, r in enumerate(verified_refs)}
            expected_dir = (
                _detect_claim_direction(claim_text, numeric_check.claimed_value)
                if numeric_check.claimed_value is not None
                else None
            )
            delta_val = numeric_check.computed_delta_pp
            dir_consistent = True
            if delta_val is not None:
                if expected_dir == 1 and delta_val < -1e-9:
                    dir_consistent = False
                elif expected_dir == -1 and delta_val > 1e-9:
                    dir_consistent = False
            can_override_false_contradiction = (
                numeric_check.baseline_value is not None
                and len(distinct_cells) >= 2
                and dir_consistent
            )

        if can_override_false_contradiction:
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
