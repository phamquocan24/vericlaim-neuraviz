"""Multi-format parsing & guardrail parity tests (HTML and DOCX smoke fixtures).

Note: Synthetic fixtures in `sample test/` are used strictly for format regression testing
and are NEVER included in the Stage 4 Main Holdout benchmark.
"""

import importlib.util
from pathlib import Path

import pytest

from guardrails import check_parsed_document_guardrails
from parser import parse_document_canonical
from schemas import CanonicalTable, TableCell

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "sample test"


@pytest.mark.parametrize(
    "filename,min_tables",
    [
        ("FinLayout_VLM_ArXiv_HTML5_Test.html", 1),
        ("SparseTab_LLM_Test_Paper.docx", 1),
    ],
)
def test_multiformat_canonical_parsing_and_gatekeeper(filename: str, min_tables: int):
    fpath = SAMPLE_DIR / filename
    if not fpath.is_file():
        pytest.skip(f"Optional sample fixture not present: {fpath}")

    doc = parse_document_canonical(str(fpath))
    assert doc.num_tables >= min_tables
    assert len(doc.narrative_text) >= 300
    assert all(len(t.cells) > 0 for t in doc.tables)
    # Must pass Document Gatekeeper as research/technical documents
    check_parsed_document_guardrails(doc, force=False)


@pytest.mark.parametrize(
    "rel_path,min_tables",
    [
        ("tests/fixtures/attention_1706_03762.pdf", 2),
        ("sample test/FinLayout_VLM_ArXiv_HTML5_Test.html", 1),
        ("sample test/SparseTab_LLM_Test_Paper.docx", 1),
    ],
)
def test_lite_parser_backend_for_render_free(rel_path: str, min_tables: int):
    """Verify low-RAM lite parser (Render Free 512 MB) extracts canonical tables across PDF/HTML/DOCX."""
    fpath = ROOT / rel_path
    if not fpath.is_file():
        pytest.skip(f"Fixture not present: {fpath}")

    doc = parse_document_canonical(str(fpath), backend_override="lite")
    assert doc.num_tables >= min_tables
    assert len(doc.narrative_text) >= 300
    assert all(len(t.cells) > 0 for t in doc.tables)
    if rel_path.endswith("attention_1706_03762.pdf"):
        # Verify Table 2 key cells (28.4 and 41.8) are cleanly preserved by booktabs extractor
        all_cell_texts = {c.text for t in doc.tables for c in t.cells}
        assert "28.4" in all_cell_texts
        assert "41.8" in all_cell_texts
    check_parsed_document_guardrails(doc, force=False)


def _make_canonical_table(rows: list[list[str]], table_id: str = "Table 1") -> CanonicalTable:
    headers = rows[0] if rows else []
    cells = [
        TableCell(
            row_idx=r_i,
            col_idx=c_i,
            row_label=row[0] if row else "",
            col_label=headers[c_i] if c_i < len(headers) else "",
            text=text,
            is_column_header=(r_i == 0),
            is_row_header=(c_i == 0 and r_i > 0),
        )
        for r_i, row in enumerate(rows)
        for c_i, text in enumerate(row)
    ]
    return CanonicalTable(
        table_id=table_id,
        page_no=1,
        headers=headers,
        row_labels=[r[0] if r else "" for r in rows],
        rows=rows,
        cells=cells,
        markdown="\n".join("| " + " | ".join(r) + " |" for r in rows),
    )


def test_latxml_equation_table_stripping_synthetic(tmp_path: Path):
    html_content = """<!DOCTYPE html>
<html>
<body>
  <h1>Direct Preference Optimization Experiments</h1>
  <p>We evaluate our policy optimization method against strong preference baselines across standard summarization and dialogue benchmarks. All models are trained with identical batch sizes and learning-rate schedules to isolate objective gains cleanly across datasets.</p>
  <table class="ltx_equation ltx_eqn_table">
    <tr><td>\\displaystyle L_{DPO} = -\\mathbb{E}[\\log \\sigma(\\beta \\log \\frac{\\pi_\\theta}{\\pi_{ref}})]</td><td>(1)</td></tr>
  </table>
  <table class="ltx_equationgroup">
    <tr><td>\\mathcal{L} = \\sum_i x_i</td><td>(2)</td></tr>
  </table>
  <table class="ltx_tabular">
    <caption>Win rates (%) against SFT baseline</caption>
    <tr><th>Method</th><th>TL;DR Win Rate (%)</th><th>Anthropic HH (%)</th></tr>
    <tr><td>SFT Baseline</td><td>50.0</td><td>50.0</td></tr>
    <tr><td>DPO (Ours)</td><td>61.4</td><td>58.7</td></tr>
  </table>
</body>
</html>"""
    html_path = tmp_path / "latxml_synth.html"
    html_path.write_text(html_content, encoding="utf-8")

    doc = parse_document_canonical(str(html_path), backend_override="lite")
    assert doc.num_tables == 1
    assert doc.tables[0].table_id == "Table 1"
    cell_texts = {c.text for c in doc.tables[0].cells}
    assert "61.4" in cell_texts
    assert "(1)" not in cell_texts
    assert not any("\\displaystyle" in c for c in cell_texts)


