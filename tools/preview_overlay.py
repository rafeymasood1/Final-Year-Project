"""Render deterministic companion/highlight states against a sample UI, without live control.

python tools/preview_overlay.py data/shots/overlay-preview.png
"""
import argparse
import os
from pathlib import Path
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication

from dydact.overlay.overlay import OverlayWindow
from dydact.vision.coords import Rect
from dydact.course.drawing import rectangle_demo


def scene(*, draw_tile=True):
    image = QImage(800, 500, QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor("#191A20"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.fillRect(0, 0, 800, 42, QColor("#24252C"))
    painter.fillRect(550, 55, 234, 430, QColor("#24252C"))
    painter.setFont(QFont("Segoe UI", 10))
    painter.setPen(QColor("#C1C0CB"))
    painter.drawText(24, 27, "Sample workspace")
    painter.drawText(575, 90, "Properties")
    painter.drawText(575, 145, "Appearance")
    painter.setBrush(QColor("#303139"))
    painter.setPen(QPen(QColor("#4A4A54"), 1))
    painter.drawRoundedRect(QRectF(590, 180, 110, 42), 5, 5)
    painter.fillRect(603, 192, 17, 17, QColor("#F0B16C"))
    painter.setPen(QColor("#E3E1E9"))
    painter.drawText(635, 207, "Fill")
    painter.fillRect(120, 100, 350, 300, QColor("#ECE9E3"))
    if draw_tile:
        painter.fillRect(225, 205, 140, 120, QColor("#F0B16C"))
    painter.setPen(QPen(QColor("#16131F"), 1))
    painter.setBrush(QColor("white"))
    painter.drawPolygon(QPolygonF([QPointF(90, 330), QPointF(90, 350), QPointF(96, 344), QPointF(103, 344)]))
    painter.end()
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    app = QApplication([])
    for name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf"):
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+name)
    app.setFont(QFont("Segoe UI", 10))
    now = [0.]
    overlay = OverlayWindow(app.primaryScreen(), clock=lambda: now[0], cursor_provider=lambda: QPoint(90, 330))
    contact = QImage(1600, 1620, QImage.Format_ARGB32_Premultiplied)
    contact.fill(QColor("#111217"))
    painter = QPainter(contact)
    for index, (title, moment) in enumerate((("Cursor companion", 0.), ("Moving and transforming", .19),
                                             ("Purple focus: brighter", .8), ("Purple focus: quieter", 1.55),
                                             ("Drawing: drag", 5.), ("Drawing: release", 6.1))):
        if index == 1:
            overlay.show_box(Rect(590, 180, 110, 42), "1. Fill")
        if index == 4:
            now[0] = 4.
            overlay.clear()
            state = dict(ui=dict(known=True, active_viewport=[120, 100, 350, 300]),
                         artboard=[0, 300, 350, 0], view=dict(bounds=[0, 300, 350, 0]), paths=[])
            target = rectangle_demo(state, dict(left=0, top=0, width=800, height=500))
            assert target is not None
            overlay.show_drawing(target)
        now[0] = moment
        overlay._sync_surface(moment)
        image = scene(draw_tile=index < 4)
        layer = QPainter(image)
        layer.drawPixmap(overlay.pos(), overlay.grab())
        if index >= 4:
            layer.drawPixmap(overlay._drawing.pos(), overlay._drawing.grab())
        layer.end()
        x, y = index % 2 * 800, index // 2 * 540
        painter.setFont(QFont("Segoe UI", 12, QFont.DemiBold))
        painter.setPen(QColor("#DFD5FF"))
        painter.drawText(x+24, y+27, title)
        painter.drawImage(x, y+40, image)
    painter.end()
    overlay.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if not contact.save(str(args.output)):
        raise RuntimeError("Preview image could not be saved")
    print(str(args.output.resolve()))


if __name__ == "__main__":
    main()
