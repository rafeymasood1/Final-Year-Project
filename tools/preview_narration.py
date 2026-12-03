"""Play a lesson step, or cache all narration: python tools/preview_narration.py --prepare-all."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from dydact.course.model import load_lesson
from dydact.course.speech import CourseSpeech, synthesize
from dydact.course.hero import text_phrases
from dydact.paths import CURRICULUM


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lesson", type=Path,
                        default=CURRICULUM / "illustrator/basics/getting_started.json")
    parser.add_argument("--step", type=int, default=1)
    parser.add_argument("--prepare-all", action="store_true", help="Cache every step and summary; no playback")
    args = parser.parse_args()
    lesson = load_lesson(args.lesson)
    if args.prepare_all:
        texts = [chunk for step in lesson.steps
                 for chunk in (text_phrases(step.say) if step.type == "info" else (step.say,))]
        for i, text in enumerate(texts + [lesson.summary], 1):
            if text:
                print(f"{i}: {synthesize(text)}", flush=True)
        return
    if not 1 <= args.step <= len(lesson.steps):
        parser.error(f"--step must be between 1 and {len(lesson.steps)}")
    app = QApplication([])
    speech = CourseSpeech()
    speech.status_changed.connect(lambda status: print(status, flush=True))
    app.aboutToQuit.connect(speech.close)
    text = lesson.steps[args.step - 1].say
    print(text, flush=True)
    speech.say(text, synchronized=lesson.steps[args.step-1].type == "info")
    timer = QTimer(interval=100)
    timer.timeout.connect(lambda: app.quit() if not speech.busy else None)
    timer.start()
    QTimer.singleShot(60000, app.quit)
    app.exec()


if __name__ == "__main__":
    main()
