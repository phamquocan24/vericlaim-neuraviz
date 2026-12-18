"""FastAPI backend for VeriClaim PoC."""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import queue
import re
import shutil
import socket
import threading
import uuid
from pathlib import Path
from typing import Optional
from urllib.parse import quote, urlparse

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from config import DEFAULT_GEMINI_MODEL, STATIC_DIR, UPLOAD_DIR, get_gemini_api_key
from guardrails import (
    MAX_UPLOAD_BYTES,
    URL_FETCH_TIMEOUT_SEC,
    GuardrailError,
    precheck_uploaded_file,
)
from parser import get_active_parser_backend
from pipeline import run_audit

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("vericlaim.app")

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".html", ".htm"}

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="VeriClaim PoC", version="0.3.0")


def _guardrail_response(err: GuardrailError) -> JSONResponse:
    return JSONResponse(status_code=err.status_code, content=err.to_dict())

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")


def _sanitize_filename(raw_name: str) -> str:
    """Strip path traversal components and unsafe characters from uploaded filenames."""
    base = Path(raw_name or "document.pdf").name
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return safe or "document.pdf"


@app.get("/")
def serve_home():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.ico")
def favicon():
    icon_path = STATIC_DIR / "favicon.png"
    if icon_path.is_file():
        return FileResponse(icon_path, media_type="image/png")
    return Response(status_code=204)


class AuditUrlRequest(BaseModel):
    url: str
    custom_claims: Optional[str] = None
    force: bool = False
    mode: str = "quick"


PAYWALL_URL_CUES = (
    "login",
    "signin",
    "sign-in",
    "authenticate",
    "paywall",
    "subscribe",
    "shibboleth",
    "wayf",
    "oauth",
)


def _validate_public_host(hostname: Optional[str]) -> None:
    """SSRF protection: reject private, loopback, link-local, and reserved IPs."""
    if not hostname:
        raise GuardrailError(
            error_code="SSRF_BLOCKED",
            message="Invalid URL.",
            status_code=400,
        )
    try:
        infos = socket.getaddrinfo(hostname, None)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                raise GuardrailError(
                    error_code="SSRF_BLOCKED",
                    message="Blocked access to private/localhost IP address for security (SSRF protection).",
                    status_code=400,
                )
    except GuardrailError:
        raise
    except Exception as exc:
        raise GuardrailError(
            error_code="FETCH_FAILED",
            message="Could not resolve the hostname of the provided URL.",
            status_code=400,
        ) from exc


def _normalize_paper_url(raw_url: str) -> str:
    """Auto-resolve academic abstract URLs to PDF URLs and validate against SSRF."""
    url = raw_url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise GuardrailError(
            error_code="SSRF_BLOCKED",
            message="Only http:// and https:// URLs are supported.",
            status_code=400,
        )

    _validate_public_host(parsed.hostname)

    # Auto-resolve arXiv abstract/html -> PDF
    arxiv_abs = re.match(r"^https?://(?:www\.)?arxiv\.org/(?:abs|html)/([^/?#]+)", url)
    if arxiv_abs:
        paper_id = arxiv_abs.group(1).removesuffix(".pdf")
        return f"https://arxiv.org/pdf/{paper_id}.pdf"
    arxiv_pdf = re.match(r"^https?://(?:www\.)?arxiv\.org/pdf/([^/?#]+)", url)
    if arxiv_pdf and not url.endswith(".pdf"):
        return f"{url}.pdf"

    # Auto-resolve OpenReview forum -> PDF
    openreview = re.match(r"^https?://(?:www\.)?openreview\.net/forum\?id=([^&#]+)", url)
    if openreview:
        return f"https://openreview.net/pdf?id={openreview.group(1)}"

    return url


