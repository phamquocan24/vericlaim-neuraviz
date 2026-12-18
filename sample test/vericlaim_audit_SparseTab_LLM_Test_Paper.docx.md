# VeriClaim Audit Report: SparseTab_LLM_Test_Paper.docx

- **Model:** gemini-3.5-flash-lite
- **Pages:** 1 | **Tables Parsed:** 2
- **Timings:** Parse 6.6s | Audit 25.64s
- **Verdict Summary:** {"SUPPORTED":6,"CONTRADICTED":0,"WEAKLY_SUPPORTED":1,"INSUFFICIENT_EVIDENCE":1}
- **Validation Summary:** {"VERIFIED":7,"DOWNGRADED_UNVERIFIED_EVIDENCE":0,"OVERRIDDEN_NUMERIC_MISMATCH":0,"NO_EVIDENCE_CLAIMED":1}

### [SUPPORTED] C1 (Abstract)
- **Claim:** On the MedTab-QA benchmark, SparseTab-LLM achieves an F1 score of 89.4%, outperforming the strongest 7B baseline (BioMistral-7B at 84.1%) by 5.3 percentage points.
- **Validation Status:** `VERIFIED` (confidence: 1)
- **Explanation:** Table 1 shows SparseTab-LLM MedTab-QA F1 is 89.4% and BioMistral-7B is 84.1%, which is an absolute difference of 5.3 percentage points.
- **Evidence (VERIFIED):** Table 1, Page 1, Row `SparseTab-LLM (Ours)`, Col `MedTab-QA F1 (%)`, Cell `89.4`
- **Evidence (VERIFIED):** Table 1, Page 1, Row `BioMistral-7B`, Col `MedTab-QA F1 (%)`, Cell `84.1`
- **Deterministic Numeric Check:** Delta (pp) check: 89.4 - 84.1 = +5.3 pp (relative change: +6.30%); claimed 5.3 (|diff|=1.155e-14, tol=0.05) -> MATCH.

### [SUPPORTED] C2 (Abstract)
- **Claim:** SparseTab-LLM reduces average inference latency to 1.42 seconds per document.
- **Validation Status:** `VERIFIED` (confidence: 1)
- **Explanation:** Table 1 confirms SparseTab-LLM latency is 1.42 s/doc.
- **Evidence (VERIFIED):** Table 1, Page 1, Row `SparseTab-LLM (Ours)`, Col `Latency (s/doc)`, Cell `1.42`
- **Deterministic Numeric Check:** Absolute check: claimed 1.42 vs verified cell 1.42 (|diff|=0, tol=0.05) -> MATCH.

### [WEAKLY_SUPPORTED] C3 (Abstract)
- **Claim:** Our model reaches 92.6% cell-grounding precision across unseen hospital evaluation reports after fine-tuning for 14 hours on four NVIDIA A100 GPUs.
- **Validation Status:** `VERIFIED` (confidence: 0.8)
- **Explanation:** Table 2 lists Cell Grounding Precision as 92.6% for Full SparseTab-LLM, but does not contain information about training duration, GPU hardware, or unseen hospital evaluation reports.
- **Evidence (VERIFIED):** Table 2, Page 1, Row `Full SparseTab-LLM`, Col `Cell Grounding Precision (%)`, Cell `92.6`
- **Deterministic Numeric Check:** Absolute check: claimed 92.6 vs verified cell 92.6 (|diff|=0, tol=0.05) -> MATCH.

### [SUPPORTED] C4 (Results and Analysis)
- **Claim:** SparseTab-LLM (7B) achieves an F1 score of 89.4% on MedTab-QA and 86.2% on BioVerify-2025.
- **Validation Status:** `VERIFIED` (confidence: 1)
- **Explanation:** Table 1 confirms SparseTab-LLM F1 scores are 89.4% on MedTab-QA and 86.2% on BioVerify-2025.
- **Evidence (VERIFIED):** Table 1, Page 1, Row `SparseTab-LLM (Ours)`, Col `MedTab-QA F1 (%)`, Cell `89.4`
- **Evidence (VERIFIED):** Table 1, Page 1, Row `SparseTab-LLM (Ours)`, Col `BioVerify-2025 F1 (%)`, Cell `86.2`
- **Deterministic Numeric Check:** Absolute check: claimed 89.4 vs verified cell 89.4 (|diff|=0, tol=0.05) -> MATCH.

