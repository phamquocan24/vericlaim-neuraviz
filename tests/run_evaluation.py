"""Phase 6 manually verified evaluation harness for VeriClaim PoC.

Runs three controlled tests against a real arXiv scientific paper
('Attention Is All You Need', Vaswani et al., arXiv:1706.03762):

- Test A (Real scientific paper — auto-extracted claims):
  Verifies Docling PDF parsing, table extraction with cell provenance,
  and end-to-end Claim -> Evidence -> Verdict auditing.
- Test B (Controlled contradiction — ground truth: CONTRADICTED):
  Audits claims whose numbers intentionally conflict with Table 2 of the paper.
- Test C (Insufficient evidence — ground truth: INSUFFICIENT_EVIDENCE):
  Audits claims for which the paper provides no supporting table evidence.

Ground-truth establishment is recorded explicitly in the generated report.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from parser import parse_document_canonical  # noqa: E402
from pipeline import run_audit  # noqa: E402

FIXTURE_PDF = ROOT / "tests" / "fixtures" / "attention_1706_03762.pdf"
RESULTS_JSON = ROOT / "tests" / "evaluation_results.json"

# Ground truth established by direct manual inspection of Vaswani et al. (2017) Table 2:
# - Transformer (big) WMT 2014 EN-DE BLEU = 28.4, EN-FR BLEU = 41.0 (or 41.8 in text/Table 2)
# - Transformer (base) WMT 2014 EN-DE BLEU = 27.3, EN-FR BLEU = 38.1
TEST_B_CLAIMS = [
    {
        "claim": "On WMT 2014 English-to-German translation, Transformer (big) achieves 34.2 BLEU.",
        "expected_verdict": "CONTRADICTED",
        "ground_truth_rationale": "Table 2 of arXiv:1706.03762 reports 28.4 BLEU for Transformer (big) on EN-DE, not 34.2.",
    },
    {
        "claim": "On WMT 2014 English-to-German translation, Transformer (base) achieves 21.5 BLEU.",
        "expected_verdict": "CONTRADICTED",
        "ground_truth_rationale": "Table 2 reports 27.3 BLEU for Transformer (base) on EN-DE, not 21.5.",
    },
]

TEST_C_CLAIMS = [
    {
        "claim": "On the ImageNet-1K classification benchmark, Transformer (big) achieves 87.6% top-1 accuracy.",
        "expected_verdict": "INSUFFICIENT_EVIDENCE",
        "ground_truth_rationale": "arXiv:1706.03762 evaluates translation and constituency parsing; no ImageNet-1K table exists.",
    },
    {
        "claim": "Transformer (big) consumes 420 kWh of electricity during training on WMT 2014.",
        "expected_verdict": "INSUFFICIENT_EVIDENCE",
        "ground_truth_rationale": "The paper reports FLOPs and GPU-days, not kWh energy consumption.",
    },
]


def main() -> None:
    if not FIXTURE_PDF.is_file():
        raise FileNotFoundError(f"Missing fixture PDF: {FIXTURE_PDF}")

    print("Parsing arXiv PDF once with Docling...")
    canonical = parse_document_canonical(str(FIXTURE_PDF))
    print(
        f"Parsed {canonical.num_pages} pages, {canonical.num_tables} tables in {canonical.parse_time_sec}s"
    )

    print("\n=== Test A: Real arXiv PDF (auto-extracted claims) ===")
    report_a = run_audit(str(FIXTURE_PDF), canonical_doc=canonical)
    print(
        f"Model: {report_a.model_used}, Audit: {report_a.audit_time_sec}s"
    )
    print("Summary:", report_a.summary)
    print("Validation:", report_a.validation_summary)

    print("\n=== Test B: Controlled Contradictions ===")
    report_b = run_audit(
        str(FIXTURE_PDF),
        custom_claims=[x["claim"] for x in TEST_B_CLAIMS],
        canonical_doc=canonical,
    )
    b_matches = 0
    for item, audited in zip(TEST_B_CLAIMS, report_b.claims):
        ok = audited.verdict == item["expected_verdict"]
        b_matches += int(ok)
        print(
            f"  [{audited.verdict}] (expected {item['expected_verdict']}, status={audited.validation_status}) "
            f"- {audited.claim_text}"
        )

    print("\n=== Test C: Insufficient Evidence ===")
    report_c = run_audit(
        str(FIXTURE_PDF),
        custom_claims=[x["claim"] for x in TEST_C_CLAIMS],
        canonical_doc=canonical,
    )
    c_matches = 0
    for item, audited in zip(TEST_C_CLAIMS, report_c.claims):
        ok = audited.verdict == item["expected_verdict"]
        c_matches += int(ok)
        print(
            f"  [{audited.verdict}] (expected {item['expected_verdict']}, status={audited.validation_status}) "
            f"- {audited.claim_text}"
        )

    payload = {
        "fixture": FIXTURE_PDF.name,
        "test_a": {
            "num_pages": report_a.num_pages,
            "num_tables": report_a.num_tables,
            "parse_time_sec": report_a.parse_time_sec,
            "audit_time_sec": report_a.audit_time_sec,
            "model_used": report_a.model_used,
            "summary": report_a.summary,
            "validation_summary": report_a.validation_summary,
            "claims": [c.model_dump() for c in report_a.claims],
        },
        "test_b": {
            "passed": b_matches,
            "total": len(TEST_B_CLAIMS),
            "cases": [
                {
                    **item,
                    "actual_verdict": audited.verdict,
                    "validation_status": audited.validation_status,
                    "explanation": audited.explanation,
                    "evidence_refs": [e.model_dump() for e in audited.evidence_refs],
                    "numeric_check": audited.numeric_check.model_dump() if audited.numeric_check else None,
                }
                for item, audited in zip(TEST_B_CLAIMS, report_b.claims)
            ],
        },
        "test_c": {
            "passed": c_matches,
            "total": len(TEST_C_CLAIMS),
            "cases": [
                {
                    **item,
                    "actual_verdict": audited.verdict,
                    "validation_status": audited.validation_status,
                    "explanation": audited.explanation,
                    "evidence_refs": [e.model_dump() for e in audited.evidence_refs],
                }
                for item, audited in zip(TEST_C_CLAIMS, report_c.claims)
            ],
        },
    }
    RESULTS_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved evaluation report to {RESULTS_JSON}")


if __name__ == "__main__":
    main()
