---
title: VeriClaim Auditor
emoji: 🛡️
colorFrom: emerald
colorTo: cyan
sdk: docker
app_port: 7860
pinned: false
short_description: Evidence-grounded scientific claim auditor (NeuraViz Finalist)
---

# VeriClaim PoC — Evidence-Grounded Scientific Claim Auditor

> **NeuraViz AI Challenge 2026–27** · Proof of Concept  
> **Core Pipeline:** Scientific Paper → Claim → Exact Evidence → Programmatic Verification → Traceable Audit Result

---

## 1. System Overview

**VeriClaim** is an evidence-grounded scientific claim auditing system that verifies quantitative and comparative claims in research papers (`.pdf`, `.docx`, `.html`, `.htm`) strictly against structured tables extracted from the same document.

Unlike pure-LLM summarizers that can hallucinate numbers or fabricate citations, VeriClaim separates **semantic reasoning** (Gemini) from **ground-truth verification** (deterministic Python):

- **No fabricated evidence:** Every table ID, page number, row/column label, and cell value returned by the LLM is programmatically verified against the Docling-parsed canonical table grid. Unverifiable evidence is automatically downgraded to `INSUFFICIENT_EVIDENCE`.
- **Deterministic numeric verification:** Absolute values, additive percentage-point differences (`pp`), relative percentage changes (`%`), scientific notation (`3.3 · 10^18`), and rounding tolerances are computed in Python. If verified cells contradict a claim marked `SUPPORTED` by the LLM, Python overrides the verdict to `CONTRADICTED`.
- **Responsible abstention:** Claims without supporting table evidence cleanly abstain as `INSUFFICIENT_EVIDENCE`.
- **Defense-in-depth guardrails & privacy:** Pre-parse file validation, PDF password/page-count checks, Document Gatekeeper, SSRF/paywall protection, XSS-safe UI rendering, and temporary manuscript cleanup (`DELETE /api/cleanup`).

---

## 2. Architecture

```mermaid
flowchart LR
    A["Web UI (PDF/DOCX/HTML)\nor Chrome Side Panel (URL)"] --> B["FastAPI Backend\n(app.py)"]
    B --> C["Pre-Check Guardrails\n(guardrails.py)\nExt, Magic Bytes, 20MB,\nPassword, <=50 Pages, SSRF"]
    C --> D["Docling Canonical Parser\n(parser.py)\nSingleton + SHA-256 Cache\n2D Table Grid + Cell BBox\nSci-Notation Repair"]
    D --> E["Post-Parse Gatekeeper\nLOW_TEXT_QUALITY\nNO_TABLES_FOUND\nNON_RESEARCH_DOCUMENT"]
    E --> F["Stage 1: Claim Extraction\n(pipeline.py -> Gemini)\nUntrusted Text Delimiters"]
    F --> G["Stage 2: Evidence Reasoning\n(pipeline.py -> Gemini)\nVerbatim Cell Pointers +\nNumeric Spec"]
    G --> H["Stage 3: Programmatic Verifier\n(verifier.py)\nCell Existence Validation +\nPython Numeric Arithmetic"]
    H --> I["NDJSON Real-Time Stream\n-> Split-View UI & Extension\nJSON / Markdown Export"]
```

---

## 3. Technology Stack

| Layer | Technology | Installed / Used Version |
| :--- | :--- | :--- |
| **Runtime** | Python (`.venv`) | `3.11.7` |
| **Document Parsing** | `Docling` + `pypdfium2` | `docling 2.153.0` |
| **LLM & Structured Output** | `OpenAI Python SDK` → Gemini OpenAI-compatible endpoint | `openai 3.60.0`, `gemini-3.8-flash` (fallback chain: `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-2.5-flash-lite`) |
| **Schema Validation** | `Pydantic` | `2.14.4` |
| **Backend API** | `FastAPI` + `Uvicorn` + `httpx` | `fastapi 0.165.0`, `uvicorn 0.54.0` |
| **Frontend UI** | Single-file HTML + Tailwind CSS + PDF.js (`3.11.174`) | Zero Node.js build step |
| **Workflow Integration** | Chrome Extension Manifest V3 (`sidePanel`, `tabs`, `scripting`) | `v0.4.0` |
| **Testing** | `pytest` + FastAPI `TestClient` | `pytest 9.2.0` (18 unit/API tests) |

---

## 4. Project Structure