@app.post("/api/audit-url")
def audit_document_from_url(payload: AuditUrlRequest):
    """Download a public scientific paper URL (e.g. arXiv PDF/abstract) with guardrails and run audit."""
    try:
        target_url = _normalize_paper_url(payload.url)
    except GuardrailError as err:
        return _guardrail_response(err)

    parsed = urlparse(target_url)
    raw_name = Path(parsed.path).name or "paper.pdf"
    if "." not in raw_name:
        raw_name += ".pdf"
    ext = Path(raw_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raw_name = f"{raw_name}.pdf"
        ext = ".pdf"

    safe_name = _sanitize_filename(raw_name)
    stored_name = f"{uuid.uuid4().hex[:10]}_{safe_name}"
    save_path = UPLOAD_DIR / stored_name

    try:
        with httpx.Client(follow_redirects=True, timeout=URL_FETCH_TIMEOUT_SEC) as client:
            with client.stream("GET", target_url, headers={"User-Agent": "VeriClaim-PoC/0.3"}) as resp:
                # Re-check final redirected host against SSRF
                _validate_public_host(resp.url.host)

                final_url_lower = str(resp.url).lower()
                content_type = (resp.headers.get("content-type") or "").lower()

                if resp.status_code in (401, 403):
                    raise GuardrailError(
                        error_code="PAYWALL_DETECTED",
                        message="Automatic access blocked by a paywall or login requirement (HTTP 401/403). Please download the PDF locally and upload it directly.",
                        status_code=403,
                    )
                if any(cue in final_url_lower for cue in PAYWALL_URL_CUES):
                    raise GuardrailError(
                        error_code="PAYWALL_DETECTED",
                        message="The paper URL redirected to a login or paywall page. Please download the PDF locally and upload it directly.",
                        status_code=403,
                    )
                if resp.status_code >= 400:
                    raise GuardrailError(
                        error_code="FETCH_FAILED",
                        message=f"Failed to download paper from URL (HTTP {resp.status_code}).",
                        status_code=400,
                    )

                # If we expected a PDF but received HTML, it's typically a paywall / landing wall
                if ext == ".pdf" and "text/html" in content_type:
                    raise GuardrailError(
                        error_code="PAYWALL_DETECTED",
                        message="The URL returned an HTML page instead of a PDF (likely behind a paywall or login). Please download the PDF locally and upload it directly.",
                        status_code=403,
                    )

                total = 0
                with save_path.open("wb") as f:
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        total += len(chunk)
                        if total > MAX_UPLOAD_BYTES:
                            save_path.unlink(missing_ok=True)
                            raise GuardrailError(
                                error_code="DOCUMENT_TOO_LARGE",
                                message="Downloaded document exceeds the 20 MB PoC size limit.",
                                status_code=413,
                            )
                        f.write(chunk)
    except GuardrailError as err:
        save_path.unlink(missing_ok=True)
        return _guardrail_response(err)
    except httpx.TimeoutException:
        save_path.unlink(missing_ok=True)
        return _guardrail_response(
            GuardrailError(
                error_code="FETCH_TIMEOUT",
                message=f"Timed out while downloading the document ({int(URL_FETCH_TIMEOUT_SEC)}s timeout). Please download the PDF locally and upload it directly.",
                status_code=504,
            )
        )
    except Exception:
        save_path.unlink(missing_ok=True)
        logger.exception("Failed to fetch URL '%s'", target_url)
        return _guardrail_response(
            GuardrailError(
                error_code="FETCH_FAILED",
                message="Could not download the document from the provided URL.",
                status_code=400,
            )
        )

    parsed_custom_claims = None
    if payload.custom_claims and payload.custom_claims.strip():
        parsed_custom_claims = [line.strip() for line in payload.custom_claims.splitlines() if line.strip()]

    try:
        precheck_uploaded_file(save_path, ext)
        audit_mode = payload.mode if payload.mode in ("quick", "deep") else "quick"
        report = run_audit(
            str(save_path),
            custom_claims=parsed_custom_claims,
            force=payload.force,
            audit_mode=audit_mode,
        )
        report.filename = raw_name
        report.file_url = f"/uploads/{quote(stored_name)}"
        report.is_pdf = ext == ".pdf"
        report.file_format = ext.lstrip(".")
        return JSONResponse(content=report.model_dump())
    except GuardrailError as err:
        return _guardrail_response(err)
    except RuntimeError as exc:
        logger.error("Configuration error during URL audit: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))
    except Exception:
        logger.exception("URL audit failed for '%s'", stored_name)
        raise HTTPException(
            status_code=500,
            detail="Audit failed while parsing or verifying the document. Check server logs for details.",
        )


@app.get("/api/health")
def health_check():
    gemini_ready = bool(get_gemini_api_key())
    openai_ready = bool(os.getenv("OPENAI_API_KEY", "").strip())
    return {
        "status": "ok",
        "llm_configured": gemini_ready or openai_ready,
        "provider": "gemini" if gemini_ready else ("openai" if openai_ready else "none"),
        "model": os.getenv("LLM_MODEL", DEFAULT_GEMINI_MODEL if gemini_ready else "gpt-4o-mini"),
        "parser_backend": get_active_parser_backend(),
    }


@app.delete("/api/cleanup")
def cleanup_uploads(file: Optional[str] = Query(None, description="Optional filename or /uploads/... URL to delete")):
    """Privacy cleanup: remove temporary uploaded manuscript(s) from uploads/."""
    deleted = 0
    if file:
        # Strip query/path components to prevent path traversal outside UPLOAD_DIR
        raw_name = Path(urlparse(file).path).name
        if raw_name:
            target = (UPLOAD_DIR / raw_name).resolve()
            if target.parent == UPLOAD_DIR.resolve() and target.is_file():
                target.unlink(missing_ok=True)
                deleted = 1
        return {"status": "ok", "deleted": deleted}

    for item in UPLOAD_DIR.iterdir():
        if item.is_file():
            try:
                item.unlink(missing_ok=True)
                deleted += 1
            except OSError:
                pass
    return {"status": "ok", "deleted": deleted}


@app.post("/api/audit")
def audit_document(
    file: UploadFile = File(...),
    custom_claims: Optional[str] = Form(None),
    force: bool = Form(False),
    mode: str = Form("quick"),
):
    """Sync endpoint so FastAPI runs blocking Docling + LLM verification in a worker threadpool."""
    original_name = Path(file.filename or "document.pdf").name
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return _guardrail_response(
            GuardrailError(
                error_code="UNSUPPORTED_FORMAT",
                message=f"Unsupported file format '{ext or 'unknown'}'. Please upload a PDF, DOCX, or HTML file.",
                status_code=415,
            )
        )

    safe_name = _sanitize_filename(original_name)
    stored_name = f"{uuid.uuid4().hex[:10]}_{safe_name}"
    save_path = UPLOAD_DIR / stored_name

    try:
        with save_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        precheck_uploaded_file(save_path, ext)
    except GuardrailError as err:
        save_path.unlink(missing_ok=True)
        return _guardrail_response(err)
    finally:
        file.file.close()

    parsed_custom_claims = None
    if custom_claims and custom_claims.strip():
        parsed_custom_claims = [line.strip() for line in custom_claims.splitlines() if line.strip()]

    try:
        audit_mode = mode if mode in ("quick", "deep") else "quick"
        report = run_audit(
            str(save_path),
            custom_claims=parsed_custom_claims,
            force=force,
            audit_mode=audit_mode,
        )
        report.filename = original_name
        report.file_url = f"/uploads/{quote(stored_name)}"
        report.is_pdf = ext == ".pdf"
        report.file_format = ext.lstrip(".")
        return JSONResponse(content=report.model_dump())
    except GuardrailError as err:
        return _guardrail_response(err)
    except RuntimeError as exc:
        logger.error("Configuration error during audit: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))
    except Exception:
        logger.exception("Audit failed for uploaded file '%s'", stored_name)
        raise HTTPException(
            status_code=500,
            detail="Audit failed while parsing or verifying the document. Check server logs for details.",
        )


def _ndjson_line(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False) + "\n"


def _stream_worker(work_fn) -> StreamingResponse:
    """Run work_fn(emit) in a background thread and stream NDJSON progress/result events."""
    q: "queue.Queue[Optional[dict]]" = queue.Queue()

    def emit(stage: str, percent: int, message: str) -> None:
        q.put({"type": "progress", "stage": stage, "percent": percent, "message": message})

    def runner() -> None:
        try:
            report_dict = work_fn(emit)
            q.put({"type": "progress", "stage": "done", "percent": 100, "message": "Audit complete!"})
            q.put({"type": "result", "data": report_dict})
        except GuardrailError as err:
            q.put({"type": "error", "status_code": err.status_code, "error": err.to_dict()})
        except RuntimeError as exc:
            q.put(
                {
                    "type": "error",
                    "status_code": 500,
                    "error": {"error_code": "CONFIG_ERROR", "message": str(exc), "can_override": False},
                }
            )
        except Exception:
            logger.exception("Streaming audit failed")
            q.put(
                {
                    "type": "error",
                    "status_code": 500,
                    "error": {
                        "error_code": "AUDIT_FAILED",
                        "message": "Audit failed while parsing or verifying the document. Check server logs for details.",
                        "can_override": False,
                    },
                }
            )
        finally:
            q.put(None)

    threading.Thread(target=runner, daemon=True).start()

    def event_gen():
        while True:
            item = q.get()
            if item is None:
                break
            yield _ndjson_line(item)

    return StreamingResponse(
        event_gen(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/audit-stream")
def audit_document_stream(
    file: UploadFile = File(...),
    custom_claims: Optional[str] = Form(None),
    force: bool = Form(False),
    mode: str = Form("quick"),
):
    """Stream real-time NDJSON progress events while auditing an uploaded document."""
    original_name = Path(file.filename or "document.pdf").name
    ext = Path(original_name).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        err = GuardrailError(
            error_code="UNSUPPORTED_FORMAT",
            message=f"Unsupported file format '{ext or 'unknown'}'. Please upload a PDF, DOCX, or HTML file.",
            status_code=415,
        )
        return StreamingResponse(
            iter([_ndjson_line({"type": "error", "status_code": err.status_code, "error": err.to_dict()})]),
            media_type="application/x-ndjson",
        )

    safe_name = _sanitize_filename(original_name)
    stored_name = f"{uuid.uuid4().hex[:10]}_{safe_name}"
    save_path = UPLOAD_DIR / stored_name

    try:
        with save_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    finally:
        file.file.close()

    parsed_custom_claims = None
    if custom_claims and custom_claims.strip():
        parsed_custom_claims = [line.strip() for line in custom_claims.splitlines() if line.strip()]

    def work(emit):
        emit("precheck", 8, f"Validating '{original_name}' and running security guardrails...")
        try:
            precheck_uploaded_file(save_path, ext)
        except GuardrailError:
            save_path.unlink(missing_ok=True)
            raise
        audit_mode = mode if mode in ("quick", "deep") else "quick"
        report = run_audit(
            str(save_path),
            custom_claims=parsed_custom_claims,
            force=force,
            on_progress=emit,
            audit_mode=audit_mode,
        )
        report.filename = original_name
        report.file_url = f"/uploads/{quote(stored_name)}"
        report.is_pdf = ext == ".pdf"
        report.file_format = ext.lstrip(".")
        return report.model_dump()

    return _stream_worker(work)


@app.post("/api/audit-url-stream")
def audit_document_from_url_stream(payload: AuditUrlRequest):
    """Stream real-time NDJSON progress events while fetching and auditing a paper URL."""
    def work(emit):
        emit("precheck", 6, "Checking URL security (SSRF) and resolving PDF link...")
        target_url = _normalize_paper_url(payload.url)
        parsed = urlparse(target_url)
        raw_name = Path(parsed.path).name or "paper.pdf"
        if "." not in raw_name:
            raw_name += ".pdf"
        ext = Path(raw_name).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raw_name = f"{raw_name}.pdf"
            ext = ".pdf"

        safe_name = _sanitize_filename(raw_name)
        stored_name = f"{uuid.uuid4().hex[:10]}_{safe_name}"
        save_path = UPLOAD_DIR / stored_name

        emit("precheck", 14, f"Downloading paper from {parsed.hostname}...")
        try:
            with httpx.Client(follow_redirects=True, timeout=URL_FETCH_TIMEOUT_SEC) as client:
                with client.stream("GET", target_url, headers={"User-Agent": "VeriClaim-PoC/0.4"}) as resp:
                    _validate_public_host(resp.url.host)
                    final_url_lower = str(resp.url).lower()
                    content_type = (resp.headers.get("content-type") or "").lower()

                    if resp.status_code in (401, 403):
                        raise GuardrailError(
                            error_code="PAYWALL_DETECTED",
                            message="Automatic access blocked by a paywall or login requirement (HTTP 401/403). Please download the PDF locally and upload it directly.",
                            status_code=403,
                        )
                    if any(cue in final_url_lower for cue in PAYWALL_URL_CUES):
                        raise GuardrailError(
                            error_code="PAYWALL_DETECTED",
                            message="The paper URL redirected to a login or paywall page. Please download the PDF locally and upload it directly.",
                            status_code=403,
                        )
                    if resp.status_code >= 400:
                        raise GuardrailError(
                            error_code="FETCH_FAILED",
                            message=f"Failed to download paper from URL (HTTP {resp.status_code}).",
                            status_code=400,
                        )
                    if ext == ".pdf" and "text/html" in content_type:
                        raise GuardrailError(
                            error_code="PAYWALL_DETECTED",
                            message="The URL returned an HTML page instead of a PDF (likely behind a paywall or login). Please download the PDF locally and upload it directly.",
                            status_code=403,
                        )

                    total = 0
                    with save_path.open("wb") as f:
                        for chunk in resp.iter_bytes(chunk_size=65536):
                            total += len(chunk)
                            if total > MAX_UPLOAD_BYTES:
                                save_path.unlink(missing_ok=True)
                                raise GuardrailError(
                                    error_code="DOCUMENT_TOO_LARGE",
                                    message="Downloaded document exceeds the 20 MB PoC size limit.",
                                    status_code=413,
                                )
                            f.write(chunk)
        except GuardrailError:
            save_path.unlink(missing_ok=True)
            raise
        except httpx.TimeoutException as exc:
            save_path.unlink(missing_ok=True)
            raise GuardrailError(
                error_code="FETCH_TIMEOUT",
                message=f"Timed out while downloading the document ({int(URL_FETCH_TIMEOUT_SEC)}s timeout). Please download the PDF locally and upload it directly.",
                status_code=504,
            ) from exc
        except Exception as exc:
            save_path.unlink(missing_ok=True)
            raise GuardrailError(
                error_code="FETCH_FAILED",
                message="Could not download the document from the provided URL.",
                status_code=400,
            ) from exc

        emit("precheck", 18, "Download complete. Checking file structure and page count...")
        try:
            precheck_uploaded_file(save_path, ext)
        except GuardrailError:
            save_path.unlink(missing_ok=True)
            raise

        parsed_custom_claims = None
        if payload.custom_claims and payload.custom_claims.strip():
            parsed_custom_claims = [line.strip() for line in payload.custom_claims.splitlines() if line.strip()]

        audit_mode = payload.mode if payload.mode in ("quick", "deep") else "quick"
        report = run_audit(
            str(save_path),
            custom_claims=parsed_custom_claims,
            force=payload.force,
            on_progress=emit,
            audit_mode=audit_mode,
        )
        report.filename = raw_name
        report.file_url = f"/uploads/{quote(stored_name)}"
        report.is_pdf = ext == ".pdf"
        report.file_format = ext.lstrip(".")
        return report.model_dump()

    return _stream_worker(work)
