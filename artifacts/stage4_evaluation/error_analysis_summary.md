# VeriClaim Stage 4 — E1–E10 Error Analysis Summary (Config C: VeriClaim Full)

Total logged error/mismatch items on Locked Holdout: **4**

| Error Code | Count | Share | Description |
|---|---:|---:|---|
| `E1_PARSER` | 0 | 0.0% | Docling/Lite layout or table parsing discrepancy (merged cell, header split, OCR noise) |
| `E2_EXTRACTION` | 0 | 0.0% | Claim extraction omission or boundary truncation (Track 2 end-to-end mode) |
| `E3_RETRIEVAL` | 0 | 0.0% | Candidate table/row retrieval or cell coordinate misalignment on valid verdict |
| `E4_AMBIGUITY` | 0 | 0.0% | Multi-cell ambiguity abstention (duplicate numeric values without unique label disambiguation) |
| `E5_NUMERIC_UNIT` | 3 | 75.0% | Numeric, unit, or operator mismatch override (pp vs %, bps, exponent, inequality, rounding) |
| `E6_CONSERVATIVE_ABSTENTION` | 1 | 25.0% | Conservative abstention on valid claim (author-protection precision-first trade-off) |
| `E7_FALSE_SUPPORT` | 0 | 0.0% | Predicted SUPPORTED when ground truth is CONTRADICTED or INSUFFICIENT_EVIDENCE |
| `E8_FALSE_CONTRADICTION` | 0 | 0.0% | Predicted CONTRADICTED on a non-CONTRADICTED claim (author-protection miss) |
| `E9_FORMAT` | 0 | 0.0% | Format-specific table/span rendering discrepancy across HTML5, DOCX, or PDF |
| `E10_SCHEMA_OR_LLM` | 0 | 0.0% | LLM structured output omission or semantic misinterpretation (e.g. WEAKLY_SUPPORTED nuance) |

## Representative Root-Cause Case Studies

- **`ARXIV_1810_04805_S2A_01` (`arxiv_1810_04805`, `PDF`) — `E5_NUMERIC_UNIT`:** Expected `CONTRADICTED`, predicted `INSUFFICIENT_EVIDENCE` (`cell_match=True`, `status=OVERRIDDEN_FALSE_CONTRADICTION`). Claim states '87.4 instead of 82.1'; LLM emitted numeric_spec claimed_value=82.1 (matching verified Table 1 cell [5, 9] = 82.1), causing Rule 4 Author-Protection override to conservatively downgrade CONTRADICTED -> INSUFFICIENT_EVIDENCE.
- **`ARXIV_1908_10063_S1_07` (`arxiv_1908_10063`, `PDF`) — `E6_CONSERVATIVE_ABSTENTION`:** Expected `WEAKLY_SUPPORTED`, predicted `INSUFFICIENT_EVIDENCE` (`cell_match=False`, `status=NO_EVIDENCE_CLAIMED`). Table 2 verifies FinBERT 0.97 accuracy, but because the claim appends an unsupported intraday live-trading profit extrapolation, the pipeline conservatively abstained as INSUFFICIENT_EVIDENCE rather than WEAKLY_SUPPORTED.
