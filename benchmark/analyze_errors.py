"""Stage 4 E1-E10 Error Taxonomy classifier and JSON/Markdown summary builder."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

E_TAXONOMY: Dict[str, str] = {
    "E1_PARSER": "Docling/Lite layout or table parsing discrepancy (merged cell, header split, OCR noise)",
    "E2_EXTRACTION": "Claim extraction omission or boundary truncation (Track 2 end-to-end mode)",
    "E3_RETRIEVAL": "Candidate table/row retrieval or cell coordinate misalignment on valid verdict",
    "E4_AMBIGUITY": "Multi-cell ambiguity abstention (duplicate numeric values without unique label disambiguation)",
    "E5_NUMERIC_UNIT": "Numeric, unit, or operator mismatch override (pp vs %, bps, exponent, inequality, rounding)",
    "E6_CONSERVATIVE_ABSTENTION": "Conservative abstention on valid claim (author-protection precision-first trade-off)",
    "E7_FALSE_SUPPORT": "Predicted SUPPORTED when ground truth is CONTRADICTED or INSUFFICIENT_EVIDENCE",
    "E8_FALSE_CONTRADICTION": "Predicted CONTRADICTED on a non-CONTRADICTED claim (author-protection miss)",
    "E9_FORMAT": "Format-specific table/span rendering discrepancy across HTML5, DOCX, or PDF",
    "E10_SCHEMA_OR_LLM": "LLM structured output omission or semantic misinterpretation (e.g. WEAKLY_SUPPORTED nuance)",
}


def suggest_error_code_and_cause(row: Dict[str, str]) -> tuple[str, str]:
    expected = row.get("expected", "")
    predicted = row.get("predicted", "")
    vstatus = row.get("validation_status", "")
    fmt = (row.get("format", "") or "").lower()
    cell_match = str(row.get("cell_match", "")).lower() == "true"

    if vstatus == "LLM_MISSING_ITEM_E10":
        return "E10_SCHEMA_OR_LLM", "LLM omitted claim_id item from structured batch verification response."
    if predicted == "CONTRADICTED" and expected != "CONTRADICTED":
        return (
            "E8_FALSE_CONTRADICTION",
            f"Predicted CONTRADICTED on {expected} claim (status={vstatus}); semantic comparison mismatch.",
        )
    if predicted == "SUPPORTED" and expected in ("CONTRADICTED", "INSUFFICIENT_EVIDENCE"):
        return (
            "E7_FALSE_SUPPORT",
            f"Predicted SUPPORTED on {expected} claim (status={vstatus}); subtle scope/metric qualifier missed.",
        )
    if vstatus == "AMBIGUOUS_EVIDENCE":
        return (
            "E4_AMBIGUITY",
            "Verifier triggered AMBIGUOUS_EVIDENCE safety abstention due to tied duplicate cell values.",
        )
    if vstatus in ("OVERRIDDEN_NUMERIC_MISMATCH", "OVERRIDDEN_FALSE_CONTRADICTION"):
        return (
            "E5_NUMERIC_UNIT",
            f"Deterministic Python numeric verifier applied {vstatus} on multi-value/unit comparison.",
        )
    if predicted == "INSUFFICIENT_EVIDENCE" and expected != "INSUFFICIENT_EVIDENCE":
        if vstatus == "DOWNGRADED_UNVERIFIED_EVIDENCE":
            if fmt in ("html", "docx"):
                return (
                    "E9_FORMAT",
                    f"Cited cell downgraded on {fmt.upper()} table span/formatting difference ({vstatus}).",
                )
            return (
                "E1_PARSER",
                "Cited cell text differed from parsed canonical cell surface, triggering conservative downgrade.",
            )
        return (
            "E6_CONSERVATIVE_ABSTENTION",
            f"Conservative abstention (NO_EVIDENCE_CLAIMED) on {expected} claim rather than guessing.",
        )
    if expected != predicted and {expected, predicted} <= {"SUPPORTED", "WEAKLY_SUPPORTED"}:
        return (
            "E10_SCHEMA_OR_LLM",
            f"Nuance boundary between {expected} and {predicted} (tabular number verified; prose caveat weighting).",
        )
    if not cell_match:
        return (
            "E3_RETRIEVAL",
            f"Verdict {predicted} vs {expected}, but cited cell/label differed from expected canonical coordinate.",
        )
    return "E10_SCHEMA_OR_LLM", f"Semantic classification difference ({predicted} vs {expected}, status={vstatus})."


def analyze_csv(csv_path: Path, out_md: Path, out_json: Path | None = None) -> Dict[str, Any]:
    rows: List[Dict[str, str]] = []
    if csv_path.is_file():
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))

    counts: Counter[str] = Counter()
    for r in rows:
        code, cause = suggest_error_code_and_cause(r)
        if not r.get("error_code_E1_to_E10") or r["error_code_E1_to_E10"] == "TODO_CLASSIFY":
            r["error_code_E1_to_E10"] = code
        if not (r.get("root_cause") or "").strip():
            r["root_cause"] = cause
        counts[r["error_code_E1_to_E10"]] += 1

    if rows:
        with csv_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    lines = [
        "# VeriClaim Stage 4 — E1–E10 Error Analysis Summary (Config C: VeriClaim Full)",
        "",
        f"Total logged error/mismatch items on Locked Holdout: **{len(rows)}**",
        "",
        "| Error Code | Count | Share | Description |",
        "|---|---:|---:|---|",
    ]
    total_err = max(1, len(rows))
    taxonomy_rows = []
    for code, desc in E_TAXONOMY.items():
        cnt = counts.get(code, 0)
        share = (cnt / total_err * 100.0) if rows else 0.0
        lines.append(f"| `{code}` | {cnt} | {share:.1f}% | {desc} |")
        taxonomy_rows.append(
            {
                "code": code,
                "count": cnt,
                "share_pct": round(share, 1),
                "description": desc,
            }
        )

    # Concrete representative case studies (up to 4 distinct error codes)
    exemplars: List[Dict[str, str]] = []
    seen_codes: set[str] = set()
    for r in rows:
        c = r["error_code_E1_to_E10"]
        if c not in seen_codes:
            seen_codes.add(c)
            exemplars.append(r)
        if len(exemplars) >= 4:
            break

    if exemplars:
        lines.extend(["", "## Representative Root-Cause Case Studies", ""])
        for ex in exemplars:
            lines.append(
                f"- **`{ex['claim_id']}` (`{ex['document_id']}`, `{ex.get('format', '').upper()}`) — `{ex['error_code_E1_to_E10']}`:** "
                f"Expected `{ex['expected']}`, predicted `{ex['predicted']}` (`cell_match={ex['cell_match']}`, "
                f"`status={ex['validation_status']}`). {ex['root_cause']}"
            )

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    summary_payload: Dict[str, Any] = {
        "total_errors": len(rows),
        "counts": {code: counts.get(code, 0) for code in E_TAXONOMY},
        "taxonomy": taxonomy_rows,
        "all_rows": rows,
        "exemplars": exemplars,
    }
    json_target = out_json or out_md.with_suffix(".json")
    json_target.write_text(json.dumps(summary_payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Updated {csv_path} ({len(rows)} rows, 0 TODO_CLASSIFY) and wrote -> {out_md} & {json_target}")
    return summary_payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Classify E1-E10 taxonomy on error_analysis_log.csv")
    parser.add_argument("--csv", default="artifacts/stage4_evaluation/error_analysis_log.csv")
    parser.add_argument("--out-md", default="artifacts/stage4_evaluation/error_analysis_summary.md")
    parser.add_argument("--out-json", default="artifacts/stage4_evaluation/error_analysis_summary.json")
    args = parser.parse_args()
    analyze_csv(Path(args.csv), Path(args.out_md), Path(args.out_json))


if __name__ == "__main__":
    main()
