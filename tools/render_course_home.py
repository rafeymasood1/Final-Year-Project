"""Render the course overview with isolated sample progress and no lesson playback."""
import argparse
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--state", choices=("fresh", "resume", "completed"), default="fresh")
    parser.add_argument("--height", type=int, default=800)
    parser.add_argument("--reset", action="store_true", help="Show the inline reset-progress choices")
    args = parser.parse_args()
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import QObject, QRect, Signal
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication
    from dydact.course import progress
    from dydact.course.model import lesson_revision, load_lesson
    from dydact.course.runner import CourseRunner
    from dydact.paths import CURRICULUM
    from dydact.ui.frontend import PromptBox
    from dydact.uigraph.graph import UIGraph

    class Screen(QObject):
        availableGeometryChanged = Signal()

        def availableGeometry(self):
            return QRect(0, 0, 1280, args.height)

    class Guide(QObject):
        route_finished = Signal(str)
        session_route_finished = Signal(int, str)
        session_status = Signal(int, str)
        target = None

        def clear(self):
            self.target = None

    app = QApplication([])
    for name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf"):
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + name)
    with TemporaryDirectory() as folder, patch("dydact.course.progress.PROGRESS_FILE", Path(folder)/"progress.json"):
        if args.state in ("resume", "completed"):
            progress.mark_done("illustrator/basics/getting_started")
        if args.state == "resume":
            lesson = load_lesson(CURRICULUM/"illustrator/basics/arrange_tiles.json")
            progress.save_position("illustrator/basics/arrange_tiles", 3, lesson_revision(lesson))
        if args.state == "completed":
            for module in ("arrange_tiles", "navigate_and_save"):
                progress.mark_done("illustrator/basics/" + module)
        screen = Screen()
        box = PromptBox(screen)
        guide = Guide()
        runner = CourseRunner(box, guide, UIGraph.load())
        box.show_mode("course")
        box.show()
        app.processEvents()
        box.dock()
        if args.reset:
            box.course_page.home.reset_btn.click()
            app.processEvents()
            box.dock()
        assert not runner.active and not runner.speech.busy
        assert box.height() <= args.height
        args.output.parent.mkdir(parents=True, exist_ok=True)
        box.grab().save(str(args.output))
        print(f"{box.width()}x{box.height()}: {args.output}")
        print(f"Content scroll range: {box.course_page.home.scroll.verticalScrollBar().maximum()}")
        runner.stop()
        runner.speech.close()
        runner.activity.close()
        box.close()


if __name__ == "__main__":
    main()
