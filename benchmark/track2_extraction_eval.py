"""Track 2 Evaluation: Claim Extraction Recall & Useful-Claim Precision (Quick Scan vs. Deep Audit)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import List, Set

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmark.schema import BenchmarkDataset  # noqa: E402
from config import LOCKED_MODEL_ID, get_llm_client  # noqa: E402
from parser import parse_document_canonical  # noqa: E402
from pipeline import extract_claims  # noqa: E402

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_WORD_RE = re.compile(r"[a-z0-9]{3,}")


def _tokens(text: str) -> Set[str]:
    return set(_WORD_RE.findall(text.lower()))


def _nums(text: str) -> Set[str]:
    return set(_NUM_RE.findall(text.replace(",", "")))


def claim_matches(gt_text: str, ext_text: str) -> bool:
    """True if extracted claim overlaps strongly on both numbers and domain tokens."""
    gt_n, ext_n = _nums(gt_text), _nums(ext_text)
    num_ok = bool(gt_n & ext_n) if gt_n else True
    gt_t, ext_t = _tokens(gt_text), _tokens(ext_text)
    if not gt_t or not ext_t:
        return False
    jaccard = len(gt_t & ext_t) / max(1, len(gt_t | ext_t))
    return num_ok and jaccard >= 0.28


def evaluate_extraction(gt_path: Path, fixtures_dir: Path, out_path: Path) -> None:
    ds = BenchmarkDataset.model_validate(json.loads(gt_path.read_text(encoding="utf-8")))
    model_id = ds.locked_model_target or LOCKED_MODEL_ID
    client, _ = get_llm_client(model_override=model_id)

    report = {"model_id": model_id, "split": ds.split, "modes": {}}

    for mode in ("quick", "deep"):
        total_gt = 0
        total_recalled = 0
        total_extracted = 0
        useful_extracted = 0

        for doc in ds.documents:
            slice1 = [c for c in doc.claims if c.slice == "natural_wild"]
            if not slice1:
                continue
            fpath = fixtures_dir / doc.filename
            if not fpath.is_file():
                continue

            canonical = parse_document_canonical(str(fpath))
            extracted, _, _, _ = extract_claims(client, model_id, canonical, audit_mode=mode, benchmark_mode=True)
            ext_texts: List[str] = [e.claim_text for e in extracted]

            total_gt += len(slice1)
            total_extracted += len(ext_texts)

            for gt_c in slice1:
                if any(claim_matches(gt_c.claim_text, et) for et in ext_texts):
                    total_recalled += 1

            for et in ext_texts:
                if bool(_nums(et)):
                    useful_extracted += 1

        recall = total_recalled / total_gt if total_gt else 0.0
        useful_prec = useful_extracted / total_extracted if total_extracted else 0.0
        report["modes"][mode] = {
            "gt_slice1_claims": total_gt,
            "extracted_claims": total_extracted,
            "claim_recall": round(recall, 4),
            "useful_claim_precision": round(useful_prec, 4),
        }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved Track 2 extraction evaluation -> {out_path}")
    print(json.dumps(report, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Track 2 Claim Extraction (Quick vs Deep)")
    parser.add_argument("--ground-truth", required=True)
    parser.add_argument("--fixtures-dir", default="benchmark/papers")
    parser.add_argument("--out", default="artifacts/stage4_evaluation/track2_extraction.json")
    args = parser.parse_args()
    evaluate_extraction(Path(args.ground_truth), Path(args.fixtures_dir), Path(args.out))


if __name__ == "__main__":
    main()
