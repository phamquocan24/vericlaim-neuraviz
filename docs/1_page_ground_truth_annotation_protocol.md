# VeriClaim Stage 4 — Ground-Truth Annotation Protocol (1-Page Guide)

> **Purpose:** Guarantee reproducible, unbiased ground-truth labels for the **Two-Slice Holdout Benchmark** and **Fair 3-Way Ablation Study** before running any model evaluation.

---

## 1. Golden Rules (Anti-Bias Protocol)
1. **Annotate Blind & Freeze Early:** Complete all ground-truth labels and lock `ground_truth_holdout_locked.json` **before** running Baseline A, B, or C on the Holdout set.
2. **Never Edit Holdout to Favor VeriClaim:** Once locked, only fix objective human typos in ground truth (and log every fix in `dataset_manifest.json`).
3. **Table-Only Ground Truth:** A claim is `SUPPORTED` or `CONTRADICTED` **only** if verifiable from the document's structured tables. Claims backed solely by prose setup or figures/charts are labeled `INSUFFICIENT_EVIDENCE`.

---

## 2. Verdict Labeling Rules

| Verdict | Strict Labeling Condition |
|---|---|
| **`SUPPORTED`** | Every quantitative/comparative assertion in the claim matches the cited table cell(s) within standard rounding tolerance (`±0.05` for decimals, `±0.5` for integers), including correct unit (`pp` vs. `%`) and inequality direction (`>`, `<`). |
| **`CONTRADICTED`** | At least one quantitative value, baseline comparison, unit (`pp` vs. `%`), or direction directly conflicts with the cited table cell(s) beyond rounding tolerance. |
| **`WEAKLY_SUPPORTED`** | The core numerical value matches the table cell(s), **but** the claim adds material unverified conditions/caveats (e.g., GPU hardware, training hours, unseen test splits) not present in any table. |
| **`INSUFFICIENT_EVIDENCE`** | No table cell in the document verifies or refutes the claim (including claims referring only to figures/charts, hyperparameters in prose, or out-of-scope metrics). |

---

## 3. Two-Slice Sampling & Construction Rules

### Slice 1 — Natural Wild (~60% of claims)
- **Systematic Selection (No Cherry-Picking):** For each selected paper, extract the first 4–6 quantitative/comparative sentences appearing in the **Abstract** and **Main Results** sections verbatim (zero edits).
- Assign `slice: "natural_wild"` and `sub_slice`:
  - `1A_natural_supported`
  - `1B_natural_weakly_supported`
  - `1C_natural_insufficient`

### Slice 2 — Realistic Peer-Review Stress (~40% of claims)
- Construct each stress claim by making **one minimal, realistic perturbation** to a real sentence from the paper (never artificial math riddles):
  - `2A_subtle_contradiction`: Alter 1 digit (e.g., `41.8 → 41.0`), swap two model rows, or reverse comparison direction.
  - `2B_arithmetic_unit_trap`: Swap `pp` vs. `%` (e.g., claiming `+5.3%` relative gain when table shows `+5.3 pp`), alter scientific notation exponent (`10^18 → 10^19`), or target a duplicated cell value across rows/tables.
  - `2C_out_of_table_abstention`: Write a plausible claim about a metric/dataset not reported in the paper's tables (e.g., VRAM, kWh energy, ImageNet-1K).

---

## 4. Evidence Provenance & Human Timing
- For every non-abstention claim, record **all** required `expected_cells` (`table_id`, `page_no`, `row_label`, `col_label`, `cell_value`).
- On 3–5 representative papers (20–30 claims), use a stopwatch to record **manual verification time in seconds** from reading the claim to confirming the exact table cell(s) and arithmetic; store in `human_audit_time_sec`.