# VeriClaim Audit Report: attention_1706_03762.pdf

- **Model:** gemini-3.5-flash-lite
- **Pages:** 15 | **Tables Parsed:** 4
- **Timings:** Parse 80.1s | Audit 13.94s
- **Verdict Summary:** {"SUPPORTED":5,"CONTRADICTED":1,"WEAKLY_SUPPORTED":0,"INSUFFICIENT_EVIDENCE":2}
- **Validation Summary:** {"VERIFIED":6,"DOWNGRADED_UNVERIFIED_EVIDENCE":0,"OVERRIDDEN_NUMERIC_MISMATCH":0,"NO_EVIDENCE_CLAIMED":2}

### [SUPPORTED] C1 (Abstract)
- **Claim:** Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task, improving over the existing best results, including ensembles, by over 2 BLEU.
- **Validation Status:** `VERIFIED` (confidence: 1)
- **Explanation:** Table 2 shows Transformer (big) achieves 28.4 BLEU for EN-DE, which improves over ConvS2S Ensemble (26.36) by more than 2 BLEU.
- **Evidence (VERIFIED):** Table 2, Page 8, Row `Transformer (big)`, Col `BLEU / EN-DE`, Cell `28.4`
- **Evidence (VERIFIED):** Table 2, Page 8, Row `ConvS2S Ensemble [9]`, Col `BLEU / EN-DE`, Cell `26.36`
- **Deterministic Numeric Check:** Delta (pp) check: 28.4 - 26.36 = +2.04 pp (relative change: +7.74%); claimed 2 (|diff|=0.04, tol=0.5) -> MATCH.

### [SUPPORTED] C2 (Abstract)
- **Claim:** On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on eight GPUs.
- **Validation Status:** `VERIFIED` (confidence: 1)
- **Explanation:** Table 2 confirms Transformer (big) achieves a BLEU score of 41.8 on EN-FR.
- **Evidence (VERIFIED):** Table 2, Page 8, Row `Transformer (big)`, Col `BLEU / EN-FR`, Cell `41.8`
- **Deterministic Numeric Check:** Absolute check: claimed 41.8 vs verified cell 41.8 (|diff|=0, tol=0.05) -> MATCH.

### [SUPPORTED] C3 (6.1 Machine Translation)
- **Claim:** On the WMT 2014 English-to-German translation task, the big transformer model outperforms the best previously reported models (including ensembles) by more than 2.0 BLEU, establishing a new state-of-the-art BLEU score of 28.4.
- **Validation Status:** `VERIFIED` (confidence: 1)
- **Explanation:** Table 2 lists Transformer (big) with 28.4 BLEU on EN-DE, exceeding ConvS2S Ensemble (26.36) by more than 2.0 BLEU.
- **Evidence (VERIFIED):** Table 2, Page 8, Row `Transformer (big)`, Col `BLEU / EN-DE`, Cell `28.4`
- **Evidence (VERIFIED):** Table 2, Page 8, Row `ConvS2S Ensemble [9]`, Col `BLEU / EN-DE`, Cell `26.36`
- **Deterministic Numeric Check:** Delta (pp) check: 28.4 - 26.36 = +2.04 pp (relative change: +7.74%); claimed 2 (|diff|=0.04, tol=0.5) -> MATCH.

### [CONTRADICTED] C4 (6.1 Machine Translation)
- **Claim:** On the WMT 2014 English-to-French translation task, our big model achieves a BLEU score of 41.0, outperforming all of the previously published single models, at less than 1/4 the training cost of the previous state-of-the-art model.
- **Validation Status:** `VERIFIED` (confidence: 1)
- **Explanation:** Table 2 reports the EN-FR BLEU score for Transformer (big) as 41.8, not 41.0.
- **Evidence (VERIFIED):** Table 2, Page 8, Row `Transformer (big)`, Col `BLEU / EN-FR`, Cell `41.8`
- **Deterministic Numeric Check:** Absolute check: claimed 41 vs verified cell 41.8 (|diff|=0.8, tol=0.5) -> MISMATCH.

### [INSUFFICIENT_EVIDENCE] C5 (5.2 Hardware and Schedule)
- **Claim:** For our base models using the hyperparameters described throughout the paper, each training step took about 0.4 seconds, and we trained the base models for a total of 100,000 steps or 12 hours.
- **Validation Status:** `NO_EVIDENCE_CLAIMED` (confidence: 1)
- **Explanation:** No table provides seconds per training step or total training hours.

### [INSUFFICIENT_EVIDENCE] C6 (5.2 Hardware and Schedule)
- **Claim:** For our big models, step time was 1.0 seconds, and the big models were trained for 300,000 steps (3.5 days).
- **Validation Status:** `NO_EVIDENCE_CLAIMED` (confidence: 1)
- **Explanation:** No table provides step time for big models.

### [SUPPORTED] C7 (6.1 Machine Translation)
- **Claim:** The Transformer (base model) achieves a BLEU score of 27.3 on EN-DE with a training cost of 3.3 * 10^18 FLOPs.
- **Validation Status:** `VERIFIED` (confidence: 1)
- **Explanation:** Table 2 gives 27.3 for BLEU - EN-DE and 3.3 · 1018 for Training Cost (FLOPs) - EN-DE for Transformer (base model).
- **Evidence (VERIFIED):** Table 2, Page 8, Row `Transformer (base model)`, Col `BLEU / EN-DE`, Cell `27.3`
- **Evidence (VERIFIED):** Table 2, Page 8, Row `Transformer (base model)`, Col `Training Cost (FLOPs) / EN-DE`, Cell `3.3 · 1018`
- **Deterministic Numeric Check:** Absolute check: claimed 27.3 vs verified cell 27.3 (|diff|=0, tol=0.05) -> MATCH.

### [SUPPORTED] C8 (6.1 Machine Translation)
- **Claim:** The Transformer (big) achieves a BLEU score of 41.8 on EN-FR with a training cost of 2.3 * 10^19 FLOPs.
- **Validation Status:** `VERIFIED` (confidence: 1)
- **Explanation:** Table 2 lists 41.8 for BLEU - EN-FR and 2.3 · 1019 for Training Cost (FLOPs) - EN-FR for Transformer (big).
- **Evidence (VERIFIED):** Table 2, Page 8, Row `Transformer (big)`, Col `BLEU / EN-FR`, Cell `41.8`
- **Evidence (VERIFIED):** Table 2, Page 8, Row `Transformer (big)`, Col `Training Cost (FLOPs) / EN-FR`, Cell `2.3 · 1019`
- **Deterministic Numeric Check:** Absolute check: claimed 41.8 vs verified cell 41.8 (|diff|=0, tol=0.05) -> MATCH.

