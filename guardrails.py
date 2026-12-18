"""Guardrails and Document Gatekeeper for VeriClaim PoC (Web & Extension)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Optional

from schemas import CanonicalDocument

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB PoC limit
MAX_PDF_PAGES = 50  # 50 pages PoC limit
MIN_EXTRACTED_TEXT_CHARS = 300  # Minimum readable text threshold
URL_FETCH_TIMEOUT_SEC = 15.0  # Network fetch timeout

RESEARCH_SIGNALS = (
    "abstract",
    "introduction",
    "related work",
    "methodology",
    "method",
    "experiment",
    "experiments",
    "results",
    "evaluation",
    "discussion",
    "conclusion",
    "references",
    "ablation",
    "benchmark",
    "dataset",
    "baseline",
    "accuracy",
    "precision",
    "recall",
    "f1",
    "bleu",
    "table 1",
    "figure 1",
    "et al.",
    "arxiv",
    "doi",
    "p-value",
    "statistical",
    "hypothesis",
    "tổng quan",
    "phương pháp",
    "thực nghiệm",
    "kết quả",
    "tài liệu tham khảo",
)

NON_RESEARCH_SIGNALS = (
    "invoice",
    "bill to",
    "ship to",
    "subtotal",
    "total due",
    "tax invoice",
    "hóa đơn",
    "bảng giá",
    "báo giá",
    "price list",
    "thời khóa biểu",
    "timetable",
    "class schedule",
    "curriculum vitae",
    "work experience",
    "education background",
    "kinh nghiệm làm việc",
    "sơ yếu lý lịch",
    "receipt",
    "payment terms",
    "bank account",
)


class GuardrailError(Exception):
    """Structured guardrail rejection with machine-readable error_code."""

    def __init__(
        self,
        error_code: str,
        message: str,
        status_code: int = 422,
        can_override: bool = False,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code
        self.can_override = can_override
        self.details = details or {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "error_code": self.error_code,
            "message": self.message,
            "can_override": self.can_override,
            "details": self.details,
        }


def precheck_uploaded_file(file_path: Path, ext: str) -> None:
    """Fast pre-check before invoking Docling: magic bytes, PDF password protection, and page limit."""
    size = file_path.stat().st_size
    if size == 0:
        raise GuardrailError(
            error_code="CORRUPT_FILE",
            message="The uploaded file is empty (0 bytes).",
            status_code=400,
        )
    if size > MAX_UPLOAD_BYTES:
        mb = round(size / (1024 * 1024), 1)
        raise GuardrailError(
            error_code="DOCUMENT_TOO_LARGE",
            message=f"File size ({mb} MB) exceeds the 20 MB PoC limit.",
            status_code=413,
            details={"size_mb": mb, "limit_mb": 20},
        )

    header = file_path.read_bytes()[:16]

    if ext == ".docx":
        if not header.startswith(b"PK\x03\x04"):
            raise GuardrailError(
                error_code="CORRUPT_FILE",
                message="The DOCX file is corrupted or not a valid OpenXML archive.",
                status_code=400,
            )
        return

    if ext in (".html", ".htm"):
        return

    if ext == ".pdf":
        if b"%PDF-" not in header:
            raise GuardrailError(
                error_code="CORRUPT_FILE",
                message="The PDF file is corrupted or not a valid PDF document.",
                status_code=400,
            )
        import pypdfium2 as pdfium

        pdf = None
        try:
            pdf = pdfium.PdfDocument(str(file_path))
            num_pages = len(pdf)
        except Exception as exc:
            err_lower = str(exc).lower()
            if "password" in err_lower or "encrypt" in err_lower or "incorrect password" in err_lower:
                raise GuardrailError(
                    error_code="PASSWORD_PROTECTED_PDF",
                    message="This PDF is password-protected. Please remove the password before uploading.",
                    status_code=400,
                ) from exc
            raise GuardrailError(
                error_code="CORRUPT_FILE",
                message="Unable to open the PDF file (it may be corrupted or encrypted).",
                status_code=400,
            ) from exc
        finally:
            if pdf is not None:
                try:
                    pdf.close()
                except Exception:
                    pass

        if num_pages > MAX_PDF_PAGES:
            raise GuardrailError(
                error_code="DOCUMENT_TOO_LARGE",
                message=f"Document has {num_pages} pages, exceeding the maximum {MAX_PDF_PAGES}-page PoC limit.",
                status_code=413,
                details={"num_pages": num_pages, "max_pages": MAX_PDF_PAGES},
            )


def assess_research_document(doc: CanonicalDocument) -> tuple[bool, Dict[str, Any]]:
    """Lightweight heuristic Document Gatekeeper to detect non-research documents (invoices, CVs, etc.)."""
    sample_text = (doc.narrative_text or "")[:12000].lower()
    headings_text = " ".join(s.heading.lower() for s in doc.sections)
    combined = f"{headings_text}\n{sample_text}"

    research_hits = [kw for kw in RESEARCH_SIGNALS if re.search(rf"\b{re.escape(kw)}\b", combined)]
    non_research_hits = [kw for kw in NON_RESEARCH_SIGNALS if re.search(rf"\b{re.escape(kw)}\b", combined)]

    is_research = True
    # Reject as non-research if strong non-research cues dominate or zero/minimal research structure
    if len(non_research_hits) >= 2 and len(research_hits) < 4:
        is_research = False
    elif len(non_research_hits) >= 1 and len(research_hits) <= 1:
        is_research = False
    elif len(research_hits) == 0:
        is_research = False

    return is_research, {
        "research_signals": research_hits[:8],
        "non_research_signals": non_research_hits[:8],
    }


def check_parsed_document_guardrails(
    doc: CanonicalDocument,
    force: bool = False,
    has_custom_claims: bool = False,
) -> None:
    """Run post-Docling guardrails BEFORE calling the LLM."""
    # A4: Too little readable text (blurry scan / image-only PDF)
    plain_text = re.sub(r"\s+", " ", (doc.narrative_text or "")).strip()
    if len(plain_text) < MIN_EXTRACTED_TEXT_CHARS:
        raise GuardrailError(
            error_code="LOW_TEXT_QUALITY",
            message=(
                f"Insufficient readable text extracted ({len(plain_text)} chars; minimum {MIN_EXTRACTED_TEXT_CHARS}). "
                "Please use the original digital PDF or a higher-resolution scan."
            ),
            status_code=422,
            can_override=False,
            details={"extracted_chars": len(plain_text), "min_chars": MIN_EXTRACTED_TEXT_CHARS},
        )

    # A2: No quantitative tables extracted
    if doc.num_tables == 0:
        raise GuardrailError(
            error_code="NO_TABLES_FOUND",
            message="No quantitative tables were found in this document for claim verification.",
            status_code=422,
            can_override=False,
            details={"num_tables": 0},
        )

    # A3: Document Gatekeeper (can be overridden by user with force=True)
    if not force and not has_custom_claims:
        is_research, info = assess_research_document(doc)
        if not is_research:
            raise GuardrailError(
                error_code="NON_RESEARCH_DOCUMENT",
                message=(
                    "This document does not appear to be a scientific paper or technical report "
                    "(e.g., invoice, price list, timetable, or CV). "
                    "Click 'Proceed with Audit Anyway' if you want to verify an internal report."
                ),
                status_code=422,
                can_override=True,
                details=info,
            )