```text
d:\NeuraViz AI Challenge\
├── app.py                   # FastAPI server, upload/URL endpoints, NDJSON streaming, DELETE /api/cleanup
├── config.py                # Secure server-side API key loader (env + gemini_key.txt) & model fallback config
├── schemas.py               # CanonicalDocument, CanonicalTable, TableCell, EvidencePointer, NumericCheckResult, AuditReport
├── parser.py                # Lazy singleton Docling converter, SHA-256 parse cache, cell provenance, scientific notation repair
├── guardrails.py            # Pre-parse file checks (pypdfium2), Document Gatekeeper, structured GuardrailError codes
├── verifier.py              # Programmatic table-cell validator & deterministic Python numeric verification
├── pipeline.py              # Two-stage LLM orchestration (extract -> verify -> validate) + progress callback hooks
├── requirements.txt         # Python dependencies
├── .gitignore               # Protects gemini_key.txt, .env*, .venv/, uploads/, caches
├── static/
│   ├── index.html           # XSS-safe 50/50 split-view UI, Fit-to-Width PDF.js, DOCX/HTML reader, live progress stepper, exports
│   ├── logo.svg             # VeriClaim vector brand icon
│   └── favicon.png          # 32x32 PNG favicon
├── extension/
│   ├── manifest.json        # Chrome Manifest V3 Side Panel extension
│   ├── background.js        # Enables 1-click Side Panel open on toolbar icon click
│   ├── panel.html           # Side Panel shell with active-tab bar, guardrail notice, synced progress bar
│   ├── panel.js             # Client-side academic domain/meta pre-check, PDF auto-resolver, postMessage progress sync
│   └── icons/               # icon16.png, icon32.png, icon48.png, icon128.png
└── tests/
    ├── test_verifier.py     # Unit tests for cell provenance, hallucination downgrading, numeric & scientific notation checks
    ├── test_app.py          # API, SSRF, guardrail, streaming NDJSON, and privacy cleanup tests
    ├── run_evaluation.py    # Phase 6 manually verified evaluation harness (Test A, Test B, Test C)
    ├── evaluation_results.json # Recorded evaluation output on arXiv:1706.03762
    └── fixtures/
        └── attention_1706_03762.pdf # Real arXiv paper fixture
```

---

## 5. Canonical Data Model & Verification Logic

### 5.1. Table & Cell Provenance (`schemas.py`, `parser.py`)
Each extracted table retains:
- `table_id`, `page_no`, `caption`, `bbox` (`l, t, r, b`)
- `headers` (composite multi-row column headers), `row_labels`, `rows` (2D grid)
- `cells` (`TableCell` list with `row_idx`, `col_idx`, `row_label`, `col_label`, `text`, `is_column_header`, `is_row_header`, `bbox`)
- `markdown` (with PDF-flattened scientific notation repaired, e.g., `3.3 · 1018` → `3.3 · 10^18`)
- Section-prioritized narrative text (prioritizing *Abstract, Experiments, Results, Evaluation, Discussion, Conclusion* over *References*)
- In-memory SHA-256 parse cache (up to 8 documents) for instant re-auditing (`~0.01s`)

### 5.2. Programmatic Evidence Validation (`verifier.py`)
For every `LLMEvidenceRef` returned by Gemini:
1. Confirms `table_id` exists in `CanonicalDocument.tables`.
2. Searches `table.cells` for a verified cell value match (normalizing whitespace, markdown emphasis, footnote symbols `*†‡`, multiplication symbols `·×*`, and `±` uncertainties) scored with row/column label alignment.
3. Records exact `matched_row_idx`, `matched_col_idx`, corrected `page_no`, and `verified_in_document: true/false`.
4. **Hard Downgrade Rule:** If the LLM outputs `SUPPORTED`, `CONTRADICTED`, or `WEAKLY_SUPPORTED` with **zero** verified cells, VeriClaim programmatically downgrades the verdict to `INSUFFICIENT_EVIDENCE` (`validation_status = "DOWNGRADED_UNVERIFIED_EVIDENCE"`).

### 5.3. Deterministic Python Numeric Verification (`verifier.py`)
Supports three explicit comparison modes:
- `absolute`: Checks `|claimed - evidence|` against precision-derived rounding tolerance (`±0.05` for decimals, `±0.5` for integers).
- `percentage_points`: Computes `target - baseline` (`delta_pp`) AND `relative_pct` from two verified cells, preventing confusion between additive `pp` gains and relative `%` gains.
- `relative_percent`: Computes `(target - baseline) / |baseline| * 100`.
- Parses scientific notation (`3.3 · 10^18` → `3.3e18`, `1.5 × 10^-4` → `1.5e-4`).
- **Hard Override Rule:** If a claim was marked `SUPPORTED` on verified cells but fails Python's tolerance check, VeriClaim overrides the verdict to `CONTRADICTED` (`validation_status = "OVERRIDDEN_NUMERIC_MISMATCH"`).

---

## 6. Guardrails, Security & Lifecycle Management

