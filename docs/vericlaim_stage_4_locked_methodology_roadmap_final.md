# VeriClaim — NeuraViz AI Challenge 2026–27
## Stage 4 Final Locked Methodology & Execution Blueprint (v5 — Research-Grade Edition)

**Status:** Finalist — Stage 4 *(Methodology Locked: 18 December 2026)*  
**Official Deadline:** 31 January 2027 *(Internal Submit Target: 28 January 2027)*  
**Prize Pool:** ₹1,50,000 across 8 winners (1st ₹50,000 · 2nd ₹30,000 · 3rd ₹20,000 · 4th–8th ₹10,000 each)  
**Baseline:** VeriClaim v0.4.0 · Web UI + Chrome Side Panel · 18/18 `pytest` passing  

---

## 0. Final Product Positioning (Honest & Scalable)

> **Do NOT position as:** *"VeriClaim is a table checker."*  
> **DO position as:** *"VeriClaim is an evidence-verification architecture with a deterministic canonical evidence layer; the current PoC instantiates that architecture on structured tables."*

```text
Current PoC (Implemented)     Future Architecture (Roadmap Only — NOT Implemented)
─────────────────────────     ──────────────────────────────────────────────────
Table Evidence                Tables · Figures · Code Outputs · Datasets · External Refs
      ↓                                       ↓
Canonical Table Grid                Canonical Evidence Graph
      ↓                                       ↓
Deterministic Verifier  ◄─────────  Same Verification Layer
```

**Final Feature-Gate Rule:** From 18 Dec 2026 onward, do **not** add any feature unless it directly improves at least one of: **(1) Evidence correctness**, **(2) Benchmark evidence**, **(3) Demo impact**, or **(4) Responsible AI credibility**. *(Chart VLM, Zotero/Word/Overleaf plugins, and Vector DB are strictly out of critical path.)*

---

## 1. The Three Core Methodological Locks

1. **Main Holdout must be representative — never cherry-picked:** Reflects real scientific literature distributions and is locked *before* running the final benchmark.
2. **Challenge Set is separated for stress-testing:** Dedicated dataset targeting specific failure modes VeriClaim is designed to solve; reported *alongside* (never replacing) the Main Holdout.
3. **Fair 3-Way Ablation uses identical inputs; Claim Extraction is evaluated separately:** Eliminates extraction variance as a confounder so the benchmark isolates the exact contribution of the structured tables and deterministic Python verifier.

---

## 2. Three-Track Evaluation Framework

Separating evaluation into three distinct tracks gives judges crystal-clear answers to *"Where does VeriClaim actually beat LLMs?"*

| Evaluation Track | Input & Setup | Core Question Answered | Primary Metrics |
|---|---|---|---|
| **Track 1 — Verification Benchmark** *(Used for 3-Way Ablation)* | Locked ground-truth claim + source document + locked Gemini model (`temp = 0.0`) | Does VeriClaim verify claims more reliably than Pure LLM and Structured LLM? | **Macro-F1**, **Evidence Attribution Accuracy**, **False-Contradiction Rate**, Numeric Error Rate, Abstention Precision |
| **Track 2 — Claim Extraction** *(Reported separately)* | Raw paper → system auto-selects claims (Quick Scan vs. Deep Audit) | How well does the system surface important quantitative claims? | Claim Recall, Useful-Claim Precision, Coverage *(acknowledges why Custom Claims exists)* |
| **Track 3 — End-to-End Workflow** *(Demo / Product track)* | Paper/URL → parse → extract → verify → inspect → export | Is the complete system usable in a real researcher/reviewer workflow? | **Measured Human Manual Audit Time vs. VeriClaim**, cold/cached latency, token usage, estimated `$/paper` |

---

## 3. Two-Tier Benchmark Architecture

### 3.1 Tier 1: Main Holdout *(Representative Real-World Evaluation)*
- **Size:** **15–20 real papers** / **100–150 manually verified claims** *(180+ is stretch only; annotation quality strictly beats raw volume)*.
- **Natural Distribution (do NOT force artificial 25/25/25/25 balance):**
  - `~70–75%` natural claims (supported/weakly supported)
  - `~10–15%` naturally occurring contradictions / discrepancies
  - `~10–15%` insufficient / ambiguous evidence
- **Marginal Disaggregation Only:** Cover **3 domains** (AI/ML, Biomedical, Finance/Economics) and **3 formats** (PDF, HTML, DOCX). Report performance marginally by domain and by format — do **not** claim statistical parity across all 9 `domain × format` cells when per-cell sample sizes are small.

### 3.2 Tier 2: Challenge Set *(Controlled Failure-Mode Stress Test)*
- **Size:** **30–50 targeted claims** constructed by failure-mode category (specified *before* seeing model outcomes).
- **Mandatory Failure-Mode Coverage:**
  1. Duplicate numeric values across rows/tables
  2. Same metric appearing in multiple tables
  3. Multi-row merged headers (`rowspan` / `colspan`)
  4. Percentage points (`pp`) vs. relative `%` changes
  5. Scientific notation (`3.3 · 10^18`, `1.5 × 10^-4`)
  6. Negative deltas & rounded values
  7. Wrong experimental condition / swapped model row
  8. Missing evidence & OCR/format noise

---

## 4. Standardized 3-Way Ablation Protocol (Track 1)

Every item in **Main Holdout** and **Challenge Set** carries: `document_id`, `claim_id`, `claim_text`, `ground_truth_verdict`, and `ground_truth_evidence`. All three systems run on the **exact same documents, claims, locked Gemini model, temperature (`0.0`), and verdict contract**:

