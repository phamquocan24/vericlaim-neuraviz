"""Layered lexical + structural candidate evidence retrieval for VeriClaim Stage 4."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Set

from schemas import CanonicalDocument, CanonicalTable, ExtractedClaimItem

_STOPWORDS: Set[str] = {
    "the", "and", "for", "with", "that", "this", "from", "our", "are", "was", "were",
    "has", "have", "had", "not", "but", "all", "can", "also", "than", "into", "over",
    "under", "more", "less", "most", "using", "used", "based", "model", "models",
    "method", "results", "result", "table", "figure", "paper", "shows", "show",
    "achieves", "achieve", "achieved", "outperforms", "improves", "score", "scores",
    "task", "tasks", "benchmark", "benchmarks", "evaluation", "experiments",
}

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9._+-]*")
_NUM_RE = re.compile(r"(?<!\d)-?\d+(?:\.\d+)?")
_ACCT_NEG_NUM_RE = re.compile(
    r"\(\s*[$€£¥]?\s*(\d+(?:\.\d+)?)\s*(?:%|bps|pp)?\s*\)",
    re.IGNORECASE,
)
_TABLE_REF_RE = re.compile(r"\btable\s+(\d+)\b", re.IGNORECASE)
_THOUSANDS_COMMA_RE = re.compile(r"(?<=\d),(?=\d{3}\b)")


@dataclass
class TableRetrievalScore:
    table_id: str
    page_no: int
    score: float
    explicit_ref: bool = False
    matched_numbers: List[str] = field(default_factory=list)
    top_row_indices: List[int] = field(default_factory=list)


def _tokenize(text: str) -> Set[str]:
    if not text:
        return set()
    tokens = set(_TOKEN_RE.findall(text.lower()))
    return {t for t in tokens if len(t) >= 2 and t not in _STOPWORDS}


def _extract_num_strings(text: str) -> Set[str]:
    if not text:
        return set()
    cleaned = _THOUSANDS_COMMA_RE.sub("", text)
    nums: Set[str] = set()
    for m in _NUM_RE.finditer(cleaned):
        tok = m.group(0)
        nums.add(tok)
        if tok.startswith("-"):
            nums.add(tok[1:])
    for m in _ACCT_NEG_NUM_RE.finditer(cleaned):
        val = m.group(1)
        nums.add(val)
        nums.add(f"-{val}")
    return nums


def _extract_unit_cues(text: str) -> Set[str]:
    if not text:
        return set()
    cues: Set[str] = set()
    if "%" in text or re.search(r"\bpercent(?:age)?\b", text, re.IGNORECASE):
        cues.add("pct")
    if re.search(r"\bbps\b|\bbasis\s+points?\b", text, re.IGNORECASE):
        cues.add("bps")
    if re.search(r"\bpp\b|\bpercentage\s+points?\b", text, re.IGNORECASE):
        cues.add("pp")
    if "$" in text or re.search(r"\busd\b", text, re.IGNORECASE):
        cues.add("usd")
    if "€" in text or re.search(r"\beur\b", text, re.IGNORECASE):
        cues.add("eur")
    if "£" in text or re.search(r"\bgbp\b", text, re.IGNORECASE):
        cues.add("gbp")
    if "¥" in text or re.search(r"\bjpy\b", text, re.IGNORECASE):
        cues.add("jpy")
    if re.search(r"\$\s*\d*(?:\.\d+)?\s*m\b|\b\$m\b|\bmillions?\b", text, re.IGNORECASE):
        cues.add("millions")
    if re.search(r"\$\s*\d*(?:\.\d+)?\s*b\b|\b\$b\b|\bbillions?\b", text, re.IGNORECASE):
        cues.add("billions")
    return cues


def score_table_for_claim(claim_text: str, table: CanonicalTable) -> TableRetrievalScore:
    """Compute a deterministic lexical + numeric + structural + unit-cue alignment score for one table."""
    claim_tokens = _tokenize(claim_text)
    claim_nums = _extract_num_strings(claim_text)
    claim_units = _extract_unit_cues(claim_text)

    # Check explicit "Table N" mention in the claim text
    explicit_refs = {f"table {m.group(1)}" for m in _TABLE_REF_RE.finditer(claim_text)}
    is_explicit = table.table_id.lower() in explicit_refs

    effective_row_labels = table.row_labels or [r[0] for r in table.rows if r]
    caption_tokens = _tokenize(table.caption or "")
    header_tokens = _tokenize(" ".join(table.headers))
    row_label_tokens = _tokenize(" ".join(effective_row_labels))

    cap_overlap = len(claim_tokens & caption_tokens)
    hdr_overlap = len(claim_tokens & header_tokens)
    row_overlap = len(claim_tokens & row_label_tokens)

    table_unit_text = " ".join(
        [
            table.caption or "",
            " ".join(table.headers),
            " ".join(effective_row_labels),
            table.markdown[:2000],
        ]
    )
    table_units = _extract_unit_cues(table_unit_text)
    unit_overlap = len(claim_units & table_units)

    # Number overlap against table cells (strong signal for exact numeric grounding)
    table_nums = _extract_num_strings(table.markdown)
    matched_nums = sorted(claim_nums & table_nums)

    # Score individual rows to identify candidate rows within large tables
    row_scores: List[tuple[float, int]] = []
    for r_idx, row in enumerate(table.rows):
        row_str = " ".join(row)
        r_tok = len(claim_tokens & _tokenize(row_str))
        r_num = len(claim_nums & _extract_num_strings(row_str))
        r_score = r_tok * 1.5 + r_num * 3.0
        if r_score > 0:
            row_scores.append((r_score, r_idx))
    row_scores.sort(key=lambda x: x[0], reverse=True)
    top_rows = [idx for _, idx in row_scores[:5]]

    total_score = (
        (10.0 if is_explicit else 0.0)
        + cap_overlap * 2.5
        + hdr_overlap * 2.0
        + row_overlap * 2.0
        + unit_overlap * 1.5
        + len(matched_nums) * 3.0
    )

    return TableRetrievalScore(
        table_id=table.table_id,
        page_no=table.page_no,
        score=round(total_score, 2),
        explicit_ref=is_explicit,
        matched_numbers=matched_nums,
        top_row_indices=top_rows,
    )


def retrieve_candidate_tables(
    doc: CanonicalDocument,
    claim_text: str,
    top_k: int = 3,
    min_score: float = 0.5,
) -> List[TableRetrievalScore]:
    """Rank all tables in a CanonicalDocument for a single claim."""
    if not doc.tables:
        return []
    scored = [score_table_for_claim(claim_text, t) for t in doc.tables]
    scored.sort(key=lambda s: s.score, reverse=True)
    filtered = [s for s in scored if s.score >= min_score]
    if not filtered:
        return scored[: min(top_k, len(scored))]
    return filtered[:top_k]


def select_tables_for_batch(
    doc: CanonicalDocument,
    claims: List[ExtractedClaimItem],
    max_table_chars: int = 45000,
    top_k_per_claim: int = 3,
) -> tuple[List[CanonicalTable], dict[str, List[str]]]:
    """Select candidate tables for a batch of claims and return per-claim retrieved table IDs."""
    per_claim_ids: dict[str, List[str]] = {}
    table_agg_score: dict[str, float] = {t.table_id: 0.0 for t in doc.tables}

    for c in claims:
        ranked = retrieve_candidate_tables(doc, c.claim_text, top_k=top_k_per_claim)
        per_claim_ids[c.claim_id] = [r.table_id for r in ranked]
        for r in ranked:
            table_agg_score[r.table_id] = max(table_agg_score.get(r.table_id, 0.0), r.score)
        # Also boost LLM-suggested candidate_table_ids if present
        for tid in c.candidate_table_ids:
            if tid in table_agg_score:
                table_agg_score[tid] += 2.0

    # If all tables fit comfortably inside context budget, keep all ordered by relevance
    ordered_tables = sorted(
        doc.tables,
        key=lambda t: table_agg_score.get(t.table_id, 0.0),
        reverse=True,
    )
    selected: List[CanonicalTable] = []
    used = 0
    for t in ordered_tables:
        t_len = len(t.markdown) + 120
        if used + t_len <= max_table_chars or not selected:
            selected.append(t)
            used += t_len

    # Preserve document order for clean reading by the LLM
    selected.sort(key=lambda t: (t.page_no, t.table_id))
    return selected, per_claim_ids
