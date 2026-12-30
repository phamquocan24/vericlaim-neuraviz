# VeriClaim — Stage 4 Final Summary (NeuraViz AI Challenge 2026–27)

Live Demo: https://vericlaim-neuraviz.onrender.com | Demo Video: https://youtu.be/p83dqbNf6ZU (Backup: https://drive.google.com/file/d/1R19DH6wcpjj0bvS03Jj0kQnTRYTz7x7o/view?usp=sharing)

## 1. What VeriClaim Does
VeriClaim is a three-layer scientific evidence-verification architecture (Neural Understanding -> Canonical Evidence -> Deterministic Trust), instantiated in our working Stage 4 Finalist PoC on structured tables across PDF, HTML5, and DOCX manuscripts:

Scientific Manuscript -> Claim -> Canonical 2D Table Grid -> Deterministic Python Verification -> Traceable Verdict

Docling (plus SHA-256 pre-cached showcase grids and a low-RAM cloud parser) reconstructs tables into 2D cell coordinates (table ID, page, row/col labels, repaired scientific notation) while stripping LaTeXML equation wrappers. Locked Gemini (`gemini-3.1-flash-lite`) proposes candidate pointers, while Python Verifier v2.1 checks cell existence, abstains on tied duplicate cells, and runs exact math for absolute values, percentage points (`pp`) vs. relative `%` and `bps`, leading-dot decimals (`.98785`), compound score+delta cells (`51.8 +1.5`), accounting negatives `(12.4) -> -12.4`, inequalities, `+/-` margins, and `10^k` exponents via a responsive Web UI or 1-click Chrome MV3 Side Panel.

## 2. What Improved Since Stage 3
- **Parser Hygiene & 512 MB Cloud Parity:** Stripped arXiv HTML5 LaTeXML `ltx_equation` wrappers (32+ equation tables/paper), added quantitative density filtering, and shipped SHA-256 pre-computed Docling canonical JSONs (`1.10 MB`) so Render Free (`vericlaim-neuraviz.onrender.com`) matches Docling (`Table 2 [11,2] = 41.8`, `Table 4 = 92.7 F1` on *Attention Is All You Need*) alongside our low-RAM `lite` parser for custom uploads.
- **Verifier v2.1 Hardening:** Added leading-dot decimal parsing (`.98785`), compound score+delta cells (`51.8 +1.5`), multi-cell ambiguity abstention (`AMBIGUOUS_EVIDENCE`), accounting negatives `(12.4)` (preserving std-dev `85.2 (0.4)`), thousands commas, `bps` vs. `%/pp` and directional-sign guards, missing-token rejection (`—`, `N/A`), and strict Author-Protection Override (`OVERRIDDEN_FALSE_CONTRADICTION`).
- **Retrieval, Modes & Safeguards:** Propagated per-claim top-k retrieval into prompts; added Quick vs. Deep Audit, NDJSON progress streaming, exact `[row, col]` cell highlighting, XSS-safe HTML5/DOCX reader, `DELETE /api/cleanup` reset, **87/87 passing pytest tests**, and `audit_ground_truth.py` (`0` errors across 22 open-access papers).

## 3. Key Experimental Results (Locked `gemini-3.1-flash-lite`, `temp=0.0`)
- **Track 1A — Main Locked Holdout (N=113 human-verified claims, 11 papers; PDF=51, HTML5=31, DOCX=31; SHA-256 locked):**
  - **Tabular Cell Attribution Accuracy:** A (Pure LLM) = **20.8%** | B (LLM + Canonical Tables) = **76.0%** | C (VeriClaim Full) = **95.8%**
  - **Overall Evidence Attribution Accuracy:** A = **28.3%** | B = **78.8%** | C = **96.5%** (Post-Verifier Cell Acceptance = **100.0%**)
  - **False-Contradiction Rate (lower is better):** A = **4.4%** | B = **0.0%** | C = **0.0%**
  - **0.0% Accepted Hallucinated Evidence (lower is better):** A = **15.9%** | B = **0.9%** | C = **0.0%**
  - **Verdict Macro-F1 (95% CI):** A = **53.3%** (40.0–63.6%) | B = **97.1%** (91.9–100.0%) | C = **94.3%** (87.8–98.8%)
  - **Key Finding:** Canonical tables + retrieval drive aggregate verdict recall over prose, while Verifier v2.1 canonicalizes abbreviated LLM labels to exact `[row, col]` coordinates and achieves **0.0% Accepted Hallucinated Evidence** (trading a small Macro-F1 margin vs. B via conservative downgrades on 3 multi-value Rule 4 `E5` cases and 1 `E6` extrapolation).
- **Track 1B — Verifier Safety / Stress Set (N=36 traps, 11 papers):** On fabricated cells, duplicate-cell ambiguity, `pp/%/bps`, `(12.4)`, `10^k`, and `—/N/A`, VeriClaim Full boosts **Evidence Attribution from 44.4% (B) to 86.1% (C) (+41.7 pp)**, **Trap Recall from 64.7% to 88.2%**, **Macro-F1 from 60.9% to 85.5%**, cuts **False-Contradiction Rate from 31.6% to 10.5%**, and achieves **0.0% Accepted Hallucinated Evidence** (down from **11.1%**).
- **Tracks 2 & 3:** Deep Audit lifts Slice-1 recall from **27.9%** to **51.2%** (**98.0%** precision); Stage 2+3 verification averages **0.88s/claim** (**~3.4ms/claim**, single-digit ms Python verifier overhead, **~$0.0014/paper**). Automated click timing was excluded as non-equivalent to manual verification.

## 4. Responsible AI: Fairness, Author Protection, Privacy & Security
VeriClaim assists — never replaces — human reviewers. Every `CONTRADICTED` card renders a **Human Review Required** banner (*"not an automated accusation of misconduct"*). Ambiguous cells and chart-only claims safely abstain (Strategy A). Uploads are wiped via `DELETE /api/cleanup`, API keys stay server-side, and XML tags, XSS escaping, and SSRF/paywall guards block attacks.
