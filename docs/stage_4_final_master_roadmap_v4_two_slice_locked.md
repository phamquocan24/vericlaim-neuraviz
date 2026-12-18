# VeriClaim — NeuraViz AI Challenge 2026–27
## Stage 4 Final Master Roadmap (v4 — Two-Slice Holdout & Locked Execution)

**Status:** Finalist — Stage 4 *(Execution Locked: 18 December 2026)*  
**Official Final Deadline:** 31 January 2027 *(Internal Submission Target: 28 January 2027)*  
**Remaining Window:** 6 weeks (`18 Dec 2026 → 28 Jan 2027`)  
**Prize Pool:** ₹1,50,000 across 8 winners (1st ₹50,000 · 2nd ₹30,000 · 3rd ₹20,000 · 4th–8th ₹10,000 each)  
**Baseline:** VeriClaim v0.4.0 · Web UI + Chrome Side Panel · 18/18 `pytest` passing  
**Core Thesis:** `Scientific Document → Claim → Exact Evidence → Deterministic Verification → Traceable Verdict`

---

## 0. Executive Objective & Official Portal Mapping

Stage 4 is **not** about building a production SaaS platform. It is about proving — with clean, reproducible experimental evidence — that **separating LLM semantic reasoning from deterministic programmatic verification produces measurably more trustworthy scientific audits than pure LLMs**.

> **Operating Rule:** Stop expanding scope. Lock this methodology and execute. Reliability before breadth; ground-truth quality before raw dataset size; measured ablation results before marketing.

| Official Stage 4 Portal Requirement | Portal Constraint | VeriClaim Deliverable |
|---|---|---|
| **Final Summary** *(Required)* | ≤ **5,000 characters**: what it does, **what improved since Stage 3**, key results, Responsible AI (**privacy, fairness, risks**). | 4-part structured summary (~4,400–4,700 chars) mirroring the portal prompt verbatim. |
| **Final Documents** *(Required)* | Up to **3 files** (`PDF/DOC/DOCX`), **20 MB combined**; slides exported as **PDF**. | File 1: Final Technical Report PDF (<7 MB) · File 2: Pitch Deck PDF (<6 MB) · File 3: Evaluation & Reproducibility Appendix PDF (<5 MB) → **<18 MB total**. |
| **Demo Link** *(Optional → High Leverage)* | Short demo video (YouTube Unlisted / Google Drive public view / Loom). | Crisp **3–4 min 1080p walkthrough video** (YouTube Unlisted + Drive backup) with English narration & subtitles. *(Separate 5–8 min live script kept only for finalist interview backup.)* |
| **Official Stage 4 Focus** | Working PoC, measurable results, **lessons learned**, Responsible AI (transparency, privacy, fairness, safety, accountability, human oversight). | Dedicated **Stage 3→4 Delta**, **Fair 3-Way Ablation (Two-Slice Holdout)**, **Responsible AI (Fairness, Robustness & Author Protection)**, and **Lessons Learned** sections. |

---

## 1. Execution Priority Tiers (Cut-Scope Guardrail)

If execution slips around **10–15 January 2027**, cut from **Tier D → Tier B** without touching **Tier A** or **Tier C**:

| Tier | Scope | Items |
|---|---|---|
| **Tier A — Must Ship** *(Top-8 Floor + #1 Core)* | Non-negotiable | Baseline lock (`stage4-baseline`) · Locked model version · Manually verified Dev/Val/Holdout benchmark (**Two-Slice 60/40**) · **Fair 3-Way Ablation Study** · Verifier hardening · Distinct failure-mode regression tests · **3–4 min Demo Video** · 3 PDFs + Final Summary |
| **Tier B — Strong Differentiator** *(Top-3 / #1 Lift)* | High leverage | Layered candidate evidence retrieval · Multi-cell ambiguity guardrail · Quick Scan vs. Deep Audit modes · `E1–E10` Error Taxonomy · Timed **Human Manual Audit Time** reference · Token/latency + estimated cost metrics |
| **Tier C — Responsible AI** *(Portal Required)* | Non-negotiable | **Fairness, Robustness & Author Protection** (false-contradiction control, no automated misconduct labels, marginal domain & format disaggregation) · Privacy (`DELETE /api/cleanup`, secret isolation) · Security regression fixtures (prompt injection, XSS, SSRF, paywall) |
| **Tier D — Stretch** *(Strictly Off Critical Path)* | Do NOT delay Tier A–C | Scoped Chart/Figure VLM pilot (Default: **Strategy A — explicit, honest abstention on chart-only claims**) · External integrations (Zotero/Overleaf/Word remain in Product Roadmap only) |

---

## 2. Centerpiece Scientific Argument (The Table That Wins #1)

All Stage 4 engineering exists to populate **one decisive, reproducible table** on the locked holdout set, reported across **Overall Holdout**, **Slice 1 (Natural Wild — 60%)**, and **Slice 2 (Audit Stress — 40%)**:

| System Configuration | Evidence Grounding Precision | False-Contradiction Rate ↓ | Numeric Error Rate ↓ | Abstention Precision | Macro-F1 |
|---|---:|---:|---:|---:|---:|
| **A — Pure LLM** *(Claim + raw document text/context)* | *Measured* | *Measured* | *Measured* | *Measured* | *Measured* |
| **B — LLM + Structured Tables** *(Claim + Docling canonical tables)* | *Measured* | *Measured* | *Measured* | *Measured* | *Measured* |
| **C — VeriClaim Full** *(Claim + candidate retrieval + Docling tables + cell validation + Python verifier)* | *Measured* | *Measured* | *Measured* | *Measured* | *Measured* |

> **Hard Methodological Rule (Fair Comparison Protocol):**
> Configurations A, B, and C MUST run on the **EXACT SAME**:
> 1. Ground-truth claim set (eliminates claim-extraction variance as a confounder)
> 2. Source documents (locked holdout split)
> 3. Locked Gemini model ID & decoding parameters (`temperature = 0.0`)
> 4. Verdict vocabulary (`SUPPORTED`, `CONTRADICTED`, `WEAKLY_SUPPORTED`, `INSUFFICIENT_EVIDENCE`)
> 5. Scoring script (`run_benchmark.py`)

---

## 3. Two-Slice Holdout Benchmark Design (P1)

### 3.1 Sizing (Hard Rule: Annotation Quality > Raw Volume)
- **Minimum Acceptable:** **15 papers / ~100 manually verified claims**
- **Strong Target:** **18–20 papers / ~120–150 manually verified claims**
- **Stretch (only if Week 2 finishes early):** **25+ papers / 180+ verified claims**

### 3.2 Two-Slice Composition (Locked Before Any Tuning)
To eliminate both *benchmark-gaming accusations* and *trivial-dataset ceilings*, the Holdout (~50% of total claims) is explicitly split and reported by slice:

- **Slice 1 — Natural Wild (~60%):** Extracted systematically from Abstract and Results sections without editing:
  - `1A. Natural Supported (~40%)`: direct matches, multi-cell comparisons, inequalities (`>`, `<`).
  - `1B. Natural Weakly Supported (~10%)`: main number matches table, but prose adds non-tabular hardware/runtime caveats.
  - `1C. Natural Insufficient Evidence (~10%)`: claims whose evidence lives only in figures/charts or prose setup.
- **Slice 2 — Realistic Peer-Review Stress (~40%):** Minimal 1-parameter perturbations of real claims reflecting actual peer-review failure modes:
  - `2A. Subtle Contradictions (~17%)`: 1-digit transcription mismatch (like `41.0` vs `41.8`), swapped row/model, reversed direction.
  - `2B. Arithmetic, Unit & Multi-Cell Traps (~14%)`: `pp` vs. `%` confusion, scientific notation (`10^18`), `±` tolerances, duplicated table values.
  - `2C. Out-of-Table Abstention Traps (~9%)`: plausible metric/dataset claims absent from all tables (tests hallucination downgrade).

### 3.3 Marginal Disaggregation (No Forced 3×3 Grid)
- **Domains (3):** AI/ML & NLP · Biomedical/Clinical · Finance/Economics.
- **Formats (3):** Native 2-column/complex PDF · HTML/HTML5 · DOCX *(plus 2–3 noisy/scanned or dense multi-header layouts)*.
- Report performance **marginally** by domain and by format. Never claim full 9-cell statistical parity when per-cell counts are small.

### 3.4 Human Audit Time & Operational Metrics
- **Human Audit Time Reference:** Time manual verification on 3–5 representative papers (20–30 claims) to report **median manual time per claim/paper** vs. **VeriClaim audit time** (report *only* measured timings).
- **Operational Metrics:** Primary = token usage + cold/cached parse latency + audit latency; Secondary = estimated API cost (`$/paper`).

---

## 4. Technical Upgrades & Responsible AI (P2–P6)

- **P2 — Layered Retrieval & Verifier v2:**
  - Lexical + structural candidate table/row filtering before Gemini reasoning.
  - **Multi-cell disambiguation:** score row + column + caption alignment; **abstain** when ambiguous.
  - **Extended numeric checks:** inequalities (`>`, `<`, `≥`, `≤`), `≈`, `±`, negative deltas, missing tokens (`—`, `N/A`), strict `pp` vs. `%` separation.
  - **Modes:** Quick Scan (8–12 claims), Deep Audit (section-batched), and Custom Claims.
  - **Regression Tests:** Cover every distinct failure mode in `pytest` (quality over arbitrary test count).
- **P3 — Responsible AI: Fairness, Robustness & Author Protection:**
  - *Author Protection:* Conservative abstention on OCR noise/ambiguity; low **False-Contradiction Rate**; never auto-label *"fraud"* or *"misconduct"*; human reviewer remains final decision-maker.
  - *Privacy & Security:* `DELETE /api/cleanup`, server-side secret isolation, prompt-injection delimiters, XSS escaping, SSRF/paywall/size/page guardrails.
- **P4 — Chart/Figure Policy:** Locked default is **Strategy A (Safe Abstention)**; Chart VLM is strictly off critical path (Tier D).
- **P5 — Error Analysis (`E1–E10`) & Lessons Learned:** Categorize every holdout error (`E1` Parser · `E2` Extraction · `E3` Retrieval · `E4` Ambiguity · `E5` Numeric/Unit · `E6` Correct Abstention · `E7` False Support · `E8` False Contradiction · `E9` Format · `E10` Schema) and synthesize 4–5 evidence-backed Lessons Learned.
- **P6 — 3–4 Min Demo Video:** Local deterministic fixtures → `41.0` vs `41.8` hook → Chrome Side Panel 1-click audit (`SUPPORTED` / `CONTRADICTED` / `INSUFFICIENT_EVIDENCE`) → Multi-format HTML5/DOCX → Responsible AI guardrails & cleanup → 3-Way Ablation chart & closing thesis.

---

## 5. Six-Week Execution Schedule (`18 Dec 2026 → 28 Jan 2027`)

| Week | Dates | Primary Focus | Exit Artifacts |
|---|---|---|---|
| **Week 1** | 18 Dec – 24 Dec 2026 | **P0 Baseline Lock & Harness:** Pin single Gemini model in `config.py`, tag `stage4-baseline`, adapt `run_benchmark.py` to your `pipeline.py` & `verifier.py`. | `stage4-baseline` tag, locked `config.py`, working `run_benchmark.py`. |
| **Week 2** | 25 Dec – 31 Dec 2026 | **P1 Benchmark Curation:** Curate 15–20 papers, annotate 100–150 claims using `annotation_guidelines.md`, freeze **Two-Slice Holdout (~50%)**, record manual audit time, run Dev/Val baselines. | `dataset_manifest.json`, `ground_truth_dev_val.json`, `ground_truth_holdout_locked.json`. |
| **Week 3** | 01 Jan – 07 Jan 2027 | **P2 Retrieval & Verifier v2:** Implement candidate retrieval, multi-cell ambiguity guardrail, inequality/range checks, Quick/Deep modes, failure-mode `pytest` tests. | Upgraded `verifier.py` & `pipeline.py`, verified uplift on Dev/Val. |
| **Week 4** | 08 Jan – 14 Jan 2027 | **P3 Robustness, Responsible AI & Code Freeze:** Multi-format stress tests, security fixtures, Chrome Side Panel polish, **Code Freeze** (drop unfinished Tier B/D items). | Frozen codebase ready for final holdout run. |
| **Week 5** | 15 Jan – 21 Jan 2027 | **Locked Holdout Run & Demo Video:** Run **Fair 3-Way Ablation** once on locked Holdout, run `E1–E10` Error Analysis, generate plots, record & upload **3–4 min Demo Video**. | `ablation_results.json`, `error_analysis_log.csv`, 4 plots, verified video link. |
| **Week 6** | 22 Jan – 28 Jan 2027 | **Final Package & Early Submit:** Final Report PDF (LaTeX), Pitch Deck PDF (10–12 slides), Evaluation Appendix PDF (<20 MB total), ≤ 5,000-char Final Summary; submit by **28 Jan**. | Complete portal submission + `stage4-final` Git tag. |