"""VeriClaim Stage 4 — Ground Truth Cross-Check & Quality Gate Script.

Automatically audits a benchmark ground_truth JSON file against the actual parsed
documents in `benchmark/papers/` BEFORE running the 3-Way Ablation benchmark.

Catches all major annotation & perturbation bugs discovered in Stage 4 dry runs:
  1. SUPPORTED / CONTRADICTED / WEAKLY_SUPPORTED claims whose `expected_cells`
     do NOT exist in the real parsed tables (or mismatch row/col labels).
  2. S2A / contradiction-trap claims that accidentally mutated a YEAR (e.g.
     WMT 2014 -> WMT 2021) instead of mutating a metric/table value, or were
     mislabeled as INSUFFICIENT_EVIDENCE instead of CONTRADICTED.
  3. Non-tabular prose/equation claims (e.g., LaTeXML equation tables in HTML5,
     "Following Eq. 5...", qualitative methodology sentences) accidentally added
     as tabular claims.
  4. Mislabeled INSUFFICIENT_EVIDENCE claims that actually match real table
     values (reverse check to catch cases like arXiv:1706.03762 41.0 vs 41.8).
  5. Document/filename ID mismatches (e.g., arxiv_2003_08271 vs pubmedbert_2007_15779.pdf).
  6. Skewed class distributions, tiny format/domain slices (e.g., HTML n=3),
     and unrealistic `human_audit_time_sec` timings (e.g., median 3.58s).

Usage:
  python -m benchmark.audit_ground_truth \
      --ground-truth benchmark/data/ground_truth_holdout_locked.json \
      --fixtures-dir benchmark/papers \
      --output-dir artifacts/gt_audit \
      --split-mode holdout
"""

from __future__ import annotations

import argparse
import csv
import difflib
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmark.schema import BenchmarkDataset, BenchmarkDocument  # noqa: E402
from parser import parse_document_canonical  # noqa: E402
from schemas import CanonicalDocument, CanonicalTable  # noqa: E402
from verifier import normalize_table_id, normalize_text  # noqa: E402

# Regex helpers
_YEAR_RE = re.compile(r"\b(19\d{2}|20[0-3]\d)\b")
_NUM_RE = re.compile(r"(?<![A-Za-z0-9_])-?\d+(?:,\d{3})*(?:\.\d+)?")
_ARXIV_ID_RE = re.compile(r"(\d{4})[._](\d{4,5})")
_EQUATION_PROSE_RE = re.compile(
    r"\b(following eq\.?|equation\s+\d+|log-linearize|summing over|theorem\s+\d+|lemma\s+\d+|proof\s+of)\b",
    re.IGNORECASE,
)
_QUALITATIVE_ONLY_RE = re.compile(
    r"\b(must be effectively|we evaluate downstream performance on \d+|in this section we|as shown in figure)\b",
    re.IGNORECASE,
)
_TABLE_OR_REF_NUM_RE = re.compile(
    r"\b(?:table|fig\.?|figure|eq\.?|equation|section|sec\.?|appendix|step|layer)\s+(\d+(?:\.\d+)?)\b",
    re.IGNORECASE,
)
_ACCOUNTING_NEG_RE = re.compile(
    r"^\(\s*[$€£¥]?\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?:%|bps|pp)?\s*\)$",
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(r"[$€£¥]")
_UNIT_SUFFIX_RE = re.compile(r"(?:%|\bbps\b|\bpp\b)\s*$", re.IGNORECASE)
_SCI_PARSE_RE = re.compile(r"([-+]?\d+(?:\.\d+)?)\s*(?:[·•×⋅\*xX]\s*10\^?|\s*[eE])\s*([+-]?\d+)")
_INEQ_PAT = re.compile(
    r"(>=|<=|≥|≤|>|<|\b(?:over|under|at\s+least|at\s+most|more\s+than|less\s+than|greater\s+than|fewer\s+than|exceeds?|below|above)\b)",
    re.IGNORECASE,
)
_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "our", "are", "was",
    "were", "has", "have", "had", "not", "but", "all", "can", "also", "than",
    "into", "over", "under", "more", "less", "most", "using", "used", "based",
    "model", "models", "method", "results", "result", "table", "paper", "task",
}


@dataclass
class AuditIssue:
    severity: str          # "ERROR" | "WARN"
    code: str              # Machine-readable check code
    document_id: str
    claim_id: str
    message: str
    suggestion: str = ""


def _norm_val(val: str) -> str:
    s = normalize_text(val or "")
    s = re.sub(r"[*†‡]+$", "", s).replace(",", "").strip()
    m_neg = _ACCOUNTING_NEG_RE.match(s)
    if m_neg:
        inner = _CURRENCY_RE.sub("", m_neg.group(1)).replace(" ", "").strip()
        return f"-{inner}" if inner else s
    s = _CURRENCY_RE.sub("", s).strip()
    s = _UNIT_SUFFIX_RE.sub("", s).strip()
    return s