### 6.1. Web App Guardrails (`guardrails.py`, `app.py`)
| Edge Case | Error Code | HTTP | Behavior |
| :--- | :--- | :--- | :--- |
| Unsupported format | `UNSUPPORTED_FORMAT` | `415` | Rejected immediately before parsing (only `.pdf`, `.docx`, `.html`, `.htm`). |
| Empty / corrupt file | `CORRUPT_FILE` | `400` | Rejected via magic-bytes (`%PDF-`, `PK\x03\x04`) and `pypdfium2` open check. |
| Password-protected PDF | `PASSWORD_PROTECTED_PDF` | `400` | Detected via `pypdfium2` before invoking Docling. |
| Oversized file / too many pages | `DOCUMENT_TOO_LARGE` | `413` | Enforces **20 MB** and **50 pages** PoC limits. |
| Blurry scan / image-only PDF | `LOW_TEXT_QUALITY` | `422` | Halts before LLM if extracted text `< 300` characters. |
| No quantitative tables | `NO_TABLES_FOUND` | `422` | Halts before LLM if `num_tables == 0`. |
| Non-research document (invoice, CV, timetable) | `NON_RESEARCH_DOCUMENT` | `422` | Heuristic Document Gatekeeper warns user (`can_override: true`) with a **Proceed with Audit Anyway** button (`force=true`). |

### 6.2. Chrome Extension & URL Guardrails (`extension/panel.js`, `app.py`)
- **Client-side Pre-check:** Disables scanning and shows an inline warning on non-academic/non-PDF pages (e.g., `youtube.com`, `facebook.com`, `chrome://`) unless the page is a `.pdf`, belongs to a recognized academic domain (`arxiv.org`, `openreview.net`, `aclanthology.org`, `pubmed`, `ieee`, `springer`, `sciencedirect`, `biorxiv`, `nature`, `acm`, etc.), or contains `<meta name="citation_title">`.
- **Auto-resolve URL:** Converts `arxiv.org/abs/<id>` → `https://arxiv.org/pdf/<id>.pdf`, `openreview.net/forum?id=<id>` → `https://openreview.net/pdf?id=<id>`, `bioRxiv/medRxiv` → `.full.pdf`, or uses `<meta name="citation_pdf_url">`.
- **Paywall / Login Detection (`PAYWALL_DETECTED`, `403`):** Detects HTTP `401/403`, login redirect URLs, or HTML returned when a PDF was expected.
- **Network Timeout (`FETCH_TIMEOUT`, `504`):** Enforces a 15-second fetch timeout.
- **SSRF Protection (`SSRF_BLOCKED`, `400`):** Blocks non-`http(s)` schemes and all private/loopback/link-local/reserved IPs both before and after redirects.

### 6.3. Security, Privacy & UI Lifecycle
- **Secrets:** `GEMINI_API_KEY` is loaded server-side only (env var or `gemini_key.txt`), never logged, never exposed to frontend JS, and ignored in `.gitignore`.
- **Untrusted document defense:** Paper text is wrapped in `<UNTRUSTED_DOCUMENT_TEXT>` tags; all UI rendering passes through `escapeHtml()` / `formatSciHtml()` (preventing XSS from uploaded PDFs, DOCX, or HTML files).
- **Session State Reset & `AbortController`:** Selecting a new file, starting an audit, or clicking **Clear** aborts any in-flight stream request, resets PDF/table/claim UI state, and calls `DELETE /api/cleanup` to delete temporary uploaded files from `uploads/`.

---

## 7. API Endpoints (`app.py`)

