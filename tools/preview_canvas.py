"""Render the actual canvas demonstration widget; no application or input control."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter
from dydact.canvas.contracts import DemoPlan
from dydact.canvas.gestures import gesture
from dydact.overlay.drawing import DrawingOverlay
from dydact.vision.coords import Rect


def main():
    app = QApplication([])
    for name in ('segoeui.ttf','segoeuib.ttf','seguisb.ttf'):
        QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+name)
    now = [0.]
    overlay = DrawingOverlay(clock=lambda:now[0])
    image = QImage(640,990,QImage.Format_ARGB32)
    image.fill(QColor('#191923'))
    painter = QPainter(image)
    plans = (
        ('Illustrator: draw a rectangle',DemoPlan('rectangle',Rect(180,135,180,110),caption='Watch the drag')),
        ('Illustrator: Hand-tool pan',gesture('drag',Rect(150,130,300,130),'Drag with Hand')),
        ('Shared renderer: orbit gesture (preview only)',gesture('orbit',Rect(150,130,300,130),'Orbit the view')),
    )
    try:
        with patch('dydact.overlay.drawing.exclude_from_capture'),patch('dydact.overlay.drawing._force_topmost'):
            for index,(title,plan) in enumerate(plans):
                offset = index*330
                painter.setFont(QFont('Segoe UI',13))
                painter.setPen(QColor('#D9CFFF'))
                painter.drawText(24,offset+32,title)
                painter.fillRect(28,offset+54,584,250,QColor('#F5F3EF'))
                now[0] = 0.
                overlay.clear()
                overlay.demonstrate(plan)
                now[0] = 1.2
                pixmap = overlay.grab()
                painter.drawPixmap(overlay.x(),offset+overlay.y(),pixmap)
    finally:
        painter.end()
        overlay.close()
    destination = Path('data/shots/canvas-architecture-preview.png')
    destination.parent.mkdir(parents=True,exist_ok=True)
    image.save(str(destination))
    print(destination.resolve())


if __name__ == '__main__':
    main()
