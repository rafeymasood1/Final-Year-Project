"""Persistent cursor companion with click-through, morphing guidance highlights.

show_box/show_pointer/clear emit signals so drawing stays on the GUI thread.
"""

from __future__ import annotations

import ctypes
import logging
import math
import time
from ctypes import wintypes

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ..vision.coords import Rect
from .motion import CompanionMotion, CursorFollower, blink

log = logging.getLogger(__name__)

ACCENT = QColor("#7C5CFF")

# Win32: re-assert topmost position. Qt's own WindowStaysOnTopHint is a one-time flag -
# it doesn't survive another topmost window (e.g. a native Illustrator menu) later
# re-asserting ITS position, which otherwise ends up drawn above our overlay.
_HWND_TOPMOST = -1
_SWP_NOMOVE = 0x0002
_SWP_NOSIZE = 0x0001
_SWP_NOACTIVATE = 0x0010
_WDA_EXCLUDEFROMCAPTURE = 0x00000011  # Windows 10 version 2004 and newer


def _force_topmost(widget: QWidget):
    try:
        hwnd = int(widget.winId())
        set_pos = ctypes.windll.user32.SetWindowPos
        set_pos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        set_pos.restype = wintypes.BOOL
        set_pos(
            hwnd, _HWND_TOPMOST, 0, 0, 0, 0, _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE
        )
    except Exception:
        log.debug("Could not raise overlay to topmost position", exc_info=True)


def exclude_from_capture(widget: QWidget) -> bool:
    """Make a window invisible to screenshots/screen capture. Then Dydact does not have to hide
    its own windows and wait for Windows to repaint before every screenshot (saves ~150 ms a step).
    Call after the widget has been shown. Returns False if Windows refused (old version, etc.);
    callers should then keep the hide-and-wait path."""
    try:
        return bool(
            ctypes.windll.user32.SetWindowDisplayAffinity(
                int(widget.winId()), _WDA_EXCLUDEFROMCAPTURE
            )
        )
    except Exception:
        log.debug("exclude_from_capture failed; using existing fallback", exc_info=True)
        return False


