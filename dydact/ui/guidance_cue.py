"""Brief, nonactivating instructions beside a control or in a clear canvas corner."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..overlay.overlay import exclude_from_capture
from ..overlay.placement import cue_position
from ..vision.coords import Rect


class GuidanceCue(QWidget):
    def __init__(self, screen):
        super().__init__()
        self._screen = screen
        self.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                            | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.label = QLabel(self)
        self.label.setWordWrap(True)
        self.label.setMargin(12)
        self.label.setStyleSheet("QLabel { background: transparent; color: #F5F0FF; font: 10pt 'Segoe UI'; }")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label)

    def present(self, text, *, target=None, canvas=None, obstacles=()):
        self.label.setText(text)
        bounds = self._screen.availableGeometry()
        width = min(250, bounds.width()-32)
        self.setFixedWidth(width)
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)
        self.setFixedHeight(max(40, self.label.heightForWidth(width)))
        box = cue_position((self.width(), self.height()), Rect(bounds.x(), bounds.y(), bounds.width(), bounds.height()),
                           target=target, canvas=canvas, obstacles=obstacles)
        self.move(round(box.x), round(box.y))
        self.show()

    def clear(self):
        self.hide()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor("#211D30"))
        painter.setPen(QPen(QColor("#A78BFA"), 1))
        painter.drawRoundedRect(self.rect().toRectF().adjusted(.5, .5, -.5, -.5), 10, 10)

    def showEvent(self, event):
        super().showEvent(event)
        exclude_from_capture(self)
