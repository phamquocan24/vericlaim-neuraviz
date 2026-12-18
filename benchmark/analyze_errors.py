"""Stage 4 E1-E10 Error Taxonomy classifier helper (auto-hints for human confirmation)."""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path
from typing import Dict

E_TAXONOMY: Dict[str, str] = {
    "E1_PARSER": "Docling layout/table parsing error (merged cell, OCR noise, missing table)",
    "E2_EXTRACTION": "Claim extraction error (Track 2 only: truncated/misquoted claim)",
    "E3_RETRIEVAL": "Candidate table/row retrieval missed the target table",
    "E4_AMBIGUITY": "Multi-cell ambiguity abstention (duplicate values without clear label disambiguation)",
    "E5_NUMERIC_UNIT": "Numeric/unit/operator mismatch (pp vs %, exponent, rounding, inequality)",
    "E6_CONSERVATIVE_ABSTENTION": "Conservative abstention on valid claim (author-protection trade-off)",
    "E7_FALSE_SUPPORT": "Predicted SUPPORTED when claim is CONTRADICTED or INSUFFICIENT_EVIDENCE",
    "E8_FALSE_CONTRADICTION": "Predicted CONTRADICTED on a non-CONTRADICTED claim (author-protection miss)",
    "E9_FORMAT": "Format-specific parsing/rendering discrepancy (HTML/DOCX/PDF)",
    "E10_SCHEMA_OR_LLM": "LLM schema omission or semantic misinterpretation",
}


def suggest_error_code(row: Dict[str, str]) -> str:
    expected = row.get("expected", "")
    predicted = row.get("predicted", "")
    vstatus = row.get("validation_status", "")
    cell_match = str(row.get("cell_match", "")).lower() == "true"

    if predicted == "CONTRADICTED" and expected != "CONTRADICTED":
        return "E8_FALSE_CONTRADICTION"
    if predicted == "SUPPORTED" and expected in ("CONTRADICTED", "INSUFFICIENT_EVIDENCE"):
        return "E7_FALSE_SUPPORT"
    if vstatus == "AMBIGUOUS_EVIDENCE":
        return "E4_AMBIGUITY"
    if vstatus in ("OVERRIDDEN_NUMERIC_MISMATCH", "OVERRIDDEN_FALSE_CONTRADICTION"):
        return "E5_NUMERIC_UNIT"
    if predicted == "INSUFFICIENT_EVIDENCE" and expected != "INSUFFICIENT_EVIDENCE":
        if vstatus == "DOWNGRADED_UNVERIFIED_EVIDENCE":
            return "E1_PARSER"
        return "E6_CONSERVATIVE_ABSTENTION"
    if not cell_match:
        return "E3_RETRIEVAL"
    return "E10_SCHEMA_OR_LLM"


def analyze_csv(csv_path: Path, out_md: Path) -> None:
    if not csv_path.is_file():
        print(f"No error log found at {csv_path} (0 errors or benchmark not yet run).")
        return

    with csv_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    counts: Counter[str] = Counter()
    for r in rows:
        if not r.get("error_code_E1_to_E10") or r["error_code_E1_to_E10"] == "TODO_CLASSIFY":
            r["error_code_E1_to_E10"] = suggest_error_code(r)
        counts[r["error_code_E1_to_E10"]] += 1

    if rows:
        with csv_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    lines = [
        "# VeriClaim Stage 4 — E1–E10 Error Analysis Summary",
        "",
        f"Total logged errors: **{len(rows)}**",
        "",
        "| Error Code | Count | Description |",
        "|---|---:|---|",
    ]
    for code, desc in E_TAXONOMY.items():
        lines.append(f"| `{code}` | {counts.get(code, 0)} | {desc} |")

    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Updated {csv_path} and wrote summary -> {out_md}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Auto-hint E1-E10 taxonomy on error_analysis_log.csv")
    parser.add_argument("--csv", default="artifacts/stage4_evaluation/error_analysis_log.csv")
    parser.add_argument("--out-md", default="artifacts/stage4_evaluation/error_analysis_summary.md")
    args = parser.parse_args()
    analyze_csv(Path(args.csv), Path(args.out_md))


if __name__ == "__main__":
    main()
