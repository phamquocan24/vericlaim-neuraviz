"""Docling-based canonical document and table provenance parser."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from schemas import BBox, CanonicalDocument, CanonicalTable, DocumentSection, TableCell

if TYPE_CHECKING:
    from docling.document_converter import DocumentConverter

logger = logging.getLogger(__name__)

_converter_lock = threading.Lock()
_converter_instance: Optional["DocumentConverter"] = None
_parse_cache_lock = threading.Lock()
_parse_cache: "OrderedDict[str, CanonicalDocument]" = OrderedDict()
_MAX_PARSE_CACHE = 8

# Matches flattened PDF scientific notation such as "3.3 · 1018", "2.3 × 1019", "1.5 * 10-4"
_SCI_NOTATION_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*([·•×⋅\*])\s*10([+-]?\d{1,2})(?!\d)"
)


def repair_scientific_notation(text: str) -> str:
    """Restore missing '^' in PDF-flattened scientific notation (e.g. '3.3 · 1018' -> '3.3 · 10^18')."""
    if not text:
        return text
    return _SCI_NOTATION_RE.sub(r"\1 \2 10^\3", text)

# Priority ordering for scientific paper sections
HIGH_PRIORITY_SECTIONS = (
    "abstract",
    "result",
    "experiment",
    "evaluation",
    "ablation",
    "discussion",
    "conclusion",
    "main",
    "finding",
    "performance",
)
LOW_PRIORITY_SECTIONS = (
    "reference",
    "bibliography",
    "acknowledg",
    "appendix",
    "ethics",
    "broader impact",
    "checklist",
)


def get_converter() -> "DocumentConverter":
    """Return a process-wide cached DocumentConverter singleton (lazy-imported for fast startup)."""
    global _converter_instance
    if _converter_instance is None:
        with _converter_lock:
            if _converter_instance is None:
                from docling.document_converter import DocumentConverter

                logger.info("Initializing Docling DocumentConverter (first-run model load)...")
                _converter_instance = DocumentConverter()
    return _converter_instance


def _extract_bbox(bbox_obj) -> Optional[BBox]:
    if bbox_obj is None:
        return None
    try:
        return BBox(
            l=round(float(bbox_obj.l), 2),
            t=round(float(bbox_obj.t), 2),
            r=round(float(bbox_obj.r), 2),
            b=round(float(bbox_obj.b), 2),
        )
    except Exception:
        return None


def _parse_markdown_grid(md_table: str) -> Tuple[List[str], List[str], List[List[str]], List[TableCell]]:
    """Fallback grid parser from a markdown pipe table."""
    lines = [ln.strip() for ln in md_table.splitlines() if ln.strip().startswith("|")]
    if not lines:
        return [], [], [], []

    parsed_rows: List[List[str]] = []
    for ln in lines:
        parts = [p.strip() for p in ln.strip("|").split("|")]
        # Skip separator row like | --- | :---: |
        if all(re.fullmatch(r":?-{2,}:?", p.replace(" ", "")) for p in parts if p):
            continue
        parsed_rows.append(parts)

    if not parsed_rows:
        return [], [], [], []

    num_cols = max(len(r) for r in parsed_rows)
    grid = [r + [""] * (num_cols - len(r)) for r in parsed_rows]
    headers = grid[0]
    row_labels = [r[0] if r else "" for r in grid]

    cells: List[TableCell] = []
    for r_idx, row in enumerate(grid):
        for c_idx, val in enumerate(row):
            cells.append(
                TableCell(
                    row_idx=r_idx,
                    col_idx=c_idx,
                    row_label=row[0] if row else "",
                    col_label=headers[c_idx] if c_idx < len(headers) else f"Col {c_idx}",
                    text=val,
                    is_column_header=(r_idx == 0),
                    is_row_header=(c_idx == 0 and r_idx > 0),
                )
            )
    return headers, row_labels, grid, cells


def _extract_table_grid(table, doc, md_table: str) -> Tuple[List[str], List[str], List[List[str]], List[TableCell]]:
    """Extract structured 2D grid, headers, row labels, and cell provenance from a Docling table."""
    table_data = getattr(table, "data", None)
    table_cells = getattr(table_data, "table_cells", None) if table_data is not None else None
    num_rows = getattr(table_data, "num_rows", 0) if table_data is not None else 0
    num_cols = getattr(table_data, "num_cols", 0) if table_data is not None else 0

    if not table_cells or num_rows <= 0 or num_cols <= 0:
        return _parse_markdown_grid(md_table)

    grid: List[List[str]] = [["" for _ in range(num_cols)] for _ in range(num_rows)]
    col_header_rows: set[int] = set()
    row_header_cols: set[int] = set()
    cell_bboxes: Dict[Tuple[int, int], Optional[BBox]] = {}
    cell_flags: Dict[Tuple[int, int], Tuple[bool, bool]] = {}

    for cell in table_cells:
        text = repair_scientific_notation((getattr(cell, "text", "") or "").strip())
        r0 = int(getattr(cell, "start_row_offset_idx", 0))
        r1 = int(getattr(cell, "end_row_offset_idx", r0 + 1))
        c0 = int(getattr(cell, "start_col_offset_idx", 0))
        c1 = int(getattr(cell, "end_col_offset_idx", c0 + 1))
        is_col_hdr = bool(getattr(cell, "column_header", False))
        is_row_hdr = bool(getattr(cell, "row_header", False))
        bbox = _extract_bbox(getattr(cell, "bbox", None))

        if is_col_hdr:
            for r in range(r0, min(r1, num_rows)):
                col_header_rows.add(r)
        if is_row_hdr:
            for c in range(c0, min(c1, num_cols)):
                row_header_cols.add(c)

        for r in range(max(0, r0), min(r1, num_rows)):
            for c in range(max(0, c0), min(c1, num_cols)):
                if text:
                    grid[r][c] = text
                cell_bboxes[(r, c)] = bbox
                cell_flags[(r, c)] = (is_col_hdr, is_row_hdr)

    # Build composite column headers (handles multi-row headers cleanly)
    header_row_indices = sorted(col_header_rows) if col_header_rows else [0]
    headers: List[str] = []
    for c in range(num_cols):
        parts: List[str] = []
        for r in header_row_indices:
            val = grid[r][c].strip()
            if val and (not parts or parts[-1] != val):
                parts.append(val)
        headers.append(" / ".join(parts) if parts else f"Col {c + 1}")

    # Build row labels from row-header columns (or column 0 fallback)
    row_hdr_indices = sorted(row_header_cols) if row_header_cols else [0]
    row_labels: List[str] = []
    for r in range(num_rows):
        parts = []
        for c in row_hdr_indices:
            val = grid[r][c].strip()
            if val and (not parts or parts[-1] != val):
                parts.append(val)
        row_labels.append(" | ".join(parts) if parts else f"Row {r + 1}")

    cells: List[TableCell] = []
    for r in range(num_rows):
        for c in range(num_cols):
            is_ch, is_rh = cell_flags.get((r, c), (r in header_row_indices, c in row_hdr_indices))
            cells.append(
                TableCell(
                    row_idx=r,
                    col_idx=c,
                    row_label=row_labels[r],
                    col_label=headers[c],
                    text=grid[r][c],
                    is_column_header=is_ch,
                    is_row_header=is_rh,
                    bbox=cell_bboxes.get((r, c)),
                )
            )

    return headers, row_labels, grid, cells


def _section_priority(heading: str) -> int:
    h = heading.lower()
    if any(k in h for k in LOW_PRIORITY_SECTIONS):
        return -1
    if any(k in h for k in HIGH_PRIORITY_SECTIONS):
        return 2
    return 1


def _split_into_sections(full_markdown: str) -> List[DocumentSection]:
    """Split Docling markdown into titled sections and drop reference-heavy noise."""
    heading_re = re.compile(r"^(#{1,4})\s+(.+)$", re.MULTILINE)
    matches = list(heading_re.finditer(full_markdown))
    if not matches:
        return [DocumentSection(heading="Document", text=full_markdown.strip(), priority=1)]

    sections: List[DocumentSection] = []
    preamble = full_markdown[: matches[0].start()].strip()
    if preamble:
        sections.append(DocumentSection(heading="Preamble / Abstract", text=preamble, priority=2))

    for idx, m in enumerate(matches):
        heading = m.group(2).strip()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(full_markdown)
        body = full_markdown[start:end].strip()
        if not body:
            continue
        sections.append(
            DocumentSection(
                heading=heading,
                text=body,
                priority=_section_priority(heading),
            )
        )
    return sections


def build_prioritized_narrative(sections: List[DocumentSection], max_chars: int = 32000) -> str:
    """Assemble narrative text prioritizing Abstract/Results/Experiments/Discussion over References."""
    included = [s for s in sections if s.priority >= 0]
    if not included:
        included = sections

    # Keep high-priority sections first if total length exceeds budget, preserving relative order
    total_len = sum(len(s.heading) + len(s.text) + 10 for s in included)
    if total_len <= max_chars:
        return "\n\n".join(f"## {s.heading}\n{s.text}" for s in included)

    # First allocate budget to high-priority sections (priority == 2), then normal (priority == 1)
    selected_indices: set[int] = set()
    used = 0
    for target_prio in (2, 1):
        for idx, sec in enumerate(included):
            if sec.priority != target_prio:
                continue
            chunk_len = len(sec.heading) + len(sec.text) + 10
            if used + chunk_len <= max_chars:
                selected_indices.add(idx)
                used += chunk_len
            elif max_chars - used > 800:
                selected_indices.add(idx)
                used = max_chars

    parts: List[str] = []
    remaining = max_chars
    for idx, sec in enumerate(included):
        if idx not in selected_indices or remaining <= 0:
            continue
        block = f"## {sec.heading}\n{sec.text}"
        if len(block) > remaining:
            block = block[:remaining] + "\n...[truncated]"
        parts.append(block)
        remaining -= len(block) + 2

    return "\n\n".join(parts)


def _file_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with Path(file_path).open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _grid_to_canonical_table(
    table_id: str,
    page_no: int,
    raw_rows: List[List[str]],
    caption: Optional[str] = None,
    bbox: Optional[BBox] = None,
) -> Optional[CanonicalTable]:
    """Convert a cleaned 2D list of strings into a CanonicalTable with cell-level provenance."""
    cleaned = [
        [repair_scientific_notation(re.sub(r"\s+", " ", (c or "")).strip()) for c in row]
        for row in raw_rows
        if any((c or "").strip() for c in row)
    ]
    if len(cleaned) < 2:
        return None
    num_cols = max(len(r) for r in cleaned)
    if num_cols < 2:
        return None
    grid = [r + [""] * (num_cols - len(r)) for r in cleaned]
    headers = [h if h else f"Col {i + 1}" for i, h in enumerate(grid[0])]
    row_labels = [r[0] if r[0] else f"Row {i + 1}" for i, r in enumerate(grid)]

    cells: List[TableCell] = []
    for r_idx, row in enumerate(grid):
        for c_idx, val in enumerate(row):
            cells.append(
                TableCell(
                    row_idx=r_idx,
                    col_idx=c_idx,
                    row_label=row_labels[r_idx],
                    col_label=headers[c_idx],
                    text=val,
                    is_column_header=(r_idx == 0),
                    is_row_header=(c_idx == 0 and r_idx > 0),
                )
            )

    md_lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in grid[1:]:
        md_lines.append("| " + " | ".join(row) + " |")

    return CanonicalTable(
        table_id=table_id,
        page_no=page_no,
        caption=caption,
        bbox=bbox,
        headers=headers,
        row_labels=row_labels,
        rows=grid,
        cells=cells,
        markdown="\n".join(md_lines),
    )


def _extract_booktabs_tables(page) -> List[List[List[str]]]:
    """Extract LaTeX booktabs / horizontal-rule academic tables without mid-word column slicing."""
    pw = page.width
    h_rules = []
    for ln in (page.lines or []):
        if abs(ln["top"] - ln["bottom"]) < 3.0 and (ln["x1"] - ln["x0"]) > pw * 0.35:
            h_rules.append((ln["top"], ln["x0"], ln["x1"]))
    for r in (page.rects or []):
        if abs(r["top"] - r["bottom"]) < 3.0 and (r["x1"] - r["x0"]) > pw * 0.35:
            h_rules.append((r["top"], r["x0"], r["x1"]))
    if len(h_rules) < 2:
        return []

    h_rules.sort(key=lambda x: x[0])
    groups = [[h_rules[0]]]
    for rule in h_rules[1:]:
        prev = groups[-1][-1]
        if (rule[0] - prev[0]) < 220 and min(rule[2], prev[2]) > max(rule[1], prev[1]):
            groups[-1].append(rule)
        else:
            groups.append([rule])

    tables: List[List[List[str]]] = []
    for grp in groups:
        if len(grp) < 2:
            continue
        y0 = max(0.0, grp[0][0] - 2.0)
        y1 = min(float(page.height), grp[-1][0] + 2.0)
        x0 = max(0.0, min(g[1] for g in grp) - 4.0)
        x1 = min(float(page.width), max(g[2] for g in grp) + 4.0)
        if (y1 - y0) < 25.0:
            continue

        cropped = page.crop((x0, y0, x1, y1))
        words = cropped.extract_words(x_tolerance=1.5, y_tolerance=2.5, keep_blank_chars=False)
        if len(words) < 6:
            continue

        words.sort(key=lambda w: (round(w["top"] / 4.0), w["x0"]))
        rows_words = []
        for w in words:
            if not rows_words or abs(w["top"] - rows_words[-1][0]["top"]) > 4.5:
                rows_words.append([w])
            else:
                rows_words[-1].append(w)
        if len(rows_words) < 3:
            continue

        row_spans = []
        for rw in rows_words:
            rw.sort(key=lambda w: w["x0"])
            spans = []
            for w in rw:
                if spans and (w["x0"] - spans[-1]["x1"]) < 6.0:
                    spans[-1]["x1"] = max(spans[-1]["x1"], w["x1"])
                    spans[-1]["text"] += " " + w["text"]
                else:
                    spans.append({"x0": w["x0"], "x1": w["x1"], "text": w["text"]})
            row_spans.append(spans)

        width_int = int(x1 - x0) + 2
        cov = [0] * width_int
        for spans in row_spans[1:]:
            for sp in spans:
                a = max(0, int(sp["x0"] - x0))
                b = min(width_int - 1, int(sp["x1"] - x0))
                for k in range(a, b + 1):
                    cov[k] += 1

        col_bounds = []
        in_col = False
        c_start = 0
        for i, v in enumerate(cov):
            if v > 0 and not in_col:
                in_col = True
                c_start = i
            elif v == 0 and in_col:
                in_col = False
                if i - c_start >= 4:
                    col_bounds.append((x0 + c_start, x0 + i))
        if in_col:
            col_bounds.append((x0 + c_start, x0 + width_int))
        if len(col_bounds) < 2:
            continue

        grid: List[List[str]] = []
        for spans in row_spans:
            row = [""] * len(col_bounds)
            for sp in spans:
                mid = (sp["x0"] + sp["x1"]) / 2.0
                best_c = min(
                    range(len(col_bounds)),
                    key=lambda idx: abs((col_bounds[idx][0] + col_bounds[idx][1]) / 2.0 - mid),
                )
                row[best_c] = (row[best_c] + " " + sp["text"]).strip()
            grid.append(row)
        tables.append(grid)
    return tables


def _parse_document_lite(file_path: str, t0: float) -> CanonicalDocument:
    """Low-RAM (<120 MB) canonical parser using pdfplumber (PDF), BeautifulSoup (HTML), python-docx (DOCX)."""
    path = Path(file_path)
    ext = path.suffix.lower()
    tables_data: List[CanonicalTable] = []
    text_parts: List[str] = []
    num_pages = 1

    if ext == ".pdf":
        import pdfplumber

        with pdfplumber.open(str(path)) as pdf:
            num_pages = max(1, len(pdf.pages))
            for p_idx, page in enumerate(pdf.pages, 1):
                page_txt = page.extract_text(x_tolerance=1.5) or ""
                if page_txt.strip():
                    text_parts.append(f"## Page {p_idx}\n{page_txt.strip()}")

                # Prefer strict gridded tables first; fall back to booktabs horizontal-rule geometry
                extracted_tables = page.extract_tables(
                    {"vertical_strategy": "lines", "horizontal_strategy": "lines"}
                ) or []
                if not extracted_tables:
                    extracted_tables = _extract_booktabs_tables(page)

                for raw_tbl in extracted_tables:
                    if not raw_tbl:
                        continue
                    ct = _grid_to_canonical_table(
                        table_id=f"Table {len(tables_data) + 1}",
                        page_no=p_idx,
                        raw_rows=[[c or "" for c in row] for row in raw_tbl],
                    )
                    if ct is not None:
                        tables_data.append(ct)

    elif ext in (".html", ".htm"):
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="ignore"), "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        for tbl in soup.find_all("table"):
            cap_tag = tbl.find("caption")
            cap_text = cap_tag.get_text(" ", strip=True) if cap_tag else None
            raw_rows = [
                [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                for tr in tbl.find_all("tr")
            ]
            ct = _grid_to_canonical_table(
                table_id=f"Table {len(tables_data) + 1}",
                page_no=1,
                raw_rows=raw_rows,
                caption=cap_text,
            )
            if ct is not None:
                tables_data.append(ct)

        for elem in soup.find_all(["h1", "h2", "h3", "h4", "p"]):
            if elem.find_parent("table") is not None:
                continue
            txt = elem.get_text(" ", strip=True)
            if not txt:
                continue
            if elem.name.startswith("h"):
                text_parts.append(f"## {txt}")
            else:
                text_parts.append(txt)

    elif ext == ".docx":
        from docx import Document as DocxDocument

        d = DocxDocument(str(path))
        for para in d.paragraphs:
            txt = para.text.strip()
            if not txt:
                continue
            style_name = (para.style.name or "").lower() if para.style else ""
            if "heading" in style_name or "title" in style_name:
                text_parts.append(f"## {txt}")
            else:
                text_parts.append(txt)
        for tbl in d.tables:
            raw_rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
            ct = _grid_to_canonical_table(
                table_id=f"Table {len(tables_data) + 1}",
                page_no=1,
                raw_rows=raw_rows,
            )
            if ct is not None:
                tables_data.append(ct)

    full_markdown = repair_scientific_notation("\n\n".join(text_parts))
    sections = _split_into_sections(full_markdown)
    narrative_text = build_prioritized_narrative(sections)

    return CanonicalDocument(
        parse_time_sec=round(time.time() - t0, 2),
        num_pages=num_pages,
        num_tables=len(tables_data),
        tables=tables_data,
        sections=sections,
        narrative_text=narrative_text,
    )


def get_active_parser_backend() -> str:
    """Return 'lite' on Render Free / low-RAM or when Docling is unavailable, else 'docling'."""
    mode = os.getenv("PARSER_BACKEND", "auto").strip().lower()
    if mode in ("lite", "docling"):
        return mode
    if os.getenv("RENDER", "").strip().lower() == "true":
        return "lite"
    try:
        import importlib.util

        if importlib.util.find_spec("docling") is None:
            return "lite"
    except Exception:
        return "lite"
    return "docling"


def parse_document_canonical(file_path: str, backend_override: Optional[str] = None) -> CanonicalDocument:
    """Parse PDF/DOCX/HTML into a CanonicalDocument with cell-level provenance."""
    t0 = time.time()
    backend = backend_override or get_active_parser_backend()
    file_hash = f"{backend}:{_file_sha256(file_path)}"
    with _parse_cache_lock:
        cached = _parse_cache.get(file_hash)
        if cached is not None:
            _parse_cache.move_to_end(file_hash)
            logger.info("Using cached CanonicalDocument (%s) for sha256=%s", backend, file_hash[:18])
            return cached.model_copy(update={"parse_time_sec": round(time.time() - t0, 3)})

    if backend == "lite":
        logger.info("Parsing %s with low-RAM lite backend (pdfplumber/BS4/python-docx)...", Path(file_path).name)
        canonical_doc = _parse_document_lite(file_path, t0)
        with _parse_cache_lock:
            _parse_cache[file_hash] = canonical_doc
            _parse_cache.move_to_end(file_hash)
            while len(_parse_cache) > _MAX_PARSE_CACHE:
                _parse_cache.popitem(last=False)
        return canonical_doc

    converter = get_converter()
    result = converter.convert(file_path)
    doc = result.document

    num_pages = 1
    try:
        if getattr(doc, "pages", None):
            num_pages = max(1, len(doc.pages))
    except Exception:
        num_pages = 1

    tables_data: List[CanonicalTable] = []
    for idx, table in enumerate(getattr(doc, "tables", [])):
        table_id = f"Table {idx + 1}"
        page_no = 1
        bbox = None
        prov = getattr(table, "prov", None)
        if prov:
            page_no = int(getattr(prov[0], "page_no", 1) or 1)
            bbox = _extract_bbox(getattr(prov[0], "bbox", None))

        caption = None
        try:
            cap_fn = getattr(table, "caption_text", None)
            if callable(cap_fn):
                cap = cap_fn(doc)
                if cap and cap.strip():
                    caption = cap.strip()
        except Exception:
            caption = None

        try:
            md_table = table.export_to_markdown(doc=doc)
        except Exception:
            try:
                md_table = table.export_to_markdown()
            except Exception:
                md_table = ""
        md_table = repair_scientific_notation(md_table)

        headers, row_labels, rows, cells = _extract_table_grid(table, doc, md_table)

        tables_data.append(
            CanonicalTable(
                table_id=table_id,
                page_no=page_no,
                caption=caption,
                bbox=bbox,
                headers=headers,
                row_labels=row_labels,
                rows=rows,
                cells=cells,
                markdown=md_table,
            )
        )

    full_markdown = repair_scientific_notation(doc.export_to_markdown())
    sections = _split_into_sections(full_markdown)
    narrative_text = build_prioritized_narrative(sections)

    canonical_doc = CanonicalDocument(
        parse_time_sec=round(time.time() - t0, 2),
        num_pages=num_pages,
        num_tables=len(tables_data),
        tables=tables_data,
        sections=sections,
        narrative_text=narrative_text,
    )
    with _parse_cache_lock:
        _parse_cache[file_hash] = canonical_doc
        _parse_cache.move_to_end(file_hash)
        while len(_parse_cache) > _MAX_PARSE_CACHE:
            _parse_cache.popitem(last=False)
    return canonical_doc