def _try_float(val: str) -> Optional[float]:
    raw_norm = normalize_text(val or "").replace(",", "").strip()
    raw_norm = re.sub(r"[*†‡]+$", "", raw_norm).strip()
    # Strip trailing ± or +/- uncertainty first so "(12.4) ± 0.2" parses cleanly
    primary = re.split(r"\s*(?:±|\+/-)\s*", raw_norm, maxsplit=1)[0].strip()

    m_neg = _ACCOUNTING_NEG_RE.match(primary)
    if m_neg:
        s = "-" + _CURRENCY_RE.sub("", m_neg.group(1)).replace(" ", "").strip()
    else:
        # Preserve primary value before inline std-dev/uncertainty parentheses like "85.2 (0.4)"
        if "(" in primary and not primary.startswith("("):
            primary = primary.split("(", 1)[0].strip()
        s = _CURRENCY_RE.sub("", primary).strip()
        s = _UNIT_SUFFIX_RE.sub("", s).strip()

    sci_m = _SCI_PARSE_RE.search(s)
    if sci_m:
        try:
            return float(sci_m.group(1)) * (10.0 ** int(sci_m.group(2)))
        except (ValueError, OverflowError):
            pass

    try:
        return float(s)
    except ValueError:
        return None


def _extract_metric_numbers(claim_text: str) -> List[float]:
    """Extract numeric values from claim text while excluding years (1990-2039) and Table/Eq/Section indices."""
    excluded_spans: Set[str] = set()
    for m in _TABLE_OR_REF_NUM_RE.finditer(claim_text):
        excluded_spans.add(m.group(1))
    years = set(_YEAR_RE.findall(claim_text))

    nums: List[float] = []
    for m in _NUM_RE.finditer(claim_text):
        raw = m.group(0).replace(",", "")
        if raw in years or raw in excluded_spans:
            continue
        try:
            val = float(raw)
        except ValueError:
            continue
        # Detect standalone accounting negative parentheses e.g. "($12.4)" or "(12.4)" not preceded by a digit
        prefix = claim_text[: m.start()].rstrip()
        suffix = claim_text[m.end() :].lstrip()
        if prefix.endswith("(") or re.search(r"\([$€£¥]\s*$", prefix):
            before_paren = re.sub(r"\([$€£¥]?\s*$", "", prefix).rstrip()
            if (not before_paren or not before_paren[-1].isdigit()) and (
                suffix.startswith(")") or re.match(r"^(?:%|bps|pp)\s*\)", suffix, re.IGNORECASE)
            ):
                val = -abs(val)
        nums.append(val)
    return nums


def _extract_tokens(text: str) -> Set[str]:
    toks = set(re.findall(r"[a-z0-9][a-z0-9._+-]{2,}", (text or "").lower()))
    return {t for t in toks if t not in _STOPWORDS}


def _find_matching_cells(
    table: CanonicalTable,
    cell_value: str,
    row_label: Optional[str] = None,
    col_label: Optional[str] = None,
) -> Tuple[List[Any], List[Any]]:
    """Return (value_matches, label_aligned_matches) inside a CanonicalTable."""
    target_norm = _norm_val(cell_value)
    target_num = _try_float(cell_value)

    val_matches = []
    for cell in table.cells:
        if getattr(cell, "is_column_header", False):
            continue
        c_norm = _norm_val(cell.text)
        matched = False
        if c_norm == target_norm and target_norm != "":
            matched = True
        elif target_num is not None:
            c_num = _try_float(cell.text)
            if c_num is not None and abs(c_num - target_num) <= 1e-6:
                matched = True
        if matched:
            val_matches.append(cell)

    if not val_matches or (not row_label and not col_label):
        return val_matches, val_matches

    req_row_toks = _extract_tokens(row_label or "")
    req_col_toks = _extract_tokens(col_label or "")
    aligned = []
    for cell in val_matches:
        r_ok = True
        c_ok = True
        if req_row_toks:
            cell_r_toks = _extract_tokens(getattr(cell, "row_label", ""))
            r_ok = len(req_row_toks & cell_r_toks) > 0 or (
                normalize_text(row_label or "") in normalize_text(getattr(cell, "row_label", ""))
            )
        if req_col_toks:
            cell_c_toks = _extract_tokens(getattr(cell, "col_label", ""))
            c_ok = len(req_col_toks & cell_c_toks) > 0 or (
                normalize_text(col_label or "") in normalize_text(getattr(cell, "col_label", ""))
            )
        if r_ok and c_ok:
            aligned.append(cell)

    return val_matches, aligned


