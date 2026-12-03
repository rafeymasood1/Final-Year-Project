"""Render the dock's narration, practice, and guidance states offscreen."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import QStandardPaths, Qt
    from PySide6.QtGui import QFontDatabase, QPixmap
    from PySide6.QtWidgets import QApplication

    from dydact.ui.frontend import PromptBox

    app = QApplication([])
    for filename in ("bahnschrift.ttf", "segoeui.ttf", "segoeuib.ttf"):
        path = QStandardPaths.locate(QStandardPaths.FontsLocation, filename)
        if path:
            QFontDatabase.addApplicationFont(path)
    box = PromptBox(app.primaryScreen())
    box.show_mode("course")
    box.show()
    page = box.course_page
    args.output.mkdir(parents=True, exist_ok=True)
    states = (
        ("narration", "A logo. A poster. An idea brought to life.", True, False),
        ("practice", "Draw a rectangle on the artboard.", True, True),
        ("short-tool", "Choose the highlighted Selection tool.", False, True),
        ("long-tool", "Properties shows controls for whatever you've selected. Click the highlighted Properties tab to explore your rectangle's settings.", False, True),
        ("short-again", "Choose Selection.", False, True),
    )
    for name, text, immersive, next_visible in states:
        page.set_state("Take a tour of the app", "Step 4 of 18", text, (3, 18), True,
                       "Continue" if name == "practice" else "Skip")
        page.set_immersive(immersive)
        page.set_next_visible(next_visible)
        page.set_voice_status("Andrew · neural voice")
        app.processEvents()
        box.dock()
        frame = QPixmap(box.size())
        frame.fill(Qt.transparent)
        box.render(frame)
        path = args.output / f"frontend-{name}.png"
        frame.save(str(path))
        print(f"{name}: {box.width()}x{box.height()} {path}")
    box.close()


if __name__ == "__main__":
    main()
