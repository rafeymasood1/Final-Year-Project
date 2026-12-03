"""Render opening typography frames for visual review, without opening desktop windows."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    parser.add_argument("--step", type=int, default=1)
    parser.add_argument("--lesson", type=Path, default=Path("illustrator/basics/getting_started.json"))
    args = parser.parse_args()
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtGui import QFontDatabase, QPixmap
    from PySide6.QtWidgets import QApplication

    from dydact.course.hero import LessonHero, text_phrases
    from dydact.course.model import load_lesson
    from dydact.paths import CURRICULUM

    app = QApplication([])
    # Qt's offscreen plugin does not discover the Windows font registry.
    for filename in ("bahnschrift.ttf", "segoeui.ttf"):
        font_path = QStandardPaths.locate(QStandardPaths.FontsLocation, filename)
        if font_path:
            QFontDatabase.addApplicationFont(font_path)
    lesson = load_lesson(CURRICULUM / args.lesson)
    if not 1 <= args.step <= len(lesson.steps):
        parser.error("--step is outside this lesson")
    step = lesson.steps[args.step - 1]
    if step.type != "info":
        parser.error("Action and practice steps use the side card; choose a concept step")
    phrases = text_phrases(step.say)
    hero = LessonHero()
    hero.present(lesson.title, step.say, phrases, practice=step.type == "try",
                 step_number=args.step, visual=step.visual)
    hero.resize(args.width, args.height)
    app.processEvents()
    args.output.mkdir(parents=True, exist_ok=True)
    for index in range(len(phrases) + 1):
        hero._transition.stop()
        hero._index = min(index, len(phrases) - 1)
        hero._static = index == len(phrases)
        hero._settled = hero._practice and hero._static
        hero._reveal = 1.0
        hero._progress = index / len(phrases)
        frame = QPixmap(hero.size())
        hero.render(frame)
        path = args.output / f"intro-{args.width}-step{args.step}-{index + 1}.png"
        frame.save(str(path))
        print(path)
    hero.close()


if __name__ == "__main__":
    main()
