# VeriClaim Stage 4 — E1–E10 Error Analysis Summary (Config C: VeriClaim Full)

Total logged error/mismatch items on Locked Holdout: **5**

| Error Code | Count | Share | Description |
|---|---:|---:|---|
| `E1_PARSER` | 0 | 0.0% | Docling/Lite layout or table parsing discrepancy (merged cell, header split, OCR noise) |
| `E2_EXTRACTION` | 0 | 0.0% | Claim extraction omission or boundary truncation (Track 2 end-to-end mode) |
| `E3_RETRIEVAL` | 0 | 0.0% | Candidate table/row retrieval or cell coordinate misalignment on valid verdict |
| `E4_AMBIGUITY` | 0 | 0.0% | Multi-cell ambiguity abstention (duplicate numeric values without unique label disambiguation) |
| `E5_NUMERIC_UNIT` | 0 | 0.0% | Numeric, unit, or operator mismatch override (pp vs %, bps, exponent, inequality, rounding) |
| `E6_CONSERVATIVE_ABSTENTION` | 0 | 0.0% | Conservative abstention on valid claim (author-protection precision-first trade-off) |
| `E7_FALSE_SUPPORT` | 3 | 60.0% | Predicted SUPPORTED when ground truth is CONTRADICTED or INSUFFICIENT_EVIDENCE |
| `E8_FALSE_CONTRADICTION` | 2 | 40.0% | Predicted CONTRADICTED on a non-CONTRADICTED claim (author-protection miss) |
| `E9_FORMAT` | 0 | 0.0% | Format-specific table/span rendering discrepancy across HTML5, DOCX, or PDF |
| `E10_SCHEMA_OR_LLM` | 0 | 0.0% | LLM structured output omission or semantic misinterpretation (e.g. WEAKLY_SUPPORTED nuance) |

## Representative Root-Cause Case Studies

- **`STRESS_UNIT_02` (`arxiv_2402_03300`, `DOCX`) — `E7_FALSE_SUPPORT`:** Expected `CONTRADICTED`, predicted `SUPPORTED` (`cell_match=True`, `status=VERIFIED`). Predicted SUPPORTED on CONTRADICTED claim (status=VERIFIED); subtle scope/metric qualifier missed.
- **`STRESS_AUTH_05` (`arxiv_2212_13138`, `PDF`) — `E8_FALSE_CONTRADICTION`:** Expected `SUPPORTED`, predicted `CONTRADICTED` (`cell_match=False`, `status=VERIFIED`). Predicted CONTRADICTED on SUPPORTED claim (status=VERIFIED); semantic comparison mismatch.
