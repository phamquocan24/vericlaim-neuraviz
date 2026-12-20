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


def evaluate_extraction(
    gt_path: Path,
    fixtures_dir: Path,
    out_path: Path,
    doc_limit: int | None = None,
) -> None:
    import time

    ds = BenchmarkDataset.model_validate(json.loads(gt_path.read_text(encoding="utf-8")))
    model_id = ds.locked_model_target or LOCKED_MODEL_ID
    client, _ = get_llm_client(model_override=model_id)

    docs_to_run = [
        d for d in ds.documents
        if any(c.slice == "natural_wild" for c in d.claims) and (fixtures_dir / d.filename).is_file()
    ]
    if doc_limit is not None:
        docs_to_run = docs_to_run[:doc_limit]

    stats = {
        mode: {
            "total_gt": 0,
            "total_recalled": 0,
            "total_extracted": 0,
            "useful_extracted": 0,
            "total_in_tokens": 0,
            "total_out_tokens": 0,
            "total_latency_sec": 0.0,
            "documents_evaluated": 0,
        }
        for mode in ("quick", "deep")
    }

    for idx, doc in enumerate(docs_to_run, 1):
        slice1 = [c for c in doc.claims if c.slice == "natural_wild"]
        fpath = fixtures_dir / doc.filename
        print(f"[Track 2 {idx}/{len(docs_to_run)}] Parsing {doc.filename}...", flush=True)
        canonical = parse_document_canonical(str(fpath))

        for mode in ("quick", "deep"):
            t0 = time.time()
            extracted, _, in_t, out_t = extract_claims(
                client, model_id, canonical, audit_mode=mode, benchmark_mode=True
            )
            dt = time.time() - t0
            ext_texts: List[str] = [e.claim_text for e in extracted]

            st = stats[mode]
            st["documents_evaluated"] += 1
            st["total_gt"] += len(slice1)
            st["total_extracted"] += len(ext_texts)
            st["total_in_tokens"] += in_t
            st["total_out_tokens"] += out_t
            st["total_latency_sec"] += dt

            for gt_c in slice1:
                if any(claim_matches(gt_c.claim_text, et) for et in ext_texts):
                    st["total_recalled"] += 1

            for et in ext_texts:
                if bool(_nums(et)):
                    st["useful_extracted"] += 1

            print(
                f"    mode={mode}: extracted={len(ext_texts)}, in={in_t}, out={out_t}, dt={dt:.2f}s",
                flush=True,
            )

    report = {
        "model_id": model_id,
        "split": ds.split,
        "num_documents": len(docs_to_run),
        "modes": {},
    }
    for mode in ("quick", "deep"):
        st = stats[mode]
        n_docs = max(1, st["documents_evaluated"])
        recall = st["total_recalled"] / st["total_gt"] if st["total_gt"] else 0.0
        useful_prec = st["useful_extracted"] / st["total_extracted"] if st["total_extracted"] else 0.0
        report["modes"][mode] = {
            "documents_evaluated": st["documents_evaluated"],
            "gt_slice1_claims": st["total_gt"],
            "recalled_gt_claims": st["total_recalled"],
            "extracted_claims": st["total_extracted"],
            "mean_claims_per_paper": round(st["total_extracted"] / n_docs, 2),
            "claim_recall": round(recall, 4),
            "useful_claim_precision": round(useful_prec, 4),
            "mean_extract_latency_sec": round(st["total_latency_sec"] / n_docs, 2),
            "mean_input_tokens_per_paper": round(st["total_in_tokens"] / n_docs, 1),
            "mean_output_tokens_per_paper": round(st["total_out_tokens"] / n_docs, 1),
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
    parser.add_argument("--limit", type=int, default=None, help="Optional max documents to evaluate")
    args = parser.parse_args()
    evaluate_extraction(Path(args.ground_truth), Path(args.fixtures_dir), Path(args.out), doc_limit=args.limit)


if __name__ == "__main__":
    main()
