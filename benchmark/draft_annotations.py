"""Generate DRAFT_UNVERIFIED candidate annotations (Slice 1 + Slice 2) for human review.

Every generated item is tagged annotation_status='DRAFT_UNVERIFIED'.
run_benchmark.py refuses to run on a locked holdout until a human reviews and approves every claim
using benchmark/annotate_cli.py.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmark.schema import BenchmarkClaim, BenchmarkDataset, BenchmarkDocument, ExpectedCell  # noqa: E402
from parser import parse_document_canonical  # noqa: E402
from retrieval import retrieve_candidate_tables  # noqa: E402

try:
    from parser import is_quantitative_table  # type: ignore  # noqa: E402
except ImportError:  # Fallback if parser.is_quantitative_table is not yet imported
    _NUM_TOK_FALLBACK_RE = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")

    def is_quantitative_table(table) -> bool:  # type: ignore[misc]
        if len(getattr(table, "rows", [])) < 2:
            return False
        non_hdr = [c for c in getattr(table, "cells", []) if not getattr(c, "is_column_header", False)]
        num_cells = [c for c in non_hdr if _NUM_TOK_FALLBACK_RE.search(getattr(c, "text", "") or "")]
        if len(num_cells) < 2:
            return False
        md = getattr(table, "markdown", "") or ""
        if "\\displaystyle" in md or "\\frac" in md:
            return False
        return True

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
_EQUATION_PROSE_RE = re.compile(
    r"\b(following eq\.?|equation\s+\d+|log-linearize|summing over|theorem\s+\d+|lemma\s+\d+|proof\s+of)\b",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"\b(199\d|20[0-3]\d)\b")
_QUANT_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?\s*(?:%|pp\b|BLEU|F1|ROUGE|accuracy|AUC|TEDS|EM\b|MMLU|GSM8K|MATH|points?|x\b|×|·\s*10\^))|"
    r"(?:\b(?:achieves?|outperforms?|improves?|reaches?|obtains?|surpasses?|reduces?|increases?|beats?)\b[^.]{0,60}\b\d+(?:\.\d+)?\b)",
    re.IGNORECASE,
)
_NUM_RE = re.compile(r"(\d+\.\d+|\d{2,})")


def _extract_slice1_sentences(doc, max_sentences: int = 5) -> List[tuple[str, str]]:
    """Systematically take the first quantitative sentences from Abstract and Main Results (no cherry-picking)."""
    selected: List[tuple[str, str]] = []
    seen: set[str] = set()
    target_sections = [
        s
        for s in doc.sections
        if s.priority >= 0
        and (
            any(k in s.heading.lower() for k in ("abstract", "preamble", "result", "experiment", "evaluation", "main"))
            or any(k in s.text[:400].lower() for k in ("abstract", "results", "experiments", "evaluation", "table 1", "table 2"))
        )
    ]
    if not target_sections:
        target_sections = [s for s in doc.sections if s.priority >= 0]

    for sec in target_sections:
        prose = "\n".join(ln for ln in sec.text.splitlines() if not ln.strip().startswith("|"))
        for sent in _SENT_SPLIT_RE.split(prose):
            sent = " ".join(sent.split()).strip()
            if len(sent) < 40 or len(sent) > 360:
                continue
            if _EQUATION_PROSE_RE.search(sent):
                continue
            key = sent.lower()
            if key in seen:
                continue
            if _QUANT_RE.search(sent):
                seen.add(key)
                selected.append((sec.heading, sent))
                if len(selected) >= max_sentences:
                    return selected
    return selected


def _prefill_cells(doc, claim_text: str) -> List[ExpectedCell]:
    quant_tables = [t for t in doc.tables if is_quantitative_table(t)]
    if not quant_tables:
        return []
    filtered_doc = doc.model_copy(update={"tables": quant_tables})
    ranked = retrieve_candidate_tables(filtered_doc, claim_text, top_k=1)
    if not ranked:
        return []
    top = ranked[0]
    table = next((t for t in quant_tables if t.table_id == top.table_id), None)
    if table is None or not top.matched_numbers:
        return []
    cells: List[ExpectedCell] = []
    for num_str in top.matched_numbers[:2]:
        # Require exact numeric token boundary (prevents "3" matching "89.43" or "20" matching "2018")
        exact_pat = re.compile(rf"(?<![\d.]){re.escape(num_str)}(?![\d.])")
        for cell in table.cells:
            if not cell.is_column_header and exact_pat.search(cell.text):
                cells.append(
                    ExpectedCell(
                        table_id=table.table_id,
                        page_no=table.page_no,
                        row_label=cell.row_label,
                        col_label=cell.col_label,
                        cell_value=cell.text,
                    )
                )
                break
    return cells


def _perturb_digit(sentence: str) -> str | None:
    """Create a minimal 1-number contradiction perturbation (Slice 2A), never mutating years (1990-2039)."""
    year_spans = {(m.start(), m.end()) for m in _YEAR_RE.finditer(sentence)}
    for m in _NUM_RE.finditer(sentence):
        orig = m.group(1)
        if (m.start(1), m.end(1)) in year_spans:
            continue
        if "." not in orig and len(orig) == 4 and 1990 <= int(orig) <= 2039:
            continue
        try:
            val = float(orig)
            new_val = round(val + (5.2 if "." in orig else 7), 1 if "." in orig else 0)
            replacement = f"{new_val:.1f}" if "." in orig else str(int(new_val))
            return sentence[: m.start(1)] + replacement + sentence[m.end(1) :]
        except ValueError:
            continue
    return None


def draft_dataset(
    manifest_path: Path,
    papers_dir: Path,
    out_path: Path,
    backend: str = "lite",
) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    docs: List[BenchmarkDocument] = []
    out_path.parent.mkdir(parents=True, exist_ok=True)

    for idx_p, p in enumerate(manifest.get("papers", []), 1):
        fpath = papers_dir / p["filename"]
        if not fpath.is_file():
            print(f"[SKIP] Missing local paper: {fpath.name}")
            continue
        print(f"[{idx_p}/{len(manifest.get('papers', []))}] Parsing {fpath.name} (backend={backend})...", flush=True)
        try:
            canonical = parse_document_canonical(str(fpath), backend_override=backend)
        except Exception as exc:
            print(f"  [WARN] Failed to parse {fpath.name}: {exc}")
            continue
        prefix = p["document_id"].upper().replace("-", "_")
        claims: List[BenchmarkClaim] = []

        # Slice 1: Natural Wild (~60%)
        s1_sents = _extract_slice1_sentences(canonical, max_sentences=5)
        for idx, (sec_name, sent) in enumerate(s1_sents, 1):
            prefilled = _prefill_cells(canonical, sent)
            verdict = "SUPPORTED" if prefilled else "INSUFFICIENT_EVIDENCE"
            sub = "1A_natural_supported" if prefilled else "1C_natural_insufficient"
            claims.append(
                BenchmarkClaim(
                    claim_id=f"{prefix}_S1_{idx:02d}",
                    claim_text=sent,
                    section=sec_name,
                    slice="natural_wild",
                    sub_slice=sub,
                    expected_verdict=verdict,
                    expected_cells=prefilled,
                    rationale="DRAFT: verify cells and verdict manually.",
                    annotation_status="DRAFT_UNVERIFIED",
                )
            )

        # Slice 2A: Minimal 1-number contradiction perturbation
        if s1_sents:
            perturbed = _perturb_digit(s1_sents[0][1])
            if perturbed:
                prefilled = _prefill_cells(canonical, s1_sents[0][1])
                claims.append(
                    BenchmarkClaim(
                        claim_id=f"{prefix}_S2A_01",
                        claim_text=perturbed,
                        section="Synthetic Stress (2A)",
                        slice="audit_stress",
                        sub_slice="2A_subtle_contradiction",
                        error_trap_type="single_number_perturbation",
                        expected_verdict="CONTRADICTED" if prefilled else "INSUFFICIENT_EVIDENCE",
                        expected_cells=prefilled,
                        rationale="DRAFT 2A: verify perturbed number conflicts with cited table cell.",
                        annotation_status="DRAFT_UNVERIFIED",
                    )
                )

        # Slice 2C: Out-of-table abstention trap
        claims.append(
            BenchmarkClaim(
                claim_id=f"{prefix}_S2C_01",
                claim_text=f"In {p['title']}, training consumed 420 kWh of electricity with peak carbon intensity of 310 gCO2/kWh.",
                section="Synthetic Stress (2C)",
                slice="audit_stress",
                sub_slice="2C_out_of_table_abstention",
                error_trap_type="missing_metric",
                expected_verdict="INSUFFICIENT_EVIDENCE",
                expected_cells=[],
                rationale="DRAFT 2C: verify no table in this paper reports kWh/carbon intensity.",
                annotation_status="DRAFT_UNVERIFIED",
            )
        )

        docs.append(
            BenchmarkDocument(
                document_id=p["document_id"],
                filename=p["filename"],
                domain=p["domain"],
                format=p["format"],
                layout_complexity=p.get("layout_complexity", "standard"),
                num_pages=canonical.num_pages,
                source_url=p.get("source_url"),
                license=p.get("license"),
                conversion_note=p.get("conversion_note"),
                claims=claims,
            )
        )

        # Incremental save after each paper so progress is never lost
        ds = BenchmarkDataset(split="draft", documents=docs)
        out_path.write_text(ds.model_dump_json(indent=2), encoding="utf-8")

    total_claims = sum(len(d.claims) for d in docs)
    print(f"Wrote {len(docs)} documents / {total_claims} DRAFT_UNVERIFIED claims -> {out_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Draft DRAFT_UNVERIFIED candidate benchmark annotations")
    parser.add_argument("--manifest", default="benchmark/dataset_manifest.json")
    parser.add_argument("--papers-dir", default="benchmark/papers")
    parser.add_argument("--out", default="benchmark/data/draft_annotations.json")
    parser.add_argument("--backend", choices=["lite", "docling"], default="lite", help="Parser backend for fast drafting (default: lite)")
    args = parser.parse_args()
    draft_dataset(Path(args.manifest), Path(args.papers_dir), Path(args.out), backend=args.backend)


if __name__ == "__main__":
    main()
