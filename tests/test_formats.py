"""Multi-format parsing & guardrail parity tests (HTML and DOCX smoke fixtures).

Note: Synthetic fixtures in `sample test/` are used strictly for format regression testing
and are NEVER included in the Stage 4 Main Holdout benchmark.
"""

from pathlib import Path

import pytest

from guardrails import check_parsed_document_guardrails
from parser import parse_document_canonical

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