### [SUPPORTED] C5 (Results and Analysis)
- **Claim:** Compared to GPT-4o-mini (87.0% F1 on MedTab-QA), SparseTab-LLM improves MedTab-QA F1 by 2.4 percentage points while running at 1.42 seconds per document.
- **Validation Status:** `VERIFIED` (confidence: 1)
- **Explanation:** Table 1 shows GPT-4o-mini MedTab-QA F1 is 87.0% and SparseTab-LLM is 89.4% (difference of 2.4 percentage points) with a latency of 1.42 s/doc.
- **Evidence (VERIFIED):** Table 1, Page 1, Row `SparseTab-LLM (Ours)`, Col `MedTab-QA F1 (%)`, Cell `89.4`
- **Evidence (VERIFIED):** Table 1, Page 1, Row `GPT-4o-mini (API)`, Col `MedTab-QA F1 (%)`, Cell `87.0`
- **Deterministic Numeric Check:** Delta (pp) check: 89.4 - 87 = +2.4 pp (relative change: +2.76%); claimed 2.4 (|diff|=5.773e-15, tol=0.05) -> MATCH.

### [SUPPORTED] C6 (Ablation Study)
- **Claim:** Removing the coordinate-indexed table encoder causes MedTab-QA F1 to drop from 89.4% to 83.7%, a decrease of 5.7 percentage points.
- **Validation Status:** `VERIFIED` (confidence: 1)
- **Explanation:** Table 2 shows Full SparseTab-LLM MedTab-QA F1 is 89.4% and w/o Coordinate Table Encoder is 83.7%, a difference of 5.7 percentage points.
- **Evidence (VERIFIED):** Table 2, Page 1, Row `Full SparseTab-LLM`, Col `MedTab-QA F1 (%)`, Cell `89.4`
- **Evidence (VERIFIED):** Table 2, Page 1, Row `w/o Coordinate Table Encoder`, Col `MedTab-QA F1 (%)`, Cell `83.7`
- **Deterministic Numeric Check:** Delta (pp) check: 83.7 - 89.4 = -5.7 pp (relative change: -6.38%); claimed 5.7 (|diff|=2.665e-15, tol=0.05) -> MATCH.

### [SUPPORTED] C7 (Ablation Study)
- **Claim:** Removing the deterministic Python numeric verifier increases the hallucination rate from 4.8% to 9.1%.
- **Validation Status:** `VERIFIED` (confidence: 1)
- **Explanation:** Table 2 shows Full SparseTab-LLM Hallucination Rate is 4.8% and w/o Python Numeric Verifier is 9.1%.
- **Evidence (VERIFIED):** Table 2, Page 1, Row `Full SparseTab-LLM`, Col `Hallucination Rate (%)`, Cell `4.8`
- **Evidence (VERIFIED):** Table 2, Page 1, Row `w/o Python Numeric Verifier`, Col `Hallucination Rate (%)`, Cell `9.1`
- **Deterministic Numeric Check:** Absolute check: claimed 9.1 vs verified cell 9.1 (|diff|=0, tol=0.05) -> MATCH.

### [INSUFFICIENT_EVIDENCE] C8 (Ablation Study)
- **Claim:** SparseTab-LLM requires only 6.4 GB of peak GPU VRAM during inference and consumes 42% less electricity than comparable 13B-parameter verification pipelines.
- **Validation Status:** `NO_EVIDENCE_CLAIMED` (confidence: 1)
- **Explanation:** No table provides data on peak GPU VRAM usage or electricity consumption.

