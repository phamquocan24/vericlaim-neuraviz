# VeriClaim — Stage 4 Final Summary (NeuraViz AI Challenge 2026–27)

## 1. What VeriClaim Does
VeriClaim is an evidence-verification architecture with a deterministic canonical evidence layer, currently instantiated on structured tables in scientific manuscripts (PDF, HTML, DOCX). Rather than asking a raw LLM to judge claims from flat text, VeriClaim enforces a traceable pipeline:

Scientific Document -> Claim -> Exact Table Evidence -> Deterministic Python Verification -> Traceable Verdict

Docling parses multi-column layouts and merged headers into a cell-level canonical grid (preserving table ID, page number, bounding box, headers, row labels, and repaired scientific notation). Gemini handles claim extraction and semantic reasoning, while a deterministic Python verifier checks whether every cited cell exists and performs exact arithmetic for absolute values, additive percentage points (pp) vs. relative percentage changes (%), inequalities (>, <, >=, <=, ~), +/- uncertainty margins, and scientific notation. Reviewers can audit papers via a 50/50 split-view web app or one-click Chrome Manifest V3 Side Panel directly alongside arXiv.

## 2. What Improved Since Stage 3
- **Verifier v2 & Author Protection:** Added multi-cell ambiguity abstention (AMBIGUOUS_EVIDENCE), inequality/approx/+/- tolerance checks, missing-token rejection, and an author-protection override (OVERRIDDEN_FALSE_CONTRADICTION) that prevents false contradiction flags when verified cells match within tolerance.
- **Layered Candidate Retrieval & Audit Modes:** Added lexical + numeric + structural table/row ranking (retrieval.py) and Quick Scan vs. Deep Audit (section-batched) modes alongside Custom Claims.
- **Research-Grade Fair 3-Way Ablation Harness:** Built a locked-model (gemini-3.5-flash-lite, temperature=0.0) benchmark harness comparing Pure LLM (A), LLM + Docling Tables (B), and VeriClaim Full (C) on identical human-verified claims with Evidence Attribution Accuracy, False-Contradiction Rate, bootstrap 95% CIs, and E1-E10 error analysis.
- **Production-Grade UX & Guardrails:** Added real-time NDJSON progress streaming synced between Web and Chrome Side Panel, Fit-to-Width PDF.js viewer, XSS-safe DOCX/HTML Canonical Reader, AbortController session reset, and 10+ pre-LLM guardrails (password/corrupt/20MB/50-page checks, Document Gatekeeper, SSRF, paywall, timeout).
- **Automated Regression Suite:** Expanded from 18 to 33 passing pytest tests covering Verifier v2 failure modes, hand-verified metric math, prompt injection, XSS, SSRF, and multi-format parsing.

## 3. Key Experimental Results (Locked Holdout — Fair 3-Way Ablation)
- **Model & Protocol:** Locked `gemini-3.1-flash-lite` (`temperature=0.0`, fallback disabled) on identical human-verified claims across 9 locked holdout papers (37 claims; SHA-256 lock `5e9c74c758019173`), comparing Config A (Pure LLM), Config B (LLM + Docling Tables), and Config C (VeriClaim Full).
- **Overall Locked Holdout Results:**
  - **Evidence Attribution Accuracy (↑):** A = **37.8%** | B = **59.5%** | C = **59.5%** (+21.6 pp over Pure LLM)
  - **Hallucinated Evidence Rate (↓):** A = **45.9%** | B = **0.0%** | C = **0.0%** (eliminates 45.9% hallucinated citations)
  - **False-Contradiction Rate (↓, Author Protection):** A = **11.1%** (95% CI: 2.7–22.2%) | B = **2.8%** (0.0–8.6%) | C = **2.8%** (0.0–8.6%) — a **4x reduction** in false accusations
  - **Accuracy / Macro-F1 (95% CI):** A = 56.8% / 36.7% (20.2–52.0%) | B = 59.5% / 18.6% (15.1–22.0%) | C = 59.5% / 18.6% (15.1–22.0%); E1–E10 analysis shows 13/15 errors in C are conservative abstentions (`E6`), prioritizing author protection over forced guesses
- **Operational Efficiency:** VeriClaim averages **0.67s/claim** (1,513 tokens, ~$0.00058/paper) vs. **24.02s/claim** mean human review time.
- **Real-World Finding:** On *Attention Is All You Need* (arXiv:1706.03762), VeriClaim flagged the real discrepancy between Section 6.1 (41.0 BLEU) and Table 2 (41.8 BLEU) while abstaining on non-tabular claims.

## 4. Responsible AI: Fairness, Privacy, Safety & Human Oversight
- **Fairness & Author Protection:** VeriClaim assists — never replaces — human reviewers. Every CONTRADICTED card displays an explicit human-review banner ("not an automated accusation of misconduct"). Ambiguous cells, OCR noise, and chart-only claims trigger conservative abstention (Strategy A) rather than guessing. Performance is disaggregated marginally by domain (AI/ML, Biomedical, Finance/Econ) and format (PDF, HTML, DOCX).
- **Privacy:** Unpublished manuscripts are never persisted; session reset and the Clear button invoke DELETE /api/cleanup to remove temporary files, and API keys remain strictly server-side.
- **Security:** Document text is isolated in untrusted XML delimiters, programmatic cell verification neutralizes prompt-injected verdicts, all UI output is HTML-escaped against XSS, and URL fetching enforces SSRF and paywall guards.
