"""API, security, and guardrail tests for VeriClaim FastAPI app."""

import pytest
from fastapi.testclient import TestClient

from app import _normalize_paper_url, _sanitize_filename, app
from guardrails import GuardrailError, check_parsed_document_guardrails
from schemas import CanonicalDocument, CanonicalTable, DocumentSection

client = TestClient(app)


def test_health_endpoint_does_not_leak_secret():
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert "llm_configured" in body
    assert "api_key" not in res.text.lower()
    assert "aiza" not in res.text.lower()


def test_home_serves_html():
    res = client.get("/")
    assert res.status_code == 200
    assert "VeriClaim" in res.text


def test_rejects_unsupported_extension():
    res = client.post(
        "/api/audit",
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert res.status_code == 415
    assert res.json()["error_code"] == "UNSUPPORTED_FORMAT"


def test_rejects_corrupt_pdf():
    res = client.post(
        "/api/audit",
        files={"file": ("broken.pdf", b"NOT_A_REAL_PDF_FILE", "application/pdf")},
    )
    assert res.status_code == 400
    assert res.json()["error_code"] == "CORRUPT_FILE"


def test_sanitize_filename_blocks_path_traversal():
    assert _sanitize_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert _sanitize_filename("..\\..\\secret\\paper (v1).pdf") == "paper_v1_.pdf"


def test_audit_url_blocks_ssrf_and_normalizes_academic_urls():
    res = client.post("/api/audit-url", json={"url": "http://127.0.0.1:8000/api/health"})
    assert res.status_code == 400
    assert res.json()["error_code"] == "SSRF_BLOCKED"

    assert _normalize_paper_url("https://arxiv.org/abs/1706.03762") == "https://arxiv.org/pdf/1706.03762.pdf"
    assert _normalize_paper_url("https://arxiv.org/pdf/1706.03762") == "https://arxiv.org/pdf/1706.03762.pdf"
    assert _normalize_paper_url("https://openreview.net/forum?id=abc123") == "https://openreview.net/pdf?id=abc123"


def test_guardrail_low_text_quality():
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=1, num_tables=1, narrative_text="Too short.")
    with pytest.raises(GuardrailError) as exc_info:
        check_parsed_document_guardrails(doc)
    assert exc_info.value.error_code == "LOW_TEXT_QUALITY"


def test_guardrail_no_tables_found():
    doc = CanonicalDocument(
        parse_time_sec=0.1,
        num_pages=2,
        num_tables=0,
        narrative_text="Abstract. Introduction. Experiments and results. " * 20,
    )
    with pytest.raises(GuardrailError) as exc_info:
        check_parsed_document_guardrails(doc)
    assert exc_info.value.error_code == "NO_TABLES_FOUND"


def test_guardrail_non_research_document_and_force_override():
    invoice_doc = CanonicalDocument(
        parse_time_sec=0.1,
        num_pages=1,
        num_tables=1,
        tables=[CanonicalTable(table_id="Table 1", page_no=1, markdown="| Item | Price |\n|---|---|\n| Coffee | $5 |")],
        sections=[DocumentSection(heading="Tax Invoice", text="Bill To: Acme Corp")],
        narrative_text="Tax Invoice. Bill To: Acme Corp. Payment Terms: Net 30. Subtotal: $500. Total Due: $550. " * 8,
    )
    with pytest.raises(GuardrailError) as exc_info:
        check_parsed_document_guardrails(invoice_doc, force=False)
    assert exc_info.value.error_code == "NON_RESEARCH_DOCUMENT"
    assert exc_info.value.can_override is True

    # With force=True, user override is allowed
    check_parsed_document_guardrails(invoice_doc, force=True)


def test_audit_stream_emits_ndjson_guardrail_error():
    import json

    res = client.post(
        "/api/audit-stream",
        files={"file": ("broken.pdf", b"NOT_A_REAL_PDF", "application/pdf")},
    )
    assert res.status_code == 200
    events = [json.loads(line) for line in res.text.splitlines() if line.strip()]
    assert any(e["type"] == "progress" for e in events)
    err_events = [e for e in events if e["type"] == "error"]
    assert len(err_events) == 1
    assert err_events[0]["error"]["error_code"] == "CORRUPT_FILE"


def test_cleanup_endpoint_deletes_uploaded_file_safely():
    from config import UPLOAD_DIR

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    tmp = UPLOAD_DIR / "test_privacy_cleanup.pdf"
    tmp.write_bytes(b"%PDF-1.4\n")
    assert tmp.is_file()

    res = client.delete("/api/cleanup", params={"file": "/uploads/test_privacy_cleanup.pdf"})
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "deleted": 1}
    assert not tmp.exists()

    # Path traversal attempt must never delete outside uploads/
    res_trav = client.delete("/api/cleanup", params={"file": "../../gemini_key.txt"})
    assert res_trav.status_code == 200
    assert res_trav.json()["deleted"] == 0
