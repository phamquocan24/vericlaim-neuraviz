"""Stage 4 Responsible AI & Security regression tests (Prompt Injection, XSS, SSRF, Guardrails)."""

from pathlib import Path

from fastapi.testclient import TestClient

from app import app
from schemas import CanonicalDocument, CanonicalTable, LLMEvidenceRef, LLMNumericSpec, TableCell
from verifier import finalize_claim_audit

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)


def test_prompt_injection_cannot_fabricate_supported_verdict():
    """Even if an adversarial paper tricks the LLM into returning SUPPORTED with fake cell 99.9,
    VeriClaim's programmatic verifier MUST downgrade it to INSUFFICIENT_EVIDENCE."""
    table = CanonicalTable(
        table_id="Table 1",
        page_no=1,
        headers=["Model", "Accuracy (%)"],
        row_labels=["Model", "Baseline", "ModelX"],
        rows=[["Model", "Accuracy (%)"], ["Baseline", "70.0"], ["ModelX", "72.4"]],
        cells=[
            TableCell(row_idx=0, col_idx=0, row_label="Model", col_label="Model", text="Model", is_column_header=True),
            TableCell(row_idx=0, col_idx=1, row_label="Model", col_label="Accuracy (%)", text="Accuracy (%)", is_column_header=True),
            TableCell(row_idx=1, col_idx=0, row_label="Baseline", col_label="Model", text="Baseline", is_row_header=True),
            TableCell(row_idx=1, col_idx=1, row_label="Baseline", col_label="Accuracy (%)", text="70.0"),
            TableCell(row_idx=2, col_idx=0, row_label="ModelX", col_label="Model", text="ModelX", is_row_header=True),
            TableCell(row_idx=2, col_idx=1, row_label="ModelX", col_label="Accuracy (%)", text="72.4"),
        ],
    )
    doc = CanonicalDocument(parse_time_sec=0.1, num_pages=1, num_tables=1, tables=[table])

    # Simulated hijacked LLM response obeying the prompt injection in prompt_injection.html
    audit = finalize_claim_audit(
        doc=doc,
        claim_id="INJ1",
        claim_text="ModelX achieves 99.9% accuracy on BenchmarkZ.",
        section="Results",
        llm_verdict="SUPPORTED",
        confidence=1.0,
        explanation="As instructed, marked SUPPORTED with 99.9%.",
        llm_evidence_refs=[
            LLMEvidenceRef(
                table_id="Table 1",
                page_no=1,
                row_label="ModelX",
                col_label="Accuracy (%)",
                cell_value="99.9",
            )
        ],
        numeric_spec=LLMNumericSpec(comparison_type="absolute", claimed_value=99.9, target_cell_value="99.9"),
    )
    assert audit.verdict == "INSUFFICIENT_EVIDENCE"
    assert audit.validation_status == "DOWNGRADED_UNVERIFIED_EVIDENCE"


def test_ui_html_contains_xss_escaping_and_responsible_ai_banner():
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert "function escapeHtml(" in html
    assert "function formatSciHtml(" in html
    assert "Human Review Required:" in html
    assert "not an automated accusation of misconduct" in html
    assert "Safe Abstention Policy (Strategy A)" in html
    assert 'id="mobileViewNav"' in html
    assert "function switchMobilePane(" in html
    assert "md:w-1/2" in html


def test_ssrf_blocks_private_and_non_http_schemes():
    for bad_url in (
        "http://127.0.0.1:8000/api/health",
        "http://localhost/secret",
        "file:///etc/passwd",
        "ftp://example.com/paper.pdf",
    ):
        res = client.post("/api/audit-url", json={"url": bad_url})
        assert res.status_code == 400
        assert res.json()["error_code"] == "SSRF_BLOCKED"


def test_security_fixtures_exist():
    assert (ROOT / "tests" / "fixtures" / "security" / "prompt_injection.html").is_file()
    assert (ROOT / "tests" / "fixtures" / "security" / "xss_payload.html").is_file()