def test_latxml_equation_table_stripping_dpo_html():
    from parser import is_quantitative_table

    dpo_path = ROOT / "benchmark" / "papers" / "dpo_2305_18290.html"
    if not dpo_path.is_file():
        pytest.skip(f"Optional benchmark paper not present: {dpo_path}")

    doc = parse_document_canonical(str(dpo_path), backend_override="lite")
    assert doc.num_tables >= 1
    for idx, tbl in enumerate(doc.tables, 1):
        assert tbl.table_id == f"Table {idx}"
        assert is_quantitative_table(tbl) is True
        joined = " ".join(c.text for c in tbl.cells)
        assert "\\displaystyle" not in joined


@pytest.mark.parametrize(
    "rows,expected",
    [
        ([["a = b + c", "(1)"]], False),
        ([["\\displaystyle \\mathcal{L}", "\\frac{1}{2}"], ["\\sum_i x_i", "\\mathbb{R}"]], False),
        ([["Section", "Description"], ["Intro", "Background overview"], ["Method", "Qualitative outline"]], False),
        ([["Model", "BLEU", "F1"], ["Base", "26.36", "85.1"], ["Big", "28.4", "88.9"]], True),
        ([["Layer Type", "Complexity", "Seq Ops"], ["Self-Attention", "O(n^2 * d)", "O(1)"], ["Recurrent", "O(n * d^2)", "O(n)"]], True),
    ],
)
def test_is_quantitative_table_filters_equations_and_sparse_tables(rows: list[list[str]], expected: bool):
    from parser import is_quantitative_table

    tbl = _make_canonical_table(rows)
    assert is_quantitative_table(tbl) is expected


def test_precomputed_canonical_render_parity_and_cache_isolation(monkeypatch):
    att_pdf = ROOT / "benchmark" / "papers" / "attention_1706_03762.pdf"
    precomp_idx = ROOT / "precomputed_canonical" / "index.json"
    if not att_pdf.is_file() or not precomp_idx.is_file():
        pytest.skip("Precomputed canonical index or benchmark Attention PDF not present")

    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("PARSER_BACKEND", raising=False)

    doc_pre = parse_document_canonical(str(att_pdf))
    assert doc_pre.num_tables == 4
    assert len(doc_pre.tables) == 4
    table2 = next(t for t in doc_pre.tables if t.table_id == "Table 2")
    assert table2.rows[11][2] == "41.8"
    table4 = next(t for t in doc_pre.tables if t.table_id == "Table 4")
    assert any("92.7" in cell for row in table4.rows for cell in row)

    # Explicit backend_override="lite" must bypass precomputed_canonical and remain cache-isolated
    doc_lite = parse_document_canonical(str(att_pdf), backend_override="lite")
    assert doc_lite.num_tables >= 2

    doc_pre_after = parse_document_canonical(str(att_pdf))
    assert doc_pre_after.num_tables == 4
    assert next(t for t in doc_pre_after.tables if t.table_id == "Table 2").rows[11][2] == "41.8"


def test_docling_vs_lite_fixture_parity():
    if importlib.util.find_spec("docling") is None:
        pytest.skip("docling not installed")

    att_pdf = ROOT / "tests" / "fixtures" / "attention_1706_03762.pdf"
    if not att_pdf.is_file():
        pytest.skip(f"Fixture not present: {att_pdf}")

    doc_docling = parse_document_canonical(str(att_pdf), backend_override="docling")
    doc_lite = parse_document_canonical(str(att_pdf), backend_override="lite")

    for doc in (doc_docling, doc_lite):
        assert doc.num_tables >= 2
        cell_texts = {c.text for t in doc.tables for c in t.cells}
        assert "28.4" in cell_texts
        assert "41.8" in cell_texts
        check_parsed_document_guardrails(doc, force=False)
