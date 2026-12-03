"""Temporary course-navigation control for development."""
from ctypes import wintypes

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from ..overlay.overlay import exclude_from_capture


class DevelopmentSkipButton(QPushButton):
    def __init__(self, screen, course):
        super().__init__()
        self._screen, self._course = screen, course
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                            | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Development only: skip this sentence, or advance to the next course step.")
        self.setStyleSheet("QPushButton { background: #241A3D; color: #EEE8FF;"
                           " border: 1px dashed #A78BFA; border-radius: 8px;"
                           " padding: 9px 14px; font: 600 9pt 'Segoe UI'; }"
                           "QPushButton:hover { background: #49316F; border-color: #D2BFFF; }")
        self.clicked.connect(course.development_skip)
        course.state_changed.connect(self.sync)
        screen.availableGeometryChanged.connect(self.dock)
        self.sync()

    def sync(self):
        self.setText("DEV · Next sentence →" if getattr(self._course.speech, "can_skip_sentence", False)
                     else "DEV · Next step →")
        self.adjustSize()
        self.dock()
        self.setVisible(self._course.active and self._course.session.state.step is not None)

    def dock(self):
        area = self._screen.availableGeometry()
        self.move(area.left()+12, area.bottom()-self.height()-11)

    def showEvent(self, event):
        super().showEvent(event)
        exclude_from_capture(self)

    def nativeEvent(self, event_type, message):
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            if wintypes.MSG.from_address(int(message)).message == 0x0021:
                return True, 3  # MA_NOACTIVATE: deliver the click without taking focus.
        return super().nativeEvent(event_type, message)
