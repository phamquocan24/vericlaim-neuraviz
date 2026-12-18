# VeriClaim Stage 4 — Ground-Truth Annotation Guidelines

> **Golden Rule:** Annotate blind and lock `ground_truth_holdout_locked.json` (with `.sha256`) **before** running Config A, B, or C on the Holdout split. Never edit holdout labels to favor VeriClaim.

## 1. Verdict Definitions (Table-Only Ground Truth)

| Verdict | When to Apply |
| :--- | :--- |
| **`SUPPORTED`** | Every quantitative/comparative assertion matches the table cell(s) within standard rounding (`±0.05` decimals, `±0.5` integers, or table `±` uncertainty), with correct unit (`pp` vs `%`) and inequality direction (`>`, `<`, `≥`, `≤`). |
| **`CONTRADICTED`** | At least one number, baseline comparison, unit (`pp` vs `%`), exponent (`10^18` vs `10^19`), or direction conflicts with the table cell(s) beyond tolerance. |
| **`WEAKLY_SUPPORTED`** | Core number matches the table, **but** the claim adds material unverified caveats/conditions (e.g., GPU hardware, wall-clock hours, unseen splits) absent from all tables. |
| **`INSUFFICIENT_EVIDENCE`** | No table cell verifies or refutes the claim (including chart/figure-only claims, prose-only hyperparameters, or out-of-scope metrics). `expected_cells` MUST be `[]`. |

## 2. Worked Examples

1. **Inequality + Delta (`SUPPORTED`):**  
   *Claim:* "Transformer (big) achieves 28.4 BLEU on EN-DE, improving over ensembles by over 2 BLEU."  
   *Table 2:* `Transformer (big) = 28.4`, `ConvS2S Ensemble = 26.36` → `+2.04 > 2.0` → **`SUPPORTED`** (cite both cells).
2. **Real Paper Discrepancy (`CONTRADICTED`):**  
   *Claim:* "Our big model achieves 41.0 BLEU on EN-FR."  
   *Table 2:* `Transformer (big) = 41.8` → `|41.0 - 41.8| = 0.8 > 0.5` → **`CONTRADICTED`** (cite `41.8`).
3. **Percentage Points vs Relative % Trap (`CONTRADICTED`):**  
   *Claim:* "Accuracy improves by 5.0% relative over the 80.0% baseline."  
   *Table:* `80.0% → 85.0%` is `+5.0 pp` (`+6.25%` relative, not `+5.0%`) → **`CONTRADICTED`** (cite both cells).
4. **Hardware Caveat (`WEAKLY_SUPPORTED`):**  
   *Claim:* "Achieves 41.8 BLEU after training for 3.5 days on 8 P100 GPUs."  
   *Table 2:* Shows `41.8` BLEU, does NOT show `3.5 days` or `8 P100 GPUs` → **`WEAKLY_SUPPORTED`** (cite `41.8`).
5. **Chart/Figure-Only or Out-of-Table Claim (`INSUFFICIENT_EVIDENCE`):**  
   *Claim:* "As shown in Figure 3, accuracy plateaus after 50 epochs." (Not in any table) → **`INSUFFICIENT_EVIDENCE`** (`expected_cells: []`).

## 3. Workflow Commands

```powershell
# 1. Fetch open-access papers from manifest
.\.venv\Scripts\python.exe -m benchmark.fetch_papers

# 2. Generate DRAFT_UNVERIFIED candidates (never used as ground truth directly)
.\.venv\Scripts\python.exe -m benchmark.draft_annotations --manifest benchmark/dataset_manifest.json --out benchmark/data/draft_annotations.json

# 3. Human review + stopwatch timing -> HUMAN_VERIFIED
.\.venv\Scripts\python.exe -m benchmark.annotate_cli --input benchmark/data/draft_annotations.json --annotator YOUR_NAME

# 4. Lock 50/50 stratified Dev-Val & Holdout (+ SHA-256 hash)
.\.venv\Scripts\python.exe -m benchmark.lock_split --input benchmark/data/draft_annotations.json --out-dir benchmark/data --seed 42
```
