"""Validator for Stage 4 ground-truth benchmark datasets (schema, provenance, lock hash)."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmark.schema import BenchmarkDataset  # noqa: E402


def compute_file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_lock_hash(dataset_path: Path) -> Tuple[bool, str]:
    lock_file = dataset_path.with_suffix(dataset_path.suffix + ".sha256")
    if not lock_file.is_file():
        return False, f"Missing lock hash file: {lock_file.name}"
    expected = lock_file.read_text(encoding="utf-8").strip().split()[0]
    actual = compute_file_sha256(dataset_path)
    if expected != actual:
        return False, f"Lock hash mismatch! Expected {expected[:12]}..., got {actual[:12]}..."
    return True, f"Lock hash verified ({actual[:12]}...)"


def validate_dataset(
    dataset_path: Path,
    require_human_verified: bool = False,
    check_lock: bool = False,
) -> Tuple[bool, List[str], dict]:
    errors: List[str] = []
    raw = json.loads(dataset_path.read_text(encoding="utf-8"))
    ds = BenchmarkDataset.model_validate(raw)

    if check_lock:
        ok, msg = verify_lock_hash(dataset_path)
        if not ok:
            errors.append(msg)

    seen_claim_ids: set[str] = set()
    verdict_counts: Counter[str] = Counter()
    slice_counts: Counter[str] = Counter()
    domain_counts: Counter[str] = Counter()
    format_counts: Counter[str] = Counter()
    unverified_ids: List[str] = []
    timed_count = 0

    for doc in ds.documents:
        for c in doc.claims:
            if c.claim_id in seen_claim_ids:
                errors.append(f"Duplicate claim_id: {c.claim_id}")
            seen_claim_ids.add(c.claim_id)

            verdict_counts[c.expected_verdict] += 1
            slice_counts[c.slice] += 1
            domain_counts[doc.domain] += 1
            format_counts[doc.format] += 1

            if c.human_audit_time_sec is not None:
                timed_count += 1

            if c.expected_verdict != "INSUFFICIENT_EVIDENCE" and not c.expected_cells:
                errors.append(
                    f"{c.claim_id}: expected_verdict={c.expected_verdict} requires >=1 expected_cells."
                )
            if c.expected_verdict == "INSUFFICIENT_EVIDENCE" and c.expected_cells:
                errors.append(
                    f"{c.claim_id}: INSUFFICIENT_EVIDENCE should have empty expected_cells."
                )

            if c.annotation_status != "HUMAN_VERIFIED":
                unverified_ids.append(c.claim_id)

    if require_human_verified and unverified_ids:
        errors.append(
            f"{len(unverified_ids)} claim(s) are not HUMAN_VERIFIED (e.g. {unverified_ids[:5]}). "
            "Complete human annotation before running locked holdout evaluation."
        )

    total_claims = len(seen_claim_ids)
    stats = {
        "split": ds.split,
        "locked_model_target": ds.locked_model_target,
        "num_documents": len(ds.documents),
        "num_claims": total_claims,
        "human_verified": total_claims - len(unverified_ids),
        "draft_unverified": len(unverified_ids),
        "timed_claims": timed_count,
        "verdicts": dict(verdict_counts),
        "slices": dict(slice_counts),
        "domains": dict(domain_counts),
        "formats": dict(format_counts),
    }
    return len(errors) == 0, errors, stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate a Stage 4 ground-truth benchmark JSON file.")
    parser.add_argument("--file", required=True, help="Path to ground_truth JSON")
    parser.add_argument("--require-verified", action="store_true", help="Fail if any claim is DRAFT_UNVERIFIED")
    parser.add_argument("--check-lock", action="store_true", help="Verify .sha256 lock file integrity")
    args = parser.parse_args()

    ok, errors, stats = validate_dataset(
        Path(args.file),
        require_human_verified=args.require_verified,
        check_lock=args.check_lock,
    )
    print(json.dumps(stats, indent=2))
    if errors:
        print("\nVALIDATION FAILED:")
        for e in errors:
            print(" -", e)
        sys.exit(1)
    print("\nVALIDATION PASSED.")


if __name__ == "__main__":
    main()