| Method & Path | Purpose |
| :--- | :--- |
| `GET /` | Serves the single-file split-view web UI ([static/index.html](file:///d:/NeuraViz%20AI%20Challenge/static/index.html)). |
| `GET /api/health` | Reports server health, LLM configuration status (boolean only), provider, and default model. |
| `POST /api/audit` | Synchronous file upload audit (`.pdf`, `.docx`, `.html`, `.htm`; supports `custom_claims` and `force`). |
| `POST /api/audit-stream` | Real-time NDJSON streaming version of `/api/audit` (`progress`, `result`, `error` events). |
| `POST /api/audit-url` | Fetches and audits a public paper URL with SSRF/paywall/timeout guardrails. |
| `POST /api/audit-url-stream` | Real-time NDJSON streaming version of `/api/audit-url`. |
| `DELETE /api/cleanup` | Privacy cleanup endpoint removing temporary file(s) from `uploads/` (path-traversal protected). |

---

## 8. Setup & Usage

### 8.1. Start the Local Server (Windows PowerShell)
```powershell
cd "d:\NeuraViz AI Challenge"
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```
Open **`http://127.0.0.1:8000`** in Chrome or Edge.

*(Optional: to pin a specific Gemini model, set `$env:LLM_MODEL="gemini-3.5-flash-lite"` before starting Uvicorn. The API key is loaded automatically from `GEMINI_API_KEY` or local `gemini_key.txt`.)*

### 8.2. Load the Chrome Side Panel Extension
1. Open `chrome://extensions` and enable **Developer mode**.
2. Click **Load unpacked** and select `d:\NeuraViz AI Challenge\extension`.
3. Pin **VeriClaim Research Auditor** to the toolbar.
4. Open a paper on `arxiv.org` (either `/abs/...` or `/pdf/...`), left-click the VeriClaim icon to open the Side Panel, and click **Scan Current Paper**.

---

## 9. Verification & Evaluation Results

### 9.1. Automated Unit & API Test Suite (`pytest -v`)
All **18/18 tests pass** covering:
- Evidence cell validation (exact match, markdown/footnote stripping, `±` uncertainty, page correction).
- Hallucination protection (fabricated table or cell value downgraded to `INSUFFICIENT_EVIDENCE`).
- Deterministic Python numeric checks (absolute override, percentage points vs. relative `%` change, scientific notation repair & parsing).
- FastAPI security & guardrails (`UNSUPPORTED_FORMAT`, `CORRUPT_FILE`, `SSRF_BLOCKED`, `LOW_TEXT_QUALITY`, `NO_TABLES_FOUND`, `NON_RESEARCH_DOCUMENT` + `force=True`, NDJSON error streaming, path-traversal-safe `DELETE /api/cleanup`, secret non-leakage).

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

### 9.2. Manually Verified End-to-End Evaluation (`tests/run_evaluation.py`)
Evaluated on *Attention Is All You Need* (`arXiv:1706.03762`, 15 pages, 4 parsed tables; full output in [tests/evaluation_results.json](file:///d:/NeuraViz%20AI%20Challenge/tests/evaluation_results.json)):

- **Test A — Real Scientific Paper (Auto-Extracted Claims):**
  - `SUPPORTED: 5`, `CONTRADICTED: 1`, `INSUFFICIENT_EVIDENCE: 2` (`6/6` cited claims programmatically verified against Docling table cells; `2/2` non-tabular training-schedule claims cleanly abstained).
  - Caught the genuine known discrepancy in Section 6.1 of the arXiv PDF (`41.0` BLEU in text vs. `41.8` in Table 2 cell `[11, 2]`, verified by Python numeric check `|diff| = 0.8`).
- **Test B — Controlled Contradictions:** **2/2 passed** (`CONTRADICTED`, `VERIFIED` against Table 2 cells `28.4` and `27.3`, Python numeric check `MISMATCH`).
- **Test C — Insufficient Evidence:** **2/2 passed** (`INSUFFICIENT_EVIDENCE` on ImageNet-1K accuracy and kWh energy claims not present in the paper).

---

## 10. Stage 4 Finalist Upgrades & Reproducibility Workflow

- **Locked Model & Fair 3-Way Ablation (`benchmark/`):** Locked `gemini-3.5-flash-lite` (`temperature=0.0`, fallback disabled in `BENCHMARK_MODE`) comparing **A: Pure LLM**, **B: LLM + Docling Tables**, and **C: VeriClaim Full** on identical human-verified claims with **Evidence Attribution Accuracy**, **False-Contradiction Rate**, bootstrap 95% CIs, disk response caching, and rate limiting.
- **Verifier v2 & Layered Retrieval (`retrieval.py`, `verifier.py`):** Multi-cell ambiguity abstention (`AMBIGUOUS_EVIDENCE`), inequality/approx/`±` checks, missing-token rejection, and author-protection override (`OVERRIDDEN_FALSE_CONTRADICTION`), plus **Quick Scan** vs. **Deep Audit** modes.
- **Human-in-the-Loop Curation (`benchmark/`):** `fetch_papers.py` → `draft_annotations.py` (`DRAFT_UNVERIFIED`) → `annotate_cli.py` (with stopwatch for `human_audit_time_sec` → `HUMAN_VERIFIED`) → `lock_split.py` (50/50 stratified Dev-Val & SHA-256 locked Holdout).
- **Analysis & Deliverables (`benchmark/`, `deliverables/`):** `analyze_errors.py` (E1–E10 taxonomy), `make_plots.py` (4 plots), `track2_extraction_eval.py`, `demo_video_script.md`, `final_summary.md` (`check_summary_length.py`), and `build_deliverables.py --pdf` (headless Chrome/Edge PDF builder enforcing `< 20 MB` combined limit).
- **Expanded Regression Suite:** **33/33 `pytest` tests passing** (including Verifier v2 failure modes, hand-verified benchmark metrics, prompt injection, XSS, SSRF, and multi-format parsing).
