"""Deterministic seeded 50/50 stratified Dev-Val / Holdout split + SHA-256 lock file."""

from __future__ import annotations

import argparse
import datetime
import json
import random
import sys
from collections import defaultdict
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmark.schema import BenchmarkDataset, BenchmarkDocument  # noqa: E402
from benchmark.validate_dataset import compute_file_sha256, validate_dataset  # noqa: E402


def lock_split(
    input_path: Path,
    out_dir: Path,
    seed: int = 42,
    require_verified: bool = True,
) -> None:
    ok, errs, stats = validate_dataset(input_path, require_human_verified=require_verified)
    if not ok:
        raise RuntimeError("Cannot lock split; validation failed:\n" + "\n".join(f" - {e}" for e in errs))

    ds = BenchmarkDataset.model_validate(json.loads(input_path.read_text(encoding="utf-8")))
    rng = random.Random(seed)

    by_stratum: dict[tuple[str, str], List[BenchmarkDocument]] = defaultdict(list)
    for doc in ds.documents:
        by_stratum[(doc.domain, doc.format)].append(doc)

    dev_docs: List[BenchmarkDocument] = []
    holdout_docs: List[BenchmarkDocument] = []
    odd_to_dev = False

    for stratum in sorted(by_stratum.keys()):
        group = list(by_stratum[stratum])
        rng.shuffle(group)
        if len(group) % 2 == 1:
            mid = (len(group) + 1) // 2 if odd_to_dev else len(group) // 2
            odd_to_dev = not odd_to_dev
        else:
            mid = len(group) // 2
        dev_docs.extend(group[:mid])
        holdout_docs.extend(group[mid:])

    today = datetime.date.today().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)

    dev_ds = BenchmarkDataset(
        benchmark_version=ds.benchmark_version,
        split="dev_val",
        locked_date=today,
        locked_model_target=ds.locked_model_target,
        documents=dev_docs,
    )
    holdout_ds = BenchmarkDataset(
        benchmark_version=ds.benchmark_version,
        split="holdout_locked",
        locked_date=today,
        locked_model_target=ds.locked_model_target,
        documents=holdout_docs,
    )

    dev_path = out_dir / "ground_truth_dev_val.json"
    holdout_path = out_dir / "ground_truth_holdout_locked.json"
    lock_path = holdout_path.with_suffix(".json.sha256")

    dev_path.write_text(dev_ds.model_dump_json(indent=2), encoding="utf-8")
    holdout_path.write_text(holdout_ds.model_dump_json(indent=2), encoding="utf-8")

    digest = compute_file_sha256(holdout_path)
    lock_path.write_text(f"{digest}  {holdout_path.name}\n", encoding="utf-8")

    print(f"Dev/Val split -> {dev_path} ({len(dev_docs)} docs, {sum(len(d.claims) for d in dev_docs)} claims)")
    print(f"Locked Holdout -> {holdout_path} ({len(holdout_docs)} docs, {sum(len(d.claims) for d in holdout_docs)} claims)")
    print(f"SHA-256 Lock -> {lock_path} ({digest[:16]}...)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Create seeded 50/50 Dev-Val & Locked Holdout splits")
    parser.add_argument("--input", required=True, help="Path to HUMAN_VERIFIED dataset JSON")
    parser.add_argument("--out-dir", default="benchmark/data")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--allow-draft", action="store_true", help="Allow locking drafts (testing only)")
    args = parser.parse_args()
    lock_split(Path(args.input), Path(args.out_dir), seed=args.seed, require_verified=not args.allow_draft)


if __name__ == "__main__":
    main()
