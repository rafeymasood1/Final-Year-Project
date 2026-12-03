"""Reproducible icon-search timings with real templates and known synthetic positions.

python tools/benchmark_icons.py --repeats 3
python tools/benchmark_icons.py --exact --repeats 3
Synthetic results measure matcher cost, not accuracy on an unseen Illustrator workspace.
"""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import numpy as np

from dydact.vision.find_icon import IconFinder, iou


def fixture(finder, scale=1.0, theme="dark", width=1280, height=800):
    background = {"dark": 50, "medium-dark": 83, "medium-light": 184, "light": 255}[theme]
    frame = np.full((height, width), background, dtype=np.uint8)
    rng = np.random.default_rng(17)
    frame[90:700, 180:1100] = rng.integers(0, 256, (610, 920), dtype=np.uint8)
    positions = {}
    for row, icon in enumerate(("rectangle", "pen", "zoom", "selection", "ellipse", "eraser")):
        index = next(i for i, (stem, _) in enumerate(finder.refs[icon]) if stem == f"{icon}_{theme}_unselected")
        template = finder._template(icon, index, scale)
        y, x = 100 + row * 85, 35
        h, w = template.shape
        frame[y:y+h, x:x+w] = template
        positions[icon] = [x, y, w, h]
    return frame, positions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--exact", action="store_true", help="Disable result caching and coarse proposals")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    finder = IconFinder()
    finder.optimized = not args.exact
    results = []
    try:
        for scale in (1.0, 0.75, 1.25):
            frame, truth = fixture(finder, scale)
            for scenario in ("cold_full", "unknown_scale", "repeat", "absent", "repeat_absent", "layout_strips"):
                times = []
                for _ in range(args.repeats):
                    finder.last.clear()
                    finder.last_scale.clear()
                    if hasattr(finder, "clear_result_cache"):
                        finder.clear_result_cache()
                    finder.prepare_frame(frame)
                    finder.scale_hint = 1.0 if scenario == "unknown_scale" else scale
                    finder.scale_confirmed = scenario != "unknown_scale"
                    finder.search_regions = [(0, 0, 130, 800), (1160, 0, 120, 800)] if scenario == "layout_strips" else None
                    target = "star_tool" if scenario in ("absent", "repeat_absent") else "pen"
                    if scenario in ("repeat", "repeat_absent"):
                        finder.find(frame, target)
                    start = time.perf_counter()
                    match = finder.find(frame, target)
                    times.append((time.perf_counter() - start) * 1000)
                    if scenario in ("absent", "repeat_absent"):
                        assert match is None, asdict(match)
                    else:
                        assert match is not None and iou(match.box, truth[target]) > .65, match
                results.append(dict(scale=scale, scenario=scenario, median_ms=round(statistics.median(times), 3)))
        result = dict(optimized=not args.exact, repeats=args.repeats, cases=results)
        output = json.dumps(result, indent=2)
        if args.output:
            args.output.write_text(output + "\n", encoding="utf-8")
        print(output)
    finally:
        finder._pool.shutdown(wait=True, cancel_futures=True)


if __name__ == "__main__":
    main()
