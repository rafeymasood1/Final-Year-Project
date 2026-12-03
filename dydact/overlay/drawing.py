"""Non-interactive, canvas-positioned rectangle drag demonstration."""
import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from .motion import smooth
from .overlay import ACCENT, _force_topmost, exclude_from_capture
from ..canvas.contracts import DemoPlan


class DrawingOverlay(QWidget):
    def __init__(self, *, clock=time.monotonic):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._clock = clock
        self.target = None
        self.plan = None
        self.started = 0.
        self._last_stack = -math.inf
        self._capture_was_visible = False
        self._anim = QTimer(self, interval=16)
        self._anim.setTimerType(Qt.PreciseTimer)
        self._anim.timeout.connect(self._tick)

    def demonstrate(self, rect):
        plan = rect if isinstance(rect, DemoPlan) else None
        rect = plan.bounds if plan else rect
        if self.target == rect and self.plan == plan:
            return
        self.plan = plan
        self.target, self.started = rect, self._clock()
        bounds = QRectF(rect.x-22, rect.y-44, max(rect.w+66, 176), rect.h+80).toAlignedRect()
        self.setGeometry(bounds)
        self.show()
        exclude_from_capture(self)
        self._anim.start()
        self._last_stack = -math.inf
        self.update()

    def clear(self):
        self.target = None
        self.plan = None
        self._capture_was_visible = False
        self._anim.stop()
        self.hide()

    def set_capture_hidden(self, hidden):
        if hidden:
            self._capture_was_visible = self.isVisible()
            self.hide()
        elif self._capture_was_visible and self.target is not None:
            self._capture_was_visible = False
            self.show()

    def _tick(self):
        if not self.isVisible() or self.target is None:
            return
        if self._clock()-self._last_stack > .5:
            _force_topmost(self)
            self._last_stack = self._clock()
        self.update()

    def closeEvent(self, event):
        self.clear()
        super().closeEvent(event)

    def paintEvent(self, event):
        if self.target is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(-self.x(), -self.y())
        rect = self.target
        duration = self.plan.duration if self.plan else 1.4
        phase = (self._clock()-self.started) % (duration+2.8)
        progress = smooth((phase-.5)/1.4)
        if self.plan:
            progress = smooth((phase-.5)/self.plan.duration)
        opacity = 1.-smooth((phase-(duration+1.2))/.8)
        painter.setOpacity(opacity)
        full = QRectF(rect.x, rect.y, rect.w, rect.h)
        tint = QColor(ACCENT)
        tint.setAlpha(65)
        painter.setPen(QPen(tint, 1.5, Qt.DashLine))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(full, 2, 2)
        if self.plan and self.plan.kind == 'path':
            points = self.plan.points
            position = progress*(len(points)-1)
            index = min(int(position), len(points)-2)
            fraction = position-index
            px = points[index][0]+(points[index+1][0]-points[index][0])*fraction
            py = points[index][1]+(points[index+1][1]-points[index][1])*fraction
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(ACCENT, 2.))
            painter.drawPolyline(QPolygonF([QPointF(x,y) for x,y in (*points[:index+1], (px,py))]))
        elif progress > 0:
            fill = QColor(ACCENT)
            fill.setAlpha(16)
            painter.setBrush(fill)
            painter.setPen(QPen(ACCENT, 2.))
            painter.drawRect(QRectF(rect.x, rect.y, rect.w*progress, rect.h*progress))
        if not self.plan or self.plan.kind != 'path':
            px, py = rect.x+rect.w*progress, rect.y+rect.h*progress
        painter.setPen(QPen(ACCENT, 1.5))
        painter.setBrush(QColor(255, 255, 255, 230))
        painter.drawPolygon(QPolygonF([QPointF(px, py), QPointF(px+1, py+21),
                                       QPointF(px+6, py+15), QPointF(px+14, py+15)]))
        if .5 <= phase < duration+.5:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(tint, 2.))
            painter.drawEllipse(QPointF(px, py), 11, 11)
        painter.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        label = QRectF(rect.x-2, rect.y-34, 146, 24)
        painter.setPen(QPen(QColor(124, 92, 255, 100), 1))
        painter.setBrush(QColor(246, 242, 255, 240))
        painter.drawRoundedRect(label, 7, 7)
        painter.setPen(QColor("#6241CE"))
        caption = self.plan.caption if self.plan else 'Watch the drag'
        painter.drawText(label, Qt.AlignCenter, painter.fontMetrics().elidedText(caption, Qt.ElideRight, int(label.width()-12)))
