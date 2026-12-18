"""Interactive human-in-the-loop annotation CLI with built-in stopwatch for human_audit_time_sec."""

from __future__ import annotations

import argparse
import datetime
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmark.schema import BenchmarkDataset, ExpectedCell  # noqa: E402

VALID_VERDICTS = ("SUPPORTED", "CONTRADICTED", "WEAKLY_SUPPORTED", "INSUFFICIENT_EVIDENCE")


def annotate_interactive(input_path: Path, annotator: str, timed: bool = True) -> None:
    ds = BenchmarkDataset.model_validate(json.loads(input_path.read_text(encoding="utf-8")))
    updated = 0

    for doc in ds.documents:
        for claim in doc.claims:
            if claim.annotation_status == "HUMAN_VERIFIED":
                continue

            print("\n" + "=" * 78)
            print(f"Doc: {doc.document_id} ({doc.filename}) | Domain: {doc.domain} | Format: {doc.format}")
            print(f"Claim [{claim.claim_id}] ({claim.slice} / {claim.sub_slice}) — Section: {claim.section}")
            print(f"Text: {claim.claim_text}")
            print(f"Draft verdict: {claim.expected_verdict}")
            print("Draft cells:", [c.model_dump() for c in claim.expected_cells])
            print("=" * 78)

            t0 = time.monotonic()
            cmd = input("[a]ccept / [v]erdict change / [c]lear cells / [+]add cell / [s]kip / [q]uit > ").strip().lower()
            if cmd == "q":
                break
            if cmd == "s":
                continue

            if cmd == "v":
                print("Options:", ", ".join(VALID_VERDICTS))
                nv = input("New verdict > ").strip().upper()
                if nv in VALID_VERDICTS:
                    claim.expected_verdict = nv  # type: ignore[assignment]
                    if nv == "INSUFFICIENT_EVIDENCE":
                        claim.expected_cells = []
            elif cmd == "c":
                claim.expected_cells = []
            elif cmd == "+":
                tid = input("  table_id (e.g. Table 2) > ").strip()
                pg = int(input("  page_no (int) > ").strip() or "1")
                rl = input("  row_label > ").strip()
                cl = input("  col_label > ").strip()
                cv = input("  cell_value > ").strip()
                claim.expected_cells.append(
                    ExpectedCell(table_id=tid, page_no=pg, row_label=rl, col_label=cl, cell_value=cv)
                )

            note = input("Rationale (Enter to keep current) > ").strip()
            if note:
                claim.rationale = note

            elapsed = round(time.monotonic() - t0, 2)
            if timed:
                claim.human_audit_time_sec = elapsed

            claim.annotation_status = "HUMAN_VERIFIED"
            claim.annotator = annotator
            claim.verified_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
            updated += 1

            # Incremental save after every verified claim
            input_path.write_text(ds.model_dump_json(indent=2), encoding="utf-8")
            print(f"[SAVED] {claim.claim_id} -> HUMAN_VERIFIED ({elapsed}s)")

        if cmd == "q":
            break

    print(f"\nSession complete. Verified {updated} claim(s) in {input_path}.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Human-in-the-loop verification CLI with stopwatch")
    parser.add_argument("--input", required=True, help="Path to draft/ground_truth JSON")
    parser.add_argument("--annotator", required=True, help="Annotator name/initials")
    parser.add_argument("--no-timer", action="store_true", help="Do not record human_audit_time_sec")
    args = parser.parse_args()
    annotate_interactive(Path(args.input), annotator=args.annotator, timed=not args.no_timer)


if __name__ == "__main__":
    main()
