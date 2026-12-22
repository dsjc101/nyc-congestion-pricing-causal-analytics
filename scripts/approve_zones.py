"""Record user-approved zone groups in docs/zone_classification.csv and verify counts."""

from __future__ import annotations

from collections import Counter
import csv
from pathlib import Path
import sys

CLASSIFICATION_PATH = Path("docs/zone_classification.csv")

BORDER_IDS = {43, 140, 141, 142, 143, 237}
EXCLUDED_IDS = {103, 104, 105, 264, 265}
COPY_GROUPS = {"treated", "spillover", "control", "airport"}

EXPECTED_COUNTS = {
    "treated": 38,
    "border": 6,
    "spillover": 22,
    "control": 191,
    "airport": 3,
    "excluded": 5,
}
EXPECTED_TOTAL = 265


def main() -> None:
    """Populate only the approved column in docs/zone_classification.csv and validate counts."""
    if not CLASSIFICATION_PATH.exists():
        print(f"ERROR: Missing {CLASSIFICATION_PATH.as_posix()}", file=sys.stderr)
        sys.exit(1)

    with CLASSIFICATION_PATH.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        fieldnames = reader.fieldnames
        if not fieldnames or "approved" not in fieldnames or "proposed_group" not in fieldnames:
            print(f"ERROR: Unexpected CSV header in {CLASSIFICATION_PATH.as_posix()}: {fieldnames}", file=sys.stderr)
            sys.exit(1)
        rows = list(reader)

    for row in rows:
        lid = int(row["LocationID"])
        if lid in BORDER_IDS:
            row["approved"] = "border"
        elif lid in EXCLUDED_IDS:
            row["approved"] = "excluded"
        else:
            proposed = row["proposed_group"]
            if proposed not in COPY_GROUPS:
                print(
                    f"ERROR: LocationID {lid} has unexpected proposed_group={proposed!r}",
                    file=sys.stderr,
                )
                sys.exit(1)
            row["approved"] = proposed

    counts = Counter(row["approved"] for row in rows)
    total = len(rows)
    if total != EXPECTED_TOTAL or dict(counts) != EXPECTED_COUNTS:
        print(
            f"ERROR: Approved counts mismatch. Got total={total}, counts={dict(counts)}; "
            f"expected total={EXPECTED_TOTAL}, counts={EXPECTED_COUNTS}",
            file=sys.stderr,
        )
        sys.exit(1)

    with CLASSIFICATION_PATH.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Updated approved column in {CLASSIFICATION_PATH.as_posix()} (total={total}):")
    for group in ("treated", "border", "spillover", "control", "airport", "excluded"):
        print(f"  {group}: {counts[group]}")


if __name__ == "__main__":
    main()
