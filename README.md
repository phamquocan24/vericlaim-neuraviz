# VeriClaim — Evidence-Grounded Scientific Claim Auditor

> **NeuraViz AI Challenge 2026–27 · Stage 4 Finalist**  
> **Core Architecture:** `Scientific Manuscript → Claim → Canonical 2D Table Grid → Deterministic Python Verification → Traceable Verdict`  
> **Live Hosted Demo:** [https://vericlaim-neuraviz.onrender.com](https://vericlaim-neuraviz.onrender.com) · **Demo Video:** [YouTube](https://youtu.be/p83dqbNf6ZU) ([Google Drive Backup](https://drive.google.com/file/d/1R19DH6wcpjj0bvS03Jj0kQnTRYTz7x7o/view?usp=sharing))  
> **Locked Benchmark Model:** `gemini-3.1-flash-lite` (`temperature=0.0`) · **Safeguard Suite:** `87/87 pytest passing`

---

## 1. System Overview

**VeriClaim** is a three-layer neuro-symbolic scientific claim auditing system (**Neural Understanding → Canonical Evidence → Deterministic Trust**) that verifies quantitative and comparative claims in research manuscripts (`.pdf`, `.html`, `.htm`, `.docx`) strictly against structured experimental tables extracted from the same document.

General-purpose LLMs interpret scientific prose well, but when auditing manuscripts from flattened text they hallucinate table coordinates (`15.9%` on our locked holdout), confuse additive percentage points (`pp`) with relative percentages (`%`) or basis points (`bps`), and issue false contradiction flags on valid rounding. VeriClaim enforces a strict separation of responsibilities:

- **0.0% Accepted Hallucinated Evidence:** Every cited table ID, page number, row/column header, and cell value returned by Gemini is programmatically validated against the canonical 2D `[row, col]` cell grid (`verifier.py` v2.1). Unverified pointers or missing-value placeholders (`—`, `N/A`) are deterministically downgraded to `INSUFFICIENT_EVIDENCE`.
- **Multi-Cell Ambiguity Abstention:** When duplicate numeric cells exist in a table without unique row/column/caption disambiguation, VeriClaim abstains (`AMBIGUOUS_EVIDENCE` → `INSUFFICIENT_EVIDENCE`) rather than guessing a row.
- **Deterministic Python Arithmetic (`Verifier v2.1`):** Exact Python checks handle absolute values, additive percentage points (`pp`) vs. relative percentage changes (`%`) and basis points (`bps`), scientific notation (`3.3 · 10^18`), leading-dot decimals (`.98785`), compound score+delta cells (`51.8 +1.5`), accounting negatives `(12.4) → -12.4` (without flipping inline standard deviations `85.2 (0.4)`), thousands commas, inequalities (`>`, `<`, `≥`, `≤`, `≈`), and `±` tolerances.
- **Author Protection & Human Final Authority:** Rule 4 Author-Protection Override (`OVERRIDDEN_FALSE_CONTRADICTION`) blocks false LLM `CONTRADICTED` flags when verified cells match within rounding/uncertainty tolerance (`0.0%` False-Contradiction Rate on Locked Holdout). Every `CONTRADICTED` card displays an explicit **Human Review Required** banner (*"not an automated accusation of misconduct"*), and chart-only claims safely abstain (**Strategy A**).
- **Defense-in-Depth Security & Ephemeral Privacy:** 10+ pre-LLM guardrails (magic-byte, password PDF, `≤ 20 MB`, `≤ 50` pages, `LOW_TEXT_QUALITY`, `NO_TABLES_FOUND`, overridable `NON_RESEARCH_DOCUMENT`, SSRF private-IP block, paywall detection), `<UNTRUSTED_DOCUMENT_TEXT>` XML isolation, XSS-safe rendering, and 1-click manuscript deletion (`DELETE /api/cleanup`).

---

## 2. Three-Layer Architecture

```mermaid
flowchart LR
    A["Responsive Web UI (PDF/HTML5/DOCX)\nor Chrome MV3 Side Panel (URL)"] --> B["FastAPI Backend (app.py)\n& Pre-LLM Guardrails (guardrails.py)\nMagic Bytes, <=20MB, <=50p, SSRF, Paywall"]
    B --> C["Layer 2: Canonical Evidence (parser.py)\nDocling Grid + SHA-256 Pre-Cache + Lite Parser\nLaTeXML ltx_equation Stripping & Sci-Notation Repair"]
    C --> D["Post-Parse Gatekeeper\nLOW_TEXT_QUALITY | NO_TABLES_FOUND\nNON_RESEARCH_DOCUMENT"]
    D --> E["Per-Claim Layered Retrieval (retrieval.py)\nLexical + Numeric + Caption + Unit Top-k\nQuick Scan vs. Deep Audit"]
    E --> F["Layer 1: Neural Understanding (pipeline.py)\nLocked gemini-3.1-flash-lite (temp=0.0)\nCandidate Cell Pointers + numeric_spec"]
    F --> G["Layer 3: Deterministic Trust (verifier.py v2.1)\nCell Existence, Ambiguity Abstention,\nExact pp/%/bps/(neg)/10^k Math & Author Protection"]
    G --> H["NDJSON Stream -> Split-View UI\nExact [row, col] Cell Highlight\nMarkdown / JSON Audit Export"]
```

---

## 3. Technology Stack

| Layer | Technology | Version / Configuration |
| :--- | :--- | :--- |
| **Runtime** | Python | `3.11.7` |
| **Canonical Parsing** | `Docling` + `pypdfium2` + `python-docx` | `docling 2.153.0` (offline/local benchmark) + `precomputed_canonical/` showcase parity & `PARSER_BACKEND=lite` under Render Free `512 MB` RAM |
| **LLM Reasoning** | `OpenAI Python SDK` → Gemini OpenAI-compatible API | `openai 3.60.0`, locked `gemini-3.1-flash-lite` (`temperature=0.0`, fallback disabled in `BENCHMARK_MODE`) |
| **Deterministic Verifier** | Pure Python (`verifier.py` v2.1) + `Pydantic` | `pydantic 2.14.4` (`~3.4ms` / `3.40 ms` mean verification overhead per claim) |
| **Backend API** | `FastAPI` + `Uvicorn` + `httpx` | `fastapi 0.165.0`, `uvicorn 0.54.0`, real-time NDJSON progress streaming |
| **Frontend UI** | Single-file HTML5 + Tailwind CSS + PDF.js (`3.11.174`) | Responsive desktop/tablet/mobile split-view, XSS-safe HTML5/DOCX canonical reader, zero Node build step |
| **Browser Integration** | Chrome Extension Manifest V3 (`sidePanel`, `tabs`, `scripting`) | `v0.4.0` — 1-click arXiv/OpenReview/bioRxiv Auto-PDF resolution & synced progress |
| **Quality & Benchmark** | `pytest` + Stage 4 Two-Tier Evaluation Harness | `87/87` passing tests + 22-paper open-access benchmark (`N=113` Holdout + `N=36` Verifier Stress Set) |

---

## 4. Repository Structure

```text
vericlaim-neuraviz/
├── app.py                        # FastAPI server, upload/URL audit endpoints, NDJSON streaming, DELETE /api/cleanup
├── config.py                     # Server-side API key loader, LOCKED_MODEL_ID="gemini-3.1-flash-lite", BENCHMARK_MODE
├── schemas.py                    # CanonicalDocument, CanonicalTable, TableCell, EvidencePointer, NumericCheckResult, AuditReport
├── parser.py                     # Docling + Lite canonical parsers, LaTeXML ltx_equation stripping, SHA-256 & precomputed cache
├── guardrails.py                 # Pre-parse file validation (pypdfium2) & post-parse Document Gatekeeper
├── retrieval.py                  # Per-claim layered table retrieval (lexical, numeric, caption, unit) & Deep Audit section ranker
├── verifier.py                   # Deterministic Python Verifier v2.1 (provenance, ambiguity, pp/%/bps/(neg)/10^k, Author Protection)
├── pipeline.py                   # Quick Scan / Deep Audit / Custom Claims orchestration + NDJSON progress hooks
├── Dockerfile                    # Dual-mode container image (lean <180 MB Render Free image by default; INSTALL_DOCLING=1 optional)
├── render.yaml                   # Render Free deployment blueprint (512 MB RAM safe)
├── requirements.txt              # Full local & benchmark Python dependencies (includes Docling)
├── requirements-render.txt       # Lean cloud deployment dependencies for 512 MB RAM containers
├── precomputed_canonical/        # SHA-256-indexed Docling canonical JSONs (1.10 MB) for 100% cloud/local showcase parity
├── static/
│   ├── index.html                # Responsive split-view Web UI, PDF.js viewer, HTML5/DOCX reader, exact [row, col] cell highlight
│   ├── logo.svg                  # VeriClaim vector brand mark
│   └── favicon.png               # 32x32 PNG favicon
├── extension/                    # Chrome Manifest V3 Side Panel extension (client pre-check, Auto-PDF resolver, progress sync)
├── benchmark/
│   ├── dataset_manifest.json     # 22 open-access papers across 3 domains (AI_ML, Biomedical, Finance_Economics) x 3 formats
│   ├── data/                     # SHA-256 locked Holdout (N=113), Dev/Val (N=110), and Verifier Stress Set (N=36)
│   ├── audit_ground_truth.py     # Programmatic ground-truth cross-auditor (cell existence, label match, S2A & balance gates)
│   ├── validate_dataset.py       # Schema & SHA-256 tamper-detection lock validator
│   ├── run_benchmark.py          # Fair 3-Way Ablation runner (Config A vs. Config B vs. Config C) + bootstrap 95% CIs
│   ├── track2_extraction_eval.py # Independent Quick Scan vs. Deep Audit extraction recall/precision evaluator
│   ├── analyze_errors.py         # Complete E1-E10 residual error taxonomy classifier
│   └── make_plots.py             # 300-DPI publication plot generator (Plots 1-5)
├── artifacts/                    # Verified JSON/CSV evaluation summaries & 300-DPI benchmark figures
├── deliverables/
│   ├── final_summary.md          # Stage 4 portal summary (<= 5,000 characters, verified by check_summary_length.py)
│   ├── build_deliverables.py     # Programmatic HTML + headless Chrome/Edge PDF compiler (< 20 MB combined limit)
│   ├── report/                   # Document 1: VeriClaim_Stage4_Final_Report.pdf (10 pages)
│   ├── deck/                     # Document 2: VeriClaim_Stage4_Pitch_Deck.pdf (12 slides, 16:9)
│   ├── appendix/                 # Document 3: VeriClaim_Stage4_Evaluation_Appendix.pdf (5 pages)
│   ├── demo_video_script.md      # 3:40 shot-by-shot demo storyboard & voiceover script
│   ├── demo_subtitles.srt        # Timed English subtitles for demo recording
│   └── SUBMISSION_CHECKLIST.md   # Stage 4 portal compliance checklist
├── sample test/                  # Multi-format HTML5 & DOCX test manuscripts used by automated format regression tests
└── tests/                        # 87/87 pytest safeguard, verifier v2.1, format parity, security & benchmark metric tests
```

---

## 5. Stage 4 Locked Benchmark Results (`gemini-3.1-flash-lite`, `temperature=0.0`)

All configurations were evaluated on the exact same human-verified claim sets under `LOCKED_MODEL_ID = "gemini-3.1-flash-lite"` (`temperature=0.0`, fallback strictly disabled, `0` ground-truth audit errors across 22 open-access manuscripts):

### 5.1. Track 1A — Fair 3-Way Ablation on Main Locked Holdout (`N=113` Claims, 11 Papers, SHA-256 Locked)

| Configuration | Tabular Cell Attribution ↑ | Overall Evidence Attribution ↑ | Pre-Verifier Citation Match ↑ | Post-Verifier Cell Accept ↑ | False-Contradiction Rate ↓ | Accepted Hallucinated Evidence ↓ | Verdict Macro-F1 (95% CI) ↑ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **A — Pure LLM (Flattened Prose)** | 20.8% | 28.3% | 43.1% | N/A | 4.4% (1.1–9.2%) | 15.9% | 53.3% (40.0–63.6%) |
| **B — LLM + Canonical Tables (Pre-Verifier)** | 76.0% | 78.8% | 76.0% | N/A | 0.0% (0.0–0.0%) | 0.9% | 97.1% (91.9–100.0%) |
| **C — VeriClaim Full (`Verifier v2.1`)** | **95.8%** | **96.5%** | **77.2%** | **100.0%** | **0.0%** (0.0–0.0%) | **0.0%** | **94.3%** (87.8–98.8%) |

> **Scientific Takeaway:** Moving from flattened prose (**Config A**) to clean 2D canonical tables + per-claim retrieval (**Config B**) drives the primary jump in aggregate verdict recall, while **Deterministic Python Verifier v2.1 (Config C)** resolves abbreviated LLM labels to exact `[row, col]` coordinates (`95.8%` tabular attribution, `96.5%` overall attribution) and achieves **0.0% Accepted Hallucinated Evidence** (trading a small Macro-F1 margin relative to Config B via conservative Rule 4 Author-Protection downgrades on `3` multi-value `E5` claims and `1` `E6` extrapolation).

### 5.2. Track 1B — Verifier Safety / Stress Set (`N=36` Traps, 11 Papers)

Isolating **Config B** vs. **Config C** on safety-critical traps (fabricated cells, duplicate-cell ambiguity, `pp` vs. `%`/`bps`, `10^k` exponent swaps, inequalities/`±`, accounting negatives `(12.4)`, missing tokens `—`/`N/A`, and rounding false-contradiction traps):

| Configuration | Tabular Cell Attr. ↑ | Overall Evid. Attr. ↑ | Trap / Contradiction Recall ↑ | False-Contradiction Rate ↓ | Accepted Hallucinated Evidence ↓ | Verdict Macro-F1 (95% CI) ↑ |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **B — LLM + Canonical Tables (No Verifier)** | 46.2% | 44.4% | 64.7% | 31.6% | 11.1% | 60.9% (40.1–75.0%) |
| **C — VeriClaim Full (`Verifier v2.1`)** | **84.6%** | **86.1%** | **88.2%** | **10.5%** | **0.0%** | **85.5%** (70.5–96.2%) |

### 5.3. Track 2 (Claim Extraction) & Track 3 (Operational Latency & Cost)

- **Quick Scan vs. Deep Audit:** Deep Audit lifts Slice-1 quantitative claim recall from **27.9%** to **51.2%** at **98.0%** useful-claim precision.
- **Per-Claim Verification Latency & Overhead:** **0.88s** mean Stage 2+3 verification latency per claim (LLM included), with only **3.4ms** (`3.40 ms`) deterministic Python Verifier v2.1 overhead per claim and **$0.0014** estimated API cost per paper.
- **Local Docling vs. Render Free 512 MB Cloud Parity:** On *Attention Is All You Need* (`arXiv:1706.03762`), both local Docling and Render's SHA-256 pre-cached showcase index verify all 4 tables identically — catching the real Section 6.1 prose discrepancy (`41.0` BLEU vs. Table 2 cell `[11,2]` / `[11, 2] = 41.8`, `CONTRADICTED` + Human Review banner) and confirming Section 6.3's `92.7 F1` in Table 4 `[10, 2]` (`SUPPORTED`).

---

## 6. Guardrails, Security & Privacy

| Layer | Guardrail / Control | Code / Mechanism |
| :--- | :--- | :--- |
| **File Pre-Checks** | Unsupported extension (`415`), empty/corrupt file (`400`), password PDF (`400`), `> 20 MB` or `> 50` pages (`413`) | `UNSUPPORTED_FORMAT`, `CORRUPT_FILE`, `PASSWORD_PROTECTED_PDF`, `DOCUMENT_TOO_LARGE` (`guardrails.py`) |
| **Post-Parse Gatekeeper** | Blurry scan `< 300` chars (`422`), zero quantitative tables (`422`), non-research table warning (`422`, overridable via `force=true`) | `LOW_TEXT_QUALITY`, `NO_TABLES_FOUND`, `NON_RESEARCH_DOCUMENT` (`guardrails.py`) |
| **Extension & URL Fetch** | Client-side academic domain/meta pre-check, Auto-PDF URL resolver (`arXiv`, `OpenReview`, `bioRxiv`), `401/403` paywall guard, 15s timeout, private/loopback IP SSRF block | `PAYWALL_DETECTED`, `FETCH_TIMEOUT`, `SSRF_BLOCKED` (`extension/panel.js`, `app.py`) |
| **Prompt Injection & XSS** | Manuscript text isolated in `<UNTRUSTED_DOCUMENT_TEXT>`; verdicts require verified cells; all UI strings pass through `escapeHtml()` | Tested in `tests/test_security_regression.py` |
| **Secrets & Ephemeral Cleanup** | `GEMINI_API_KEY` stays strictly server-side; **Clear** / new upload aborts in-flight streams and deletes temporary files from `uploads/` | `DELETE /api/cleanup` (path-traversal guarded) |

---

## 7. API Endpoints (`app.py`)

| Method & Path | Purpose |
| :--- | :--- |
| `GET /` | Serves the responsive split-view web UI ([static/index.html](static/index.html)). |
| `GET /api/health` | Reports server readiness, boolean LLM key configuration (never leaks secrets), provider, and active model. |
| `POST /api/audit` | Synchronous manuscript upload audit (`.pdf`, `.html`, `.htm`, `.docx`; supports `mode=quick\|deep`, `custom_claims`, `force`). |
| `POST /api/audit-stream` | Real-time NDJSON streaming version of `/api/audit` (`progress`, `result`, `error` events). |
| `POST /api/audit-url` | Fetches and audits a public paper URL with Auto-PDF normalization and SSRF/paywall/timeout protection. |
| `POST /api/audit-url-stream` | Real-time NDJSON streaming version of `/api/audit-url`. |
| `DELETE /api/cleanup` | Ephemeral privacy cleanup removing uploaded file(s) from `uploads/`. |

---

## 8. Setup, Usage & Reproducibility

### 8.1. Run Locally (Windows PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt

# Provide GEMINI_API_KEY via environment variable (or local untracked gemini_key.txt)
$env:GEMINI_API_KEY="your-gemini-api-key"
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```
Open **`http://127.0.0.1:8000`** in Chrome or Edge.

### 8.2. Load the Chrome Manifest V3 Side Panel Extension
1. Open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, and select the `extension/` folder.
2. Pin **VeriClaim Research Auditor**, open any paper on `arxiv.org` (`/abs/...` or `/pdf/...`), click the toolbar icon, and click **Scan Current Paper**.

### 8.3. Run Automated Safeguard Tests & Reproduce Stage 4 Deliverables
```powershell
# 1. Run full 87-test safeguard, verifier v2.1, format parity & security suite (87/87 passing)
.\.venv\Scripts\python.exe -m pytest -v

# 2. Verify SHA-256 Holdout Lock & audit ground-truth datasets (0 errors required)
.\.venv\Scripts\python.exe -m benchmark.validate_dataset `
  --file benchmark/data/ground_truth_holdout_locked.json `
  --require-verified `
  --check-lock
.\.venv\Scripts\python.exe -m benchmark.audit_ground_truth `
  --ground-truth benchmark/data/ground_truth_holdout_locked.json `
  --fixtures-dir benchmark/papers `
  --output-dir artifacts/gt_audit `
  --split-mode holdout

# 3. Rebuild Stage 4 Final Report, 12-Slide Pitch Deck & Evaluation Appendix PDFs (< 20 MB combined)
.\.venv\Scripts\python.exe deliverables\build_deliverables.py --pdf --pytest-count 87
.\.venv\Scripts\python.exe deliverables\check_summary_length.py
```

---

## 9. Stage 4 Finalist Deliverables (`deliverables/`)

- **Final Portal Summary (`<= 5,000` chars):** [deliverables/final_summary.md](deliverables/final_summary.md)
- **Final Technical Report (PDF, 10 pages):** [deliverables/report/VeriClaim_Stage4_Final_Report.pdf](deliverables/report/VeriClaim_Stage4_Final_Report.pdf)
- **Finalist Pitch Deck (PDF, 12 slides 16:9):** [deliverables/deck/VeriClaim_Stage4_Pitch_Deck.pdf](deliverables/deck/VeriClaim_Stage4_Pitch_Deck.pdf)
- **Evaluation & Reproducibility Appendix (PDF, 5 pages):** [deliverables/appendix/VeriClaim_Stage4_Evaluation_Appendix.pdf](deliverables/appendix/VeriClaim_Stage4_Evaluation_Appendix.pdf)
- **Demo Video (3 min 1080p):** [YouTube](https://youtu.be/p83dqbNf6ZU) · [Google Drive Backup](https://drive.google.com/file/d/1R19DH6wcpjj0bvS03Jj0kQnTRYTz7x7o/view?usp=sharing) · [deliverables/demo_video_script.md](deliverables/demo_video_script.md) · [deliverables/demo_subtitles.srt](deliverables/demo_subtitles.srt)
- **Submission Checklist:** [deliverables/SUBMISSION_CHECKLIST.md](deliverables/SUBMISSION_CHECKLIST.md)
