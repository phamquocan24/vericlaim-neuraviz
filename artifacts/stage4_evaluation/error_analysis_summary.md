# VeriClaim Stage 4 — E1–E10 Error Analysis Summary

Total logged errors: **15**

| Error Code | Count | Description |
|---|---:|---|
| `E1_PARSER` | 0 | Docling layout/table parsing error (merged cell, OCR noise, missing table) |
| `E2_EXTRACTION` | 0 | Claim extraction error (Track 2 only: truncated/misquoted claim) |
| `E3_RETRIEVAL` | 0 | Candidate table/row retrieval missed the target table |
| `E4_AMBIGUITY` | 0 | Multi-cell ambiguity abstention (duplicate values without clear label disambiguation) |
| `E5_NUMERIC_UNIT` | 0 | Numeric/unit/operator mismatch (pp vs %, exponent, rounding, inequality) |
| `E6_CONSERVATIVE_ABSTENTION` | 13 | Conservative abstention on valid claim (author-protection trade-off) |
| `E7_FALSE_SUPPORT` | 1 | Predicted SUPPORTED when claim is CONTRADICTED or INSUFFICIENT_EVIDENCE |
| `E8_FALSE_CONTRADICTION` | 1 | Predicted CONTRADICTED on a non-CONTRADICTED claim (author-protection miss) |
| `E9_FORMAT` | 0 | Format-specific parsing/rendering discrepancy (HTML/DOCX/PDF) |
| `E10_SCHEMA_OR_LLM` | 0 | LLM schema omission or semantic misinterpretation |
