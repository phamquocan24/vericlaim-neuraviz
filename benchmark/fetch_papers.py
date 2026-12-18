"""Download open-access benchmark papers from dataset_manifest.json (with disclosed HTML->DOCX conversion)."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import httpx
from bs4 import BeautifulSoup
from docx import Document as DocxDocument

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = ROOT / "benchmark" / "dataset_manifest.json"
DEFAULT_OUT_DIR = ROOT / "benchmark" / "papers"


def html_to_docx(html_text: str, out_path: Path) -> None:
    """Convert an open-access HTML paper (headings, paragraphs, tables) cleanly to DOCX."""
    soup = BeautifulSoup(html_text, "html.parser")
    article = soup.find("article") or soup.find("main") or soup.body or soup
    doc = DocxDocument()

    for elem in article.find_all(["h1", "h2", "h3", "p", "table"], recursive=True):
        if elem.find_parent("table") is not None and elem.name != "table":
            continue
        if elem.name == "h1":
            doc.add_heading(elem.get_text(" ", strip=True), level=1)
        elif elem.name == "h2":
            doc.add_heading(elem.get_text(" ", strip=True), level=2)
        elif elem.name == "h3":
            doc.add_heading(elem.get_text(" ", strip=True), level=3)
        elif elem.name == "p":
            txt = elem.get_text(" ", strip=True)
            if txt:
                doc.add_paragraph(txt)
        elif elem.name == "table":
            rows = elem.find_all("tr")
            if not rows:
                continue
            grid = [[c.get_text(" ", strip=True) for c in r.find_all(["th", "td"])] for r in rows]
            max_cols = max((len(r) for r in grid), default=0)
            if max_cols == 0:
                continue
            t = doc.add_table(rows=len(grid), cols=max_cols)
            for r_i, row in enumerate(grid):
                for c_i, val in enumerate(row):
                    t.cell(r_i, c_i).text = val

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))


def fetch_all(manifest_path: Path, out_dir: Path, limit: int | None = None) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    papers = manifest.get("papers", [])
    if limit:
        papers = papers[:limit]

    # Reuse already-downloaded attention fixture if present
    local_attn = ROOT / "tests" / "fixtures" / "attention_1706_03762.pdf"

    with httpx.Client(follow_redirects=True, timeout=60.0, headers={"User-Agent": "VeriClaim-Benchmark/1.0"}) as client:
        for p in papers:
            dest = out_dir / p["filename"]
            if dest.is_file() and dest.stat().st_size > 1024:
                print(f"[SKIP] Already exists: {dest.name}")
                continue
            if p["filename"] == "attention_1706_03762.pdf" and local_attn.is_file():
                shutil.copy2(local_attn, dest)
                print(f"[COPY] Reused local fixture -> {dest.name}")
                continue

            url = p["source_url"]
            fmt = p["format"]
            print(f"[FETCH] {p['document_id']} ({fmt}) <- {url}")
            try:
                resp = client.get(url)
                resp.raise_for_status()
                if fmt == "docx" and "html" in (resp.headers.get("content-type") or "").lower():
                    html_to_docx(resp.text, dest)
                    print(f"  [CONVERTED HTML->DOCX] {dest.name} ({dest.stat().st_size} bytes)")
                else:
                    dest.write_bytes(resp.content)
                    print(f"  [SAVED] {dest.name} ({dest.stat().st_size} bytes)")
            except Exception as exc:
                print(f"  [ERROR] Failed to fetch {p['document_id']}: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch open-access papers listed in dataset_manifest.json")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument("--limit", type=int, default=None, help="Optional cap on number of papers to fetch")
    args = parser.parse_args()
    fetch_all(Path(args.manifest), Path(args.out_dir), limit=args.limit)


if __name__ == "__main__":
    main()