class OverlayWindow(QWidget):
    """One small, nonactivating surface: cursor dot -> target -> cursor dot.

    Geometry is in global Qt logical coordinates internally. Public guidance
    coordinates remain physical pixels relative to the configured capture screen.
    Cursor and flyout guidance share the same tooltip-style surface.
    """
    _box_sig = Signal(object, str, int, object)
    _pointer_sig = Signal(float, float, str, int)
    _clear_sig = Signal()
    _drawing_sig = Signal(object)
    _clear_drawing_sig = Signal()

    def __init__(self, screen=None, *, clock=time.monotonic, cursor_provider=None):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint
                         | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput
                         | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._screen = screen or QGuiApplication.primaryScreen()
        self._clock = clock
        from .drawing import DrawingOverlay
        self._drawing = DrawingOverlay(clock=clock)
        self._cursor_provider = cursor_provider or QCursor.pos
        self._motion = CompanionMotion()
        self._follower = CursorFollower()
        self._anchor_left = self._anchor_above = False
        self._anchor_screen = None
        self._sprite_valid = False
        self._sprite_dpr = None
        self._box = None
        self._box_label = ""
        self._flyout = None
        self._shape = None
        self._label_rect = None
        self._label_text = ""
        self._last_stack = -math.inf
        self._capture_hidden = False
        self._capture_was_visible = False
        self._app_active = True
        self._closed = False
        self._font = QFont("Segoe UI", 9, QFont.DemiBold)
        self.setFont(self._font)
        self._anim = QTimer(self, interval=8)
        self._anim.setTimerType(Qt.PreciseTimer)
        self._anim.timeout.connect(self._tick)
        self._expire = QTimer(self, singleShot=True)
        self._expire.timeout.connect(self._do_clear)
        self._box_sig.connect(self._do_box)
        self._pointer_sig.connect(self._do_pointer)
        self._clear_sig.connect(self._do_clear)
        self._drawing_sig.connect(self._do_drawing)
        self._clear_drawing_sig.connect(self._drawing.clear)
        self._sync_surface(self._clock())

    def show_box(self, rect: Rect, label: str = "", duration_ms: int = 0, *, flyout=None):
        self._box_sig.emit(rect, label, duration_ms, flyout)

    def show_pointer(self, x: float, y: float, label: str = "", duration_ms: int = 0):
        self._pointer_sig.emit(x, y, label, duration_ms)

    def clear(self):
        """Return to the cursor; clearing guidance never removes the companion."""
        self._clear_sig.emit()

    def show_drawing(self, rect):
        self._drawing_sig.emit(rect)

    def show_canvas_demonstration(self, plan):
        self._drawing_sig.emit(plan)

    def clear_drawing(self):
        self._clear_drawing_sig.emit()

    def set_app_active(self, active):
        """Keep app visibility independent of temporary screenshot hiding."""
        if self._app_active == active:
            return
        self._app_active = active
        if not active:
            self._do_clear()
            self.hide()
        elif not self._closed and not self._capture_hidden:
            self.show()
        elif self._capture_hidden:
            self._capture_was_visible = True

    @Slot(object)
    def _do_drawing(self, rect):
        if not self._closed and self._app_active:
            from dataclasses import replace
            from ..canvas.contracts import DemoPlan
            if isinstance(rect, DemoPlan):
                points = tuple(self._to_global(Rect(x, y, 0, 0)).center for x, y in rect.points)
                rect = replace(rect, bounds=self._to_global(rect.bounds), points=points)
            else:
                rect = self._to_global(rect)
            self._drawing.demonstrate(rect)

    def _to_global(self, rect):
        dpr = self._screen.devicePixelRatio() if self._screen else 1.0
        origin = self._screen.geometry().topLeft() if self._screen else QPointF()
        return Rect(origin.x()+rect.x/dpr, origin.y()+rect.y/dpr, rect.w/dpr, rect.h/dpr)

    def _cursor_anchor(self):
        position = self._cursor_provider()
        screen = QGuiApplication.screenAt(position) or self._screen
        x, y = position.x()+18, position.y()+22
        if screen:
            bounds = screen.geometry()
            key = (bounds.x(), bounds.y(), bounds.width(), bounds.height())
            if key != self._anchor_screen:
                self._anchor_left = self._anchor_above = False
                self._anchor_screen = key
            if not self._anchor_left and x > bounds.right()-12:
                self._anchor_left = True
            elif self._anchor_left and position.x() < bounds.right()-60:
                self._anchor_left = False
            if not self._anchor_above and y > bounds.bottom()-12:
                self._anchor_above = True
            elif self._anchor_above and position.y() < bounds.bottom()-64:
                self._anchor_above = False
            x = position.x()-18 if self._anchor_left else x
            y = position.y()-22 if self._anchor_above else y
            x = max(bounds.left()+10, min(x, bounds.right()-10))
            y = max(bounds.top()+10, min(y, bounds.bottom()-10))
        return self._follower.sample((x, y), self._clock())

    @Slot(object, str, int, object)
    def _do_box(self, rect, label, duration_ms, flyout=None):
        if self._closed or not self._app_active:
            return
        now = self._clock()
        self._box, self._box_label, self._flyout = rect, label, flyout
        target = self._to_global(rect)
        self._motion.highlight(target, now, self._cursor_anchor())
        self._last_stack = -math.inf
        self._start(duration_ms)

    @Slot(float, float, str, int)
    def _do_pointer(self, x, y, label, duration_ms):
        self._do_box(Rect(x-4, y-4, 8, 8), label, duration_ms)

    @Slot()
    def _do_clear(self):
        self._drawing.clear()
        self._box = self._flyout = None
        self._box_label = ""
        self._expire.stop()
        self._motion.clear(self._clock(), self._cursor_anchor())
        if not self._closed:
            self._sync_surface(self._clock())
            if self.isVisible():
                self._anim.start(8)

    def _start(self, duration_ms):
        if duration_ms > 0:
            self._expire.start(duration_ms)
        else:
            self._expire.stop()
        self._sync_surface(self._clock())
        if self.isVisible():
            self._anim.start(8)

    def set_capture_hidden(self, hidden):
        """GUI-thread fallback when Windows cannot exclude the overlay from capture."""
        if hidden == self._capture_hidden:
            return
        self._capture_hidden = hidden
        self._drawing.set_capture_hidden(hidden)
        if hidden:
            self._capture_was_visible = self.isVisible()
            self.hide()
        elif self._capture_was_visible and not self._closed:
            self._capture_was_visible = False
            if self._app_active:
                self.show()

    def _sync_surface(self, now):
        self._shape = self._motion.sample(now, self._cursor_anchor())
        b = self._shape.rect
        shape_rect = QRectF(b.x, b.y, b.w, b.h)
        bounds = shape_rect.adjusted(-12, -12, 12, 12)
        self._label_rect = None
        if self._motion.mode == "cursor":
            # Move one cached 40x40 sprite. Do not resize/repaint its backing
            # store or shift its local dot geometry with every cursor sample.
            cx, cy = self._shape.rect.center
            geometry = QRect(round(cx)-20, round(cy)-20, 40, 40)
            if self.size() != geometry.size():
                self.resize(geometry.size())
                self._sprite_valid = False
            if self.pos() != geometry.topLeft():
                self.move(geometry.topLeft())
            dpr = self.devicePixelRatioF()
            if self._sprite_dpr != dpr:
                self._sprite_valid = False
                self._sprite_dpr = dpr
            if not self._sprite_valid:
                self.update()
            return
        self._sprite_valid = False
        if self._motion.mode == "highlight" and self._box_label:
            center = shape_rect.center().toPoint()
            screen = QGuiApplication.screenAt(center) or self._screen
            area = screen.geometry() if screen else self.geometry()
            metrics = self.fontMetrics()
            self._label_text = metrics.elidedText(self._box_label, Qt.ElideRight, max(40, area.width()-40))
            width, height = metrics.horizontalAdvance(self._label_text)+22, metrics.height()+12
            if shape_rect.right()+14+width <= area.right()-8:
                left, top = shape_rect.right()+14, shape_rect.center().y()-height/2
            elif shape_rect.left()-14-width >= area.left()+8:
                left, top = shape_rect.left()-14-width, shape_rect.center().y()-height/2
            else:
                left = max(area.left()+8, min(shape_rect.left(), area.right()-width-8))
                top = shape_rect.top()-height-10
                if top < area.top()+8:
                    top = shape_rect.bottom()+10
            top = max(area.top()+8, min(top, area.bottom()-height-8))
            self._label_rect = QRectF(left, top, width, height)
            bounds = bounds.united(self._label_rect.adjusted(-2, -2, 2, 2))
        geometry = bounds.toAlignedRect()
        if geometry != self.geometry():
            self.setGeometry(geometry)
        self.update()

    def _tick(self):
        now = self._clock()
        self._sync_surface(now)
        moving = self._motion.mode in ("cursor", "outbound", "returning")
        self._anim.setInterval(8 if moving else 16 if self._flyout else 33)
        # Native popups reassert their z-order; idle cursor tracking does not need
        # a native topmost call on every animation frame.
        if now-self._last_stack >= (.03 if self._flyout else .5):
            _force_topmost(self)
            self._last_stack = now

    def showEvent(self, event):
        super().showEvent(event)
        if not self._closed:
            self._sync_surface(self._clock())
            exclude_from_capture(self)
            _force_topmost(self)
            self._last_stack = self._clock()
            self._anim.start(8)

    def hideEvent(self, event):
        self._anim.stop()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._closed = True
        self._anim.stop()
        self._expire.stop()
        self._drawing.close()
        super().closeEvent(event)

    def paintEvent(self, event):
        if self._shape is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        shape = self._shape
        if self._motion.mode == "cursor":
            cx, cy = shape.rect.center
            painter.translate(20-cx, 20-cy)
            self._sprite_valid = True
        else:
            painter.translate(-self.x(), -self.y())
        b = shape.rect
        rect = QRectF(b.x, b.y, b.w, b.h)
        mix = shape.emphasis
        strength = blink(self._clock()-self._motion.started-self._motion.duration) if mix > .95 else 1.0
        painter.setBrush(Qt.NoBrush)
        for spread, alpha, width in ((3, 14, 4), (1, 24, 2)):
            glow = QColor(ACCENT)
            glow.setAlpha(round(alpha*(.4+.6*strength)*(.45+.55*mix)))
            painter.setPen(QPen(glow, width))
            painter.drawRoundedRect(rect.adjusted(-spread, -spread, spread, spread),
                                    shape.radius+spread, shape.radius+spread)
        fill = QColor(ACCENT)
        fill.setAlpha(round(255*(1-mix)+(6+4*strength)*mix))
        edge = QColor(ACCENT)
        edge.setAlpha(round(255*(1-mix)+90*mix))
        painter.setBrush(fill)
        painter.setPen(QPen(edge, 1.0+.25*mix))
        painter.drawRoundedRect(rect, shape.radius, shape.radius)
        if mix > .3:
            path = QPainterPath()
            x, y, right, bottom = rect.left(), rect.top(), rect.right(), rect.bottom()
            radius = min(7., rect.width()/4, rect.height()/4)
            length = min(12., rect.width()*.4, rect.height()*.4)
            path.moveTo(x+length, y); path.lineTo(x+radius, y)
            path.quadTo(x, y, x, y+radius); path.lineTo(x, y+length)
            path.moveTo(right-length, y); path.lineTo(right-radius, y)
            path.quadTo(right, y, right, y+radius); path.lineTo(right, y+length)
            path.moveTo(x, bottom-length); path.lineTo(x, bottom-radius)
            path.quadTo(x, bottom, x+radius, bottom); path.lineTo(x+length, bottom)
            path.moveTo(right-length, bottom); path.lineTo(right-radius, bottom)
            path.quadTo(right, bottom, right, bottom-radius); path.lineTo(right, bottom-length)
            accent = QColor(ACCENT)
            accent.setAlpha(round(255*mix*(.3+.7*strength)))
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(accent, 3., Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)
        if self._label_rect is not None:
            painter.setFont(self._font)
            painter.setBrush(QColor(25, 22, 40, 242))
            painter.setPen(QPen(QColor(140, 112, 230, 100), 1))
            painter.drawRoundedRect(self._label_rect, 9, 9)
            painter.setPen(QColor("#F2EDFF"))
            painter.drawText(self._label_rect, Qt.AlignCenter, self._label_text)
