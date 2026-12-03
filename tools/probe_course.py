"""Read one bounded course-detection snapshot from a running Illustrator instance."""
import json
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dydact.course.activity import probe_document
from dydact.course.checks import evaluate, rectangles

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    try:
        state = probe_document()
    except Exception as error:
        raise SystemExit(f"Course detection unavailable: {error}")
    if args.summary:
        state = dict(rectangles=len(rectangles(state)),
                     three_colored_tiles=evaluate(dict(kind="composition", min_rectangles=3,
                                                      min_colors=3, separate=True), None, state),
                     saved_editable_file=evaluate(dict(kind="saved"), None, state))
    print(json.dumps(state, indent=2))