def _is_equation_like_table(table: CanonicalTable) -> bool:
    """Detect LaTeXML / HTML5 equation wrapper tables that are NOT quantitative data tables."""
    if len(table.rows) <= 1:
        return True
    non_header_cells = [c for c in table.cells if not getattr(c, "is_column_header", False)]
    numeric_cells = [c for c in non_header_cells if _try_float(c.text) is not None]
    if len(numeric_cells) < 2:
        return True
    return False


def _is_contradiction_trap(claim: Any) -> bool:
    cid = (claim.claim_id or "").upper()
    sub = (getattr(claim, "sub_slice", "") or "").upper()
    trap = (getattr(claim, "error_trap_type", "") or "").upper()
    if "FALSE_CONTRADICTION" in trap or "FALSE_CONTRADICTION" in sub:
        return False
    return (
        "S2A" in cid
        or "S2B" in cid
        or sub.startswith("2A")
        or sub.startswith("2B")
        or "CONTRADICT" in trap
        or "SUBTLE" in trap
        or "SWAP" in trap
        or "PP_VS_PCT" in trap
    )


def _normalize_ineq_cue(raw: str) -> str:
    s = re.sub(r"\s+", " ", raw.strip().lower())
    mapping = {
        ">": ">",
        "over": ">",
        "more than": ">",
        "greater than": ">",
        "above": ">",
        "exceed": ">",
        "exceeds": ">",
        "<": "<",
        "under": "<",
        "less than": "<",
        "fewer than": "<",
        "below": "<",
        ">=": ">=",
        "≥": ">=",
        "at least": ">=",
        "<=": "<=",
        "≤": "<=",
        "at most": "<=",
    }
    return mapping.get(s, s)


def _has_unit_or_inequality_conflict(claim_text: str, exp_cells: List[Any]) -> bool:
    """Return True if unit cues (bps vs %/pp) or inequality operator cues differ between claim and cell/header."""
    cell_ctx = " ".join(
        f"{getattr(ec, 'cell_value', '')} {getattr(ec, 'col_label', '')}"
        for ec in exp_cells
    )

    c_has_bps = bool(re.search(r"\b(?:bps|basis\s+points?)\b", claim_text, re.IGNORECASE))
    t_has_bps = bool(re.search(r"\b(?:bps|basis\s+points?)\b", cell_ctx, re.IGNORECASE))
    c_has_pp = bool(re.search(r"\b(?:pp|percentage\s+points?)\b", claim_text, re.IGNORECASE))
    t_has_pp = bool(re.search(r"\b(?:pp|percentage\s+points?)\b", cell_ctx, re.IGNORECASE))
    c_has_pct = ("%" in claim_text or bool(re.search(r"\bpercent(?:age)?\b", claim_text, re.IGNORECASE))) and not c_has_pp
    t_has_pct = ("%" in cell_ctx or bool(re.search(r"\bpercent(?:age)?\b", cell_ctx, re.IGNORECASE))) and not t_has_pp

    if c_has_bps != t_has_bps and (c_has_bps or t_has_bps):
        return True
    if (c_has_pp and t_has_pct) or (t_has_pp and c_has_pct):
        return True

    claim_ineqs = {_normalize_ineq_cue(m.group(1)) for m in _INEQ_PAT.finditer(claim_text)}
    cell_ineqs = {_normalize_ineq_cue(m.group(1)) for m in _INEQ_PAT.finditer(cell_ctx)}
    if claim_ineqs != cell_ineqs:
        return True

    return False


