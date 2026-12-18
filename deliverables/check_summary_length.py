"""Verify deliverables/final_summary.md meets the NeuraViz Stage 4 <= 5,000 character limit."""

from __future__ import annotations

import sys
from pathlib import Path

LIMIT = 5000
SUMMARY_PATH = Path(__file__).resolve().parent / "final_summary.md"


def main() -> None:
    text = SUMMARY_PATH.read_text(encoding="utf-8")
    n = len(text)
    print(f"{SUMMARY_PATH.name}: {n} / {LIMIT} characters ({LIMIT - n} remaining)")
    if n > LIMIT:
        print(f"ERROR: Exceeds {LIMIT}-character portal limit by {n - LIMIT} chars!")
        sys.exit(1)
    print("OK: Within Stage 4 portal limit.")


if __name__ == "__main__":
    main()
