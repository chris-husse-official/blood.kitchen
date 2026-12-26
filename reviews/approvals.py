"""Fails while a changed picture has no approval or closed comment: `python -m reviews.approvals`, a part of verify."""

import sys
from pathlib import Path

from checks.stamp import ROOT
from reviews import rounds
from reviews.changes import ReviewFailed


def open_screens(root: Path) -> list[str]:
    return [pair.story for pair in rounds.open_pairs(root)]


def main() -> int:
    try:
        stories = open_screens(ROOT)
    except ReviewFailed as failed:
        print(failed)
        return 1
    if not stories:
        print("The owner has approved every changed screen")
        return 0
    print("These screens have changed, and the owner hasn't approved them like this:")
    for story in stories:
        print(f"  {story}")
    print("They need the owner's review: /review-screens")
    return 1


if __name__ == "__main__":
    sys.exit(main())