def _check_s2a_year_mutation(
    doc: BenchmarkDocument,
    claim: Any,
    canonical: Optional[CanonicalDocument],
) -> List[AuditIssue]:
    """Detect if an S2A/S2B claim accidentally mutated a YEAR (e.g., 2014 -> 2021) instead of a metric."""
    issues: List[AuditIssue] = []
    claim_years = set(_YEAR_RE.findall(claim.claim_text))
    claim_nums = _extract_metric_numbers(claim.claim_text)

    # Check 1: Compare against sibling natural (S1) claims in the same document
    s1_siblings = [
        other for other in doc.claims
        if other.claim_id != claim.claim_id and not _is_contradiction_trap(other)
    ]
    best_sib = None
    best_ratio = 0.0
    for sib in s1_siblings:
        ratio = difflib.SequenceMatcher(None, claim.claim_text, sib.claim_text).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_sib = sib

    if best_sib is not None and best_ratio >= 0.72:
        sib_years = set(_YEAR_RE.findall(best_sib.claim_text))
        sib_nums = _extract_metric_numbers(best_sib.claim_text)
        added_years = claim_years - sib_years
        if added_years and sorted(claim_nums) == sorted(sib_nums):
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    code="S2A_MUTATED_YEAR_INSTEAD_OF_METRIC",
                    document_id=doc.document_id,
                    claim_id=claim.claim_id,
                    message=(
                        f"S2A/S2B claim appears derived from {best_sib.claim_id} (sim={best_ratio:.2f}) "
                        f"by changing year {sorted(sib_years)} -> {sorted(claim_years)} while metric numbers "
                        f"{claim_nums} stayed identical!"
                    ),
                    suggestion="Restore the original benchmark/paper year and perturb a table metric value or unit instead.",
                )
            )
            return issues

    # Check 2: Compare years in claim against all years present in the actual paper text
    if canonical is not None and claim_years:
        doc_years = set(_YEAR_RE.findall(canonical.narrative_text))
        for t in canonical.tables:
            doc_years.update(_YEAR_RE.findall(t.markdown))
            doc_years.update(_YEAR_RE.findall(t.caption or ""))
        phantom_years = claim_years - doc_years
        if phantom_years:
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    code="S2A_PHANTOM_YEAR_NOT_IN_PAPER",
                    document_id=doc.document_id,
                    claim_id=claim.claim_id,
                    message=(
                        f"Contradiction-trap claim mentions year(s) {sorted(phantom_years)} that do NOT "
                        f"exist anywhere in {doc.filename}. This turns a contradiction test into INSUFFICIENT_EVIDENCE."
                    ),
                    suggestion="Fix the year back to the paper's actual benchmark year and perturb the reported score/delta.",
                )
            )

    return issues