| Configuration | Pipeline Components | Isolates |
|---|---|---|
| **A — Pure LLM** | `Claim + Raw document text/context → Gemini → Verdict` *(no canonical table validation, no Python verifier)* | Baseline weaknesses (hallucination, arithmetic & alignment errors) |
| **B — Structured LLM** | `Claim + Docling canonical tables + Candidate retrieval → Gemini → Verdict` *(no programmatic validation, no Python override)* | How much structured table parsing alone solves |
| **C — VeriClaim Full** | `Claim + Canonical tables + Candidate retrieval + Gemini reasoning + Cell validation + Ambiguity handling + Python numeric verifier + Abstention rules → Final Verdict` | Marginal reliability gain of the deterministic verifier layer |

### Signature Metrics to Highlight
- **Evidence Attribution Accuracy *(NEW — Signature Metric)*:** Correct verdict **AND** verified pointer to the exact right evidence source. *(Right verdict + wrong evidence = FAILURE.)*
- **False-Contradiction Rate *(Signature Metric — Lower is Better)*:** *"A scientific auditor should not falsely accuse a claim of being wrong."* Displayed prominently alongside Macro-F1.
- **Numeric Mismatch Detection Rate & Hallucinated Evidence Acceptance Rate.**
- **Abstention Precision** (on `INSUFFICIENT_EVIDENCE` and ambiguous cases).
- **Human Audit Time Reference:** Measured stopwatch comparison on a small controlled subset (*find claim → find table → find row/col → calculate → verdict* vs. VeriClaim one-click inspection). Report **measured medians only** — never estimates.
- **Operational Metrics:** Primary = token usage + latency (cold/cached/audit); Secondary = estimated API cost.

---

## 5. Responsible AI: Fairness, Robustness & Author Protection

Explicitly retains **"Fairness"** to match the NeuraViz Stage 4 portal requirement (`privacy + fairness + risks`) while defining it accurately for scientific auditing:

- **Fairness:** Human decision remains final · No automated accusation of fraud/misconduct · Transparent cell-level evidence trail · Conservative handling of uncertain cases.
- **Robustness:** Performance disaggregated marginally by **domain** (AI/ML, Biomedical, Finance), **format** (PDF, HTML, DOCX), and **layout complexity** (multi-column, merged headers, noise).
- **Author Protection:** Low **False-Contradiction Rate** · Ambiguity → abstention · OCR uncertainty → abstention · Missing context → `INSUFFICIENT_EVIDENCE`.
- **Privacy & Security:** `DELETE /api/cleanup` ephemeral file deletion · Server-side API key isolation · `<UNTRUSTED_DOCUMENT_TEXT>` prompt-injection defense · XSS-safe rendering · SSRF/paywall/timeout/size/page guardrails.
- **Chart/Figure Policy:** Safe abstention (Strategy A) — *"VeriClaim does not guess chart evidence; it abstains."*

---

## 6. Stage 4 Execution & Deliverable Summary (`18 Dec 2026 → 28 Jan 2027`)

- **Week 1 (18–24 Dec):** Lock single Gemini model in `config.py`, tag `stage4-baseline`, adapt `run_benchmark.py` for **Track 1 (A/B/C)** + **Evidence Attribution Accuracy**.
- **Week 2 (25–31 Dec):** Build & lock **Main Holdout (15–20 papers / 100–150 claims)** + **Challenge Set (30–50 claims)** + measure **Human Audit Time** sample.
- **Week 3 (01–07 Jan):** Upgrade layered candidate retrieval, **Verifier v2** (multi-cell ambiguity, `>`, `<`, `±`, `pp` vs. `%`), Quick/Deep modes, and distinct failure-mode `pytest` tests.
- **Week 4 (08–14 Jan):** Stress-test PDF/DOCX/HTML edge cases, run security/guardrail fixtures, polish Chrome Side Panel, execute **Code Freeze**.
- **Week 5 (15–21 Jan):** Run locked **Main Holdout + Challenge Set** once across A/B/C, run **Track 2** extraction check, complete `E1–E10` Error Analysis, generate plots, record **3–4 min Demo Video** (YouTube Unlisted + Drive).
- **Week 6 (22–28 Jan):** Assemble **Final Summary (≤ 5,000 chars)** + **3 PDFs (< 20 MB total: Final Report, Pitch Deck, Evaluation Appendix)**; submit early by **28 Jan 2027** (3 days before 31 Jan deadline).

---

## 7. Quick Judging Positioning Check

| Judge Question | Locked, Defensible Answer |
|---|---|
| *"Did you cherry-pick cases where VeriClaim wins?"* | *"No. Our Main Holdout mirrors natural papers and was locked before final runs. Difficult failure modes are isolated in a separate Challenge Set specified by category, not model outcome."* |
| *"Where exactly does VeriClaim beat a raw LLM?"* | *"At verification — proven by our Track 1 Fair 3-Way Ablation using the exact same claims, documents, and locked model. Claim extraction is evaluated separately in Track 2."* |
| *"What if claim extraction misses an error?"* | *"Extraction is not perfect, which is why we evaluate it separately and provide interactive Custom Claims for targeted reviewer spot-checking."* |
| *"What about charts and figures?"* | *"The current PoC intentionally abstains on chart-only claims rather than guessing numeric values. Our canonical evidence layer is designed so future figure extractors plug into the same deterministic verifier."* |