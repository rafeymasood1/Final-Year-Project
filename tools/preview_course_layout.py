"""Render actual adaptive cue widgets against a sample workspace, without controlling Illustrator."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter
from PySide6.QtWidgets import QApplication

from preview_overlay import scene
from dydact.ui.frontend import PromptBox
from dydact.ui.guidance_cue import GuidanceCue
from dydact.vision.coords import Rect
from dydact.overlay.overlay import OverlayWindow


def main():
    app = QApplication([])
    for name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf"):
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+name)
    screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 800, 500),
                             geometry=lambda: QRect(0, 0, 800, 500), devicePixelRatio=lambda: 1.)
    cue = GuidanceCue(screen)
    moment = [0.]
    overlay = OverlayWindow(screen, clock=lambda: moment[0], cursor_provider=lambda: QPoint(90, 330))
    box = PromptBox(app.primaryScreen())
    box.show_mode("course")
    box.course_page.set_state("Color study", "Step", "Click Fill.", (1, 3), True, "Skip")
    box.set_course_compact(True)
    box.show()
    canvas = Rect(104, 80, 426, 365)
    artwork = Rect(225, 205, 140, 120)
    result = QImage(800, 1620, QImage.Format_ARGB32_Premultiplied)
    result.fill(QColor("#101116"))
    painter = QPainter(result)
    for i, (title, text, target) in enumerate((
        ("Voice-led practice: clear workspace", "", None),
        ("Control guidance: one short cue beside the panel", "Click Fill.", Rect(603, 192, 17, 17)),
        ("Waiting for an action: a clear canvas corner", "Drag diagonally inside the artboard.", None),
    )):
        offset = i*540
        painter.setFont(QFont("Segoe UI", 11))
        painter.setPen(QColor("#E8DEFF"))
        painter.drawText(20, offset+27, title)
        workspace = scene()
        sample = QPainter(workspace)
        sample.setFont(QFont("Segoe UI", 10))
        sample.setPen(QColor("#E3E1E9"))
        sample.drawText(635, 249, "Stroke")
        sample.drawText(575, 290, "Opacity")
        sample.end()
        painter.drawImage(0, offset+40, workspace)
        if i == 0:
            Path("data/shots").mkdir(parents=True, exist_ok=True)
            workspace.save("data/shots/fill-validation-scene.png")
        if target:
            overlay.show_box(target)
            moment[0] += 1.
            overlay._tick()
            painter.drawPixmap(overlay.x(), offset+40+overlay.y(), overlay.grab())
        if text:
            cue.present(text, target=target, canvas=canvas, obstacles=[artwork])
            app.processEvents()
            painter.drawPixmap(cue.x(), offset+40+cue.y(), cue.grab())
        painter.drawPixmap(736, offset+40+436, box.logo.grab())
    painter.end()
    destination = Path(sys.argv[1] if len(sys.argv) > 1 else "data/shots/course-layout-preview.png").resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    result.save(str(destination))
    print(destination)
    cue.close()
    overlay.close()
    box.close()


if __name__ == "__main__":
    main()