def audit_ground_truth(
    ground_truth_path: Path,
    fixtures_dir: Path,
    output_dir: Optional[Path] = None,
    skip_parse: bool = False,
    split_mode: str = "holdout",
) -> Tuple[List[AuditIssue], Dict[str, Any]]:
    raw = json.loads(ground_truth_path.read_text(encoding="utf-8"))
    ds = BenchmarkDataset.model_validate(raw)

    issues: List[AuditIssue] = []
    seen_claim_ids: Set[str] = set()
    verdict_counts: Counter = Counter()
    domain_counts: Counter = Counter()
    format_counts: Counter = Counter()
    slice_counts: Counter = Counter()
    human_times: List[float] = []
    unverified_count = 0

    for doc in ds.documents:
        doc_path = fixtures_dir / doc.filename

        # 1. Check document_id vs filename arXiv ID consistency
        id_match = _ARXIV_ID_RE.search(doc.document_id)
        fn_match = _ARXIV_ID_RE.search(doc.filename)
        if id_match and fn_match and id_match.groups() != fn_match.groups():
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    code="DOC_ID_FILENAME_MISMATCH",
                    document_id=doc.document_id,
                    claim_id="*",
                    message=(
                        f"document_id '{doc.document_id}' has arXiv ID {id_match.groups()} "
                        f"but filename '{doc.filename}' has {fn_match.groups()}."
                    ),
                    suggestion="Align document_id and filename to the exact same paper.",
                )
            )

        # 2. Parse actual paper fixture
        canonical: Optional[CanonicalDocument] = None
        tables_by_id: Dict[str, CanonicalTable] = {}
        if not skip_parse:
            if not doc_path.is_file():
                issues.append(
                    AuditIssue(
                        severity="ERROR",
                        code="MISSING_FIXTURE_FILE",
                        document_id=doc.document_id,
                        claim_id="*",
                        message=f"Paper fixture file not found: {doc_path}",
                        suggestion="Download/place the paper into benchmark/papers/ or fix filename.",
                    )
                )
            else:
                canonical = parse_document_canonical(str(doc_path))
                tables_by_id = {normalize_table_id(t.table_id): t for t in canonical.tables}
                if canonical.num_tables == 0:
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            code="ZERO_TABLES_PARSED",
                            document_id=doc.document_id,
                            claim_id="*",
                            message=f"Parser extracted 0 tables from {doc.filename}.",
                            suggestion="Inspect parser output or replace this document with one containing quantitative tables.",
                        )
                    )
                else:
                    eq_tables = [t.table_id for t in canonical.tables if _is_equation_like_table(t)]
                    if len(eq_tables) >= 5 or (len(eq_tables) / canonical.num_tables > 0.5):
                        issues.append(
                            AuditIssue(
                                severity="WARN",
                                code="EQUATION_OR_JUNK_TABLES_DETECTED",
                                document_id=doc.document_id,
                                claim_id="*",
                                message=(
                                    f"{len(eq_tables)}/{canonical.num_tables} parsed tables in {doc.filename} "
                                    f"look like non-data/equation wrapper tables (e.g. {eq_tables[:5]})."
                                ),
                                suggestion="Add HTML5 ltx_equation table filtering in parser.py and clear benchmark/cache/.",
                            )
                        )

        # 3. Audit every claim in the document
        for claim in doc.claims:
            verdict_counts[claim.expected_verdict] += 1
            domain_counts[doc.domain] += 1
            format_counts[doc.format] += 1
            slice_counts[getattr(claim, "slice", "unknown")] += 1
            if getattr(claim, "human_audit_time_sec", None) is not None:
                human_times.append(float(claim.human_audit_time_sec))
            if getattr(claim, "annotation_status", "") != "HUMAN_VERIFIED":
                unverified_count += 1

            # Duplicate claim_id check
            if claim.claim_id in seen_claim_ids:
                issues.append(
                    AuditIssue(
                        severity="ERROR",
                        code="DUPLICATE_CLAIM_ID",
                        document_id=doc.document_id,
                        claim_id=claim.claim_id,
                        message=f"Duplicate claim_id '{claim.claim_id}'.",
                    )
                )
            seen_claim_ids.add(claim.claim_id)

            # Non-tabular / equation prose detector
            if _EQUATION_PROSE_RE.search(claim.claim_text):
                issues.append(
                    AuditIssue(
                        severity="ERROR",
                        code="NON_TABULAR_EQUATION_CLAIM",
                        document_id=doc.document_id,
                        claim_id=claim.claim_id,
                        message=f"Claim looks like a mathematical derivation/equation, not a table claim: '{claim.claim_text[:80]}...'",
                        suggestion="Remove and replace with an empirical quantitative claim referencing experimental results.",
                    )
                )

            metric_nums = _extract_metric_numbers(claim.claim_text)
            if claim.expected_verdict in ("SUPPORTED", "CONTRADICTED", "WEAKLY_SUPPORTED"):
                if not metric_nums:
                    issues.append(
                        AuditIssue(
                            severity="WARN",
                            code="NO_METRIC_NUMBER_IN_TABULAR_CLAIM",
                            document_id=doc.document_id,
                            claim_id=claim.claim_id,
                            message=f"{claim.expected_verdict} claim has no numeric metric value: '{claim.claim_text[:80]}...'",
                            suggestion="Ensure claim makes a concrete quantitative/comparative statement checkable against a table.",
                        )
                    )
                if _QUALITATIVE_ONLY_RE.search(claim.claim_text) and len(metric_nums) <= 1:
                    issues.append(
                        AuditIssue(
                            severity="WARN",
                            code="PROSE_SETUP_NOT_TABLE_RESULT",
                            document_id=doc.document_id,
                            claim_id=claim.claim_id,
                            message=f"Claim looks like prose setup/methodology rather than a table result: '{claim.claim_text[:80]}...'",
                            suggestion="Verify whether this number actually comes from an experimental results table.",
                        )
                    )

            # 4. S2A / S2B Contradiction-Trap Validation
            if _is_contradiction_trap(claim):
                issues.extend(_check_s2a_year_mutation(doc, claim, canonical))
                if claim.expected_verdict != "CONTRADICTED":
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            code="TRAP_CLAIM_WRONG_VERDICT",
                            document_id=doc.document_id,
                            claim_id=claim.claim_id,
                            message=(
                                f"Claim ID/sub_slice indicates a contradiction trap (S2A/S2B), "
                                f"but expected_verdict is '{claim.expected_verdict}' instead of 'CONTRADICTED'."
                            ),
                            suggestion="Fix expected_verdict to 'CONTRADICTED' and attach the true table cell(s) being contradicted.",
                        )
                    )

            # 5. Cross-check expected_cells against real parsed tables
            exp_cells = claim.expected_cells or []
            if claim.expected_verdict == "INSUFFICIENT_EVIDENCE":
                if len(exp_cells) > 0:
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            code="INSUFFICIENT_HAS_EXPECTED_CELLS",
                            document_id=doc.document_id,
                            claim_id=claim.claim_id,
                            message=f"INSUFFICIENT_EVIDENCE claim should have 0 expected_cells, found {len(exp_cells)}.",
                        )
                    )
                # Reverse check: warn if an INSUFFICIENT_EVIDENCE claim actually matches real table data
                if canonical is not None and metric_nums:
                    claim_toks = _extract_tokens(claim.claim_text)
                    decimal_nums = [x for x in metric_nums if abs(x - round(x)) > 1e-6]
                    for t in canonical.tables:
                        if _is_equation_like_table(t):
                            continue
                        t_toks = _extract_tokens(f"{t.caption or ''} {' '.join(t.headers)} {' '.join(t.row_labels)}")
                        if len(claim_toks & t_toks) >= 2:
                            t_vals = {_try_float(c.text) for c in t.cells if not getattr(c, "is_column_header", False)}
                            # Check exact decimal match OR close match within 1.5 (like 41.0 vs 41.8!)
                            hit_exact = [x for x in decimal_nums if x in t_vals]
                            hit_near = [
                                (x, tv)
                                for x in decimal_nums
                                for tv in t_vals
                                if tv is not None and 0.05 < abs(x - tv) <= 1.5 and abs(x) >= 5.0
                            ]
                            if hit_exact:
                                issues.append(
                                    AuditIssue(
                                        severity="WARN",
                                        code="POSSIBLE_MISLABELED_INSUFFICIENT_EXACT_HIT",
                                        document_id=doc.document_id,
                                        claim_id=claim.claim_id,
                                        message=(
                                            f"Labeled INSUFFICIENT_EVIDENCE, but decimal value(s) {hit_exact} AND "
                                            f"matching keywords appear in {t.table_id} (Page {t.page_no})."
                                        ),
                                        suggestion="Double-check whether this claim is actually SUPPORTED or WEAKLY_SUPPORTED.",
                                    )
                                )
                                break
                            elif hit_near:
                                issues.append(
                                    AuditIssue(
                                        severity="WARN",
                                        code="POSSIBLE_MISLABELED_INSUFFICIENT_NEAR_CONTRADICTION",
                                        document_id=doc.document_id,
                                        claim_id=claim.claim_id,
                                        message=(
                                            f"Labeled INSUFFICIENT_EVIDENCE, but claim value vs {t.table_id} has "
                                            f"near-mismatch {hit_near[:2]} (possible real CONTRADICTION like 41.0 vs 41.8!)."
                                        ),
                                        suggestion="Inspect the table manually — this may be a real CONTRADICTED claim.",
                                    )
                                )
                                break
            else:
                # SUPPORTED, CONTRADICTED, or WEAKLY_SUPPORTED -> must ground in real parsed cells
                if len(exp_cells) == 0:
                    issues.append(
                        AuditIssue(
                            severity="ERROR",
                            code="TABULAR_CLAIM_MISSING_EXPECTED_CELLS",
                            document_id=doc.document_id,
                            claim_id=claim.claim_id,
                            message=f"{claim.expected_verdict} claim has 0 expected_cells.",
                            suggestion="Add the exact table_id, row_label, col_label, and cell_value from the paper.",
                        )
                    )
                elif canonical is not None:
                    verified_cell_nums: List[float] = []
                    for idx_ec, ec in enumerate(exp_cells):
                        tid_norm = normalize_table_id(ec.table_id)
                        table = tables_by_id.get(tid_norm)
                        if table is None:
                            issues.append(
                                AuditIssue(
                                    severity="ERROR",
                                    code="EXPECTED_TABLE_NOT_FOUND",
                                    document_id=doc.document_id,
                                    claim_id=claim.claim_id,
                                    message=(
                                        f"expected_cells[{idx_ec}] references '{ec.table_id}', which does NOT exist "
                                        f"in parsed tables ({sorted(t.table_id for t in canonical.tables)})."
                                    ),
                                    suggestion="Fix table_id or check why parser skipped/renumbered this table.",
                                )
                            )
                            continue

                        val_matches, aligned_matches = _find_matching_cells(
                            table,
                            ec.cell_value,
                            row_label=getattr(ec, "row_label", None),
                            col_label=getattr(ec, "col_label", None),
                        )
                        if not val_matches:
                            issues.append(
                                AuditIssue(
                                    severity="ERROR",
                                    code="EXPECTED_CELL_VALUE_NOT_IN_TABLE",
                                    document_id=doc.document_id,
                                    claim_id=claim.claim_id,
                                    message=(
                                        f"expected_cells[{idx_ec}] value '{ec.cell_value}' NOT FOUND in {table.table_id} "
                                        f"(Page {table.page_no})."
                                    ),
                                    suggestion="Copy the exact cell text from the parsed canonical table.",
                                )
                            )
                        elif not aligned_matches:
                            issues.append(
                                AuditIssue(
                                    severity="ERROR",
                                    code="EXPECTED_CELL_LABEL_MISMATCH",
                                    document_id=doc.document_id,
                                    claim_id=claim.claim_id,
                                    message=(
                                        f"expected_cells[{idx_ec}] value '{ec.cell_value}' exists in {table.table_id}, "
                                        f"but NOT at row='{getattr(ec, 'row_label', '')}', col='{getattr(ec, 'col_label', '')}'."
                                    ),
                                    suggestion="Update row_label/col_label to match the actual canonical table headers.",
                                )
                            )
                        else:
                            num = _try_float(ec.cell_value)
                            if num is not None:
                                verified_cell_nums.append(num)
                            if len(aligned_matches) > 1 and not (
                                getattr(ec, "row_label", None) and getattr(ec, "col_label", None)
                            ):
                                issues.append(
                                    AuditIssue(
                                        severity="WARN",
                                        code="AMBIGUOUS_EXPECTED_CELL_SPEC",
                                        document_id=doc.document_id,
                                        claim_id=claim.claim_id,
                                        message=(
                                            f"expected_cells[{idx_ec}] value '{ec.cell_value}' appears {len(aligned_matches)} times "
                                            f"in {table.table_id}; row_label & col_label should both be filled."
                                        ),
                                        suggestion="Populate exact row_label and col_label for unambiguous grounding evaluation.",
                                    )
                                )

                    # Check numeric consistency for SUPPORTED vs CONTRADICTED
                    if verified_cell_nums and metric_nums:
                        # Compute exact values + pairwise deltas + relative pcts
                        derived = set(verified_cell_nums)
                        for a in verified_cell_nums:
                            for b in verified_cell_nums:
                                if a != b:
                                    derived.add(abs(a - b))
                                    if abs(b) > 1e-9:
                                        derived.add(abs((a - b) / b * 100.0))

                        any_close = any(
                            abs(cn - dv) <= max(0.15, 0.01 * abs(dv))
                            for cn in metric_nums
                            for dv in derived
                        )
                        if claim.expected_verdict == "SUPPORTED" and not any_close:
                            issues.append(
                                AuditIssue(
                                    severity="WARN",
                                    code="SUPPORTED_CLAIM_NUMBERS_NOT_MATCHING_CELLS",
                                    document_id=doc.document_id,
                                    claim_id=claim.claim_id,
                                    message=(
                                        f"SUPPORTED claim numbers {metric_nums} do not match expected_cells "
                                        f"values {verified_cell_nums} (or their simple delta/%)."
                                    ),
                                    suggestion="Check whether this claim is actually CONTRADICTED or cites the wrong cell.",
                                )
                            )
                        if (
                            claim.expected_verdict == "CONTRADICTED"
                            and len(verified_cell_nums) == 1
                            and len(metric_nums) == 1
                            and abs(metric_nums[0] - verified_cell_nums[0]) <= 0.05
                            and not _has_unit_or_inequality_conflict(claim.claim_text, exp_cells)
                        ):
                            issues.append(
                                AuditIssue(
                                    severity="ERROR",
                                    code="CONTRADICTED_CLAIM_MATCHES_CELL_VALUE",
                                    document_id=doc.document_id,
                                    claim_id=claim.claim_id,
                                    message=(
                                        f"CONTRADICTED claim states {metric_nums[0]} which EQUALS expected cell "
                                        f"{verified_cell_nums[0]} (no numeric contradiction!)."
                                    ),
                                    suggestion="Perturb the claimed number/direction or change verdict to SUPPORTED.",
                                )
                            )

    # 6. Dataset-level methodology & balance checks (skipped in challenge_set split mode)
    total_claims = sum(verdict_counts.values())
    if split_mode != "challenge_set":
        if total_claims < 100:
            issues.append(
                AuditIssue(
                    severity="WARN",
                    code="SMALL_DATASET_SIZE",
                    document_id="*",
                    claim_id="*",
                    message=f"Total claims = {total_claims} (Stage 4 locked minimum target is 100-150 claims).",
                    suggestion="Expand annotated papers/claims before running final holdout evaluation.",
                )
            )
        if total_claims > 0:
            ins_ratio = verdict_counts["INSUFFICIENT_EVIDENCE"] / total_claims
            con_ratio = verdict_counts["CONTRADICTED"] / total_claims
            if ins_ratio > 0.35:
                issues.append(
                    AuditIssue(
                        severity="ERROR",
                        code="SKEWED_INSUFFICIENT_RATIO",
                        document_id="*",
                        claim_id="*",
                        message=(
                            f"INSUFFICIENT_EVIDENCE is {verdict_counts['INSUFFICIENT_EVIDENCE']}/{total_claims} "
                            f"({ins_ratio*100:.1f}%) — exceeds 35% threshold and distorts Macro-F1 / Attribution!"
                        ),
                        suggestion="Target ~15-25% INSUFFICIENT_EVIDENCE on Main Holdout; replace non-tabular prose claims.",
                    )
                )
            if con_ratio < 0.08:
                issues.append(
                    AuditIssue(
                        severity="ERROR",
                        code="TOO_FEW_CONTRADICTIONS",
                        document_id="*",
                        claim_id="*",
                        message=(
                            f"CONTRADICTED is only {verdict_counts['CONTRADICTED']}/{total_claims} ({con_ratio*100:.1f}%). "
                            f"Cannot reliably measure Contradiction Recall or Python Numeric Override."
                        ),
                        suggestion="Include natural contradictions + Challenge Set numeric/unit traps (target >= 15-25%).",
                    )
                )

        for fmt, cnt in format_counts.items():
            if cnt < 10:
                issues.append(
                    AuditIssue(
                        severity="WARN",
                        code="TINY_FORMAT_SLICE",
                        document_id="*",
                        claim_id="*",
                        message=f"Format '{fmt}' has only n={cnt} claims (too small for reliable marginal disaggregation).",
                        suggestion="Add more verified claims for this format (recommended >= 15-20 per format).",
                    )
                )

    if human_times:
        s_t = sorted(human_times)
        med = s_t[len(s_t) // 2]
        if med < 10.0:
            issues.append(
                AuditIssue(
                    severity="ERROR",
                    code="UNREALISTIC_HUMAN_AUDIT_TIME",
                    document_id="*",
                    claim_id="*",
                    message=(
                        f"Median human_audit_time_sec is {med:.2f}s (n={len(human_times)}), which is unrealistically "
                        f"fast for opening a paper, finding a table cell, and verifying arithmetic manually."
                    ),
                    suggestion="Re-measure true manual verification time with a stopwatch on 15-20 representative claims.",
                )
            )

    if ds.split == "holdout_locked" and unverified_count > 0:
        issues.append(
            AuditIssue(
                severity="ERROR",
                code="UNVERIFIED_CLAIMS_IN_LOCKED_HOLDOUT",
                document_id="*",
                claim_id="*",
                message=f"{unverified_count}/{total_claims} claims in holdout_locked are NOT marked HUMAN_VERIFIED.",
                suggestion="Manually inspect and mark every claim HUMAN_VERIFIED before locking holdout.",
            )
        )

    stats = {
        "ground_truth_file": str(ground_truth_path),
        "split": ds.split,
        "split_mode": split_mode,
        "total_documents": len(ds.documents),
        "total_claims": total_claims,
        "verdict_distribution": dict(verdict_counts),
        "domain_distribution": dict(domain_counts),
        "format_distribution": dict(format_counts),
        "slice_distribution": dict(slice_counts),
        "error_count": sum(1 for i in issues if i.severity == "ERROR"),
        "warning_count": sum(1 for i in issues if i.severity == "WARN"),
    }

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "ground_truth_audit_report.json").write_text(
            json.dumps({"stats": stats, "issues": [asdict(i) for i in issues]}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        csv_path = output_dir / "ground_truth_audit_issues.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f, fieldnames=["severity", "code", "document_id", "claim_id", "message", "suggestion"]
            )
            writer.writeheader()
            for iss in issues:
                writer.writerow(asdict(iss))

    return issues, stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Cross-check VeriClaim Ground Truth against parsed paper tables.")
    parser.add_argument("--ground-truth", required=True, help="Path to ground_truth JSON file")
    parser.add_argument("--fixtures-dir", default="benchmark/papers", help="Directory containing paper files")
    parser.add_argument("--output-dir", default="artifacts/gt_audit", help="Directory to save JSON/CSV audit reports")
    parser.add_argument("--skip-parse", action="store_true", help="Run metadata/text checks only without parsing files")
    parser.add_argument(
        "--split-mode",
        choices=["holdout", "dev_val", "challenge_set"],
        default="holdout",
        help="Audit mode: 'challenge_set' skips dataset-level holdout size/balance/format-slice checks",
    )
    args = parser.parse_args()

    issues, stats = audit_ground_truth(
        ground_truth_path=Path(args.ground_truth),
        fixtures_dir=Path(args.fixtures_dir),
        output_dir=Path(args.output_dir),
        skip_parse=args.skip_parse,
        split_mode=args.split_mode,
    )

    print("=" * 72)
    print(f"GROUND TRUTH AUDIT SUMMARY — {stats['ground_truth_file']} (split={stats['split']}, mode={stats['split_mode']})")
    print("=" * 72)
    print(f"Documents: {stats['total_documents']} | Total Claims: {stats['total_claims']}")
    print(f"Verdicts : {stats['verdict_distribution']}")
    print(f"Domains  : {stats['domain_distribution']}")
    print(f"Formats  : {stats['format_distribution']}")
    print(f"Slices   : {stats['slice_distribution']}")
    print("-" * 72)
    print(f"ERRORS: {stats['error_count']} | WARNINGS: {stats['warning_count']}")
    print("-" * 72)

    for iss in issues:
        print(f"[{iss.severity}] {iss.code} | {iss.document_id} :: {iss.claim_id}")
        print(f"   {iss.message}")
        if iss.suggestion:
            print(f"   -> Fix: {iss.suggestion}")

    print(f"\nSaved full audit report to {args.output_dir}/ground_truth_audit_report.json & .csv")
    if stats["error_count"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
