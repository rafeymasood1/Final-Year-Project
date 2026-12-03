"""The Course mode page shown inside the D button's card (see ui/frontend.py).

Pure view: it shows what the runner tells it to and emits next/back. All logic is in runner.py.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..overlay.overlay import ACCENT

PRIMARY = (f"QPushButton {{ background: {ACCENT.name()}; color: white; border-radius: 6px;"
           f" padding: 7px 16px; font: 600 10pt 'Segoe UI'; }}"
           f"QPushButton:hover {{ background: {ACCENT.lighter(115).name()}; }}"
           "QPushButton:disabled { background: #3A3A4A; color: #6A6A80; }")
SECONDARY = ("QPushButton { background: transparent; color: #B8B8CC; border: 1px solid #44445A;"
             " border-radius: 6px; padding: 7px 14px; font: 10pt 'Segoe UI'; }"
             "QPushButton:hover { color: white; border-color: #6A6A88; }"
             "QPushButton:disabled { color: #55556A; border-color: #33334A; }")
BAR = (f"QProgressBar {{ background: #2A2A36; border: none; border-radius: 3px; }}"
       f"QProgressBar::chunk {{ background: {ACCENT.name()}; border-radius: 3px; }}")
SELECTOR = ("QComboBox { background: #2A2A36; color: #E6E6F0; border: 1px solid #44445A;"
            " border-radius: 5px; padding: 5px 7px; }"
            "QComboBox QAbstractItemView { background: #2A2A36; color: #E6E6F0;"
            " selection-background-color: #5E3FE0; }")


class CoursePage(QWidget):
    next_clicked = Signal()
    back_clicked = Signal()
    restart_clicked = Signal()
    finish_clicked = Signal()
    course_changed = Signal(str)
    module_changed = Signal(str)
    replay_clicked = Signal()
    pause_clicked = Signal()
    narration_toggled = Signal(bool)
    overview_clicked = Signal()
    begin_clicked = Signal()
    check_again_clicked = Signal()

    def __init__(self, wrapped: list, relayout: Callable[[], None]):
        """`wrapped`: the card's list of word-wrapped labels (it sets their heights);
        `relayout`: call after changing text so the card re-docks above the taskbar."""
        super().__init__()
        self._relayout = relayout
        self.immersive = False
        self._automatic = False
        self.on_home = False
        self._paused = False
        self._drawing_step = False
        self._back_enabled = False
        self._next_enabled = True
        self._retryable = False
        from .home import CourseHome
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.home = CourseHome()
        self.home.hide()
        self.home.begin_clicked.connect(self.begin_clicked)
        self.home.course_selected.connect(self.course_changed)
        self.home.lesson_selected.connect(self.module_changed)
        self.lesson_view = QWidget()
        root.addWidget(self.home)
        root.addWidget(self.lesson_view)
        lay = QVBoxLayout(self.lesson_view)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.overview_btn = QPushButton("‹  Course overview", cursor=Qt.PointingHandCursor)
        self.overview_btn.setStyleSheet(SECONDARY)
        self.overview_btn.clicked.connect(self.overview_clicked)
        self.pause_btn = QPushButton("Pause", cursor=Qt.PointingHandCursor)
        self.pause_btn.setStyleSheet(SECONDARY)
        self.pause_btn.setToolTip("Pause the lesson. Resume repeats the current step.")
        self.pause_btn.clicked.connect(self.pause_clicked)
        header = QHBoxLayout()
        header.addWidget(self.overview_btn, 1)
        header.addWidget(self.pause_btn)
        lay.addLayout(header)

        self.app_label = QLabel("", objectName="note")
        self.course_selector = QComboBox()
        self.module_selector = QComboBox()
        self.course_selector.setStyleSheet(SELECTOR)
        self.module_selector.setStyleSheet(SELECTOR)
        self.course_selector.currentIndexChanged.connect(self._emit_course)
        self.module_selector.currentIndexChanged.connect(self._emit_module)
        lay.addWidget(self.app_label)
        selectors = QHBoxLayout()
        selectors.addWidget(self.course_selector, 1)
        selectors.addWidget(self.module_selector, 1)
        lay.addLayout(selectors)

        self.lesson = QLabel("", objectName="note", wordWrap=True)
        self.counter = QLabel("", objectName="note")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setStyleSheet(BAR)
        self.text = QLabel("", wordWrap=True)
        self.text.setStyleSheet("font: 11pt 'Segoe UI'; color: white;")
        self.hint = QLabel("", objectName="status", wordWrap=True)   # what the guide is saying
        self.hint.hide()
        wrapped.extend([self.lesson, self.text, self.hint])
        self.step_title = QLabel("", wordWrap=True)
        self.step_title.setStyleSheet("font: 600 12pt 'Segoe UI'; color: #D5C5FF;")
        self.expected = QLabel("", wordWrap=True, objectName="note")
        self.help_text = QLabel("", wordWrap=True, objectName="note")
        self.detection_status = QLabel("", wordWrap=True, objectName="note")
        self.detection_status.hide()
        self.recovery_text = QLabel('', wordWrap=True, objectName='note')
        self.recovery_text.hide()
        self.check_again_btn = QPushButton('Check again', cursor=Qt.PointingHandCursor)
        self.check_again_btn.setStyleSheet(SECONDARY)
        self.check_again_btn.setToolTip('Check this step again without restarting it.')
        self.check_again_btn.clicked.connect(self.check_again_clicked)
        self.check_again_btn.hide()
        self.help_btn = QPushButton("I'm stuck", cursor=Qt.PointingHandCursor)
        self.help_btn.setStyleSheet(SECONDARY)
        self.help_btn.setCheckable(True)
        self.help_btn.toggled.connect(self._show_help)
        self.finish_btn = QPushButton("Finish for now", cursor=Qt.PointingHandCursor)
        self.finish_btn.setStyleSheet(SECONDARY)
        self.finish_btn.clicked.connect(self.finish_clicked)
        self.finish_btn.hide()
        wrapped.extend([self.step_title, self.expected, self.help_text, self.detection_status, self.recovery_text])
        for widget in (self.step_title, self.expected, self.help_text, self.help_btn):
            widget.hide()

        self.back_btn = QPushButton("Back", cursor=Qt.PointingHandCursor)
        self.next_btn = QPushButton("Next", cursor=Qt.PointingHandCursor)
        self.restart_btn = QPushButton("Restart lesson", cursor=Qt.PointingHandCursor)
        self.restart_btn.setStyleSheet(SECONDARY)
        self.restart_btn.clicked.connect(self.restart_clicked)
        self.restart_btn.hide()
        self.back_btn.setStyleSheet(SECONDARY)
        self.next_btn.setStyleSheet(PRIMARY)
        self.back_btn.clicked.connect(self.back_clicked)
        self.next_btn.clicked.connect(self.next_clicked)
        row = QHBoxLayout()
        row.addWidget(self.back_btn)
        row.addStretch()
        row.addWidget(self.next_btn)

        lay.addWidget(self.lesson)
        lay.addWidget(self.counter)
        lay.addWidget(self.bar)
        lay.addWidget(self.step_title)
        lay.addWidget(self.text)
        lay.addWidget(self.expected)
        lay.addWidget(self.detection_status)
        lay.addWidget(self.help_btn)
        lay.addWidget(self.recovery_text)
        lay.addWidget(self.check_again_btn)
        lay.addWidget(self.help_text)
        lay.addWidget(self.hint)
        voice_row = QHBoxLayout()
        self.voice_status = QLabel("Voice on", objectName="note")
        self.replay_btn = QPushButton("Replay", cursor=Qt.PointingHandCursor)
        self.mute_btn = QPushButton("Mute", cursor=Qt.PointingHandCursor)
        self.mute_btn.setCheckable(True)
        self.replay_btn.setStyleSheet(SECONDARY)
        self.mute_btn.setStyleSheet(SECONDARY)
        self.replay_btn.clicked.connect(self.replay_clicked)
        self.mute_btn.toggled.connect(self._toggle_narration)
        self.home.narration_changed.connect(lambda enabled: self.mute_btn.setChecked(not enabled))
        voice_row.addWidget(self.voice_status, 1)
        voice_row.addWidget(self.replay_btn)
        voice_row.addWidget(self.mute_btn)
        lay.addLayout(voice_row)
        lay.addWidget(self.restart_btn)
        lay.addWidget(self.finish_btn)
        lay.addLayout(row)

    def _toggle_narration(self, muted: bool):
        self.home.narration.blockSignals(True)
        self.home.narration.setChecked(not muted)
        self.home.narration.blockSignals(False)
        self.mute_btn.setText("Unmute" if muted else "Mute")
        self.replay_btn.setEnabled((not muted or self._drawing_step) and not self._paused)
        self.narration_toggled.emit(not muted)
        self._relayout()

    def set_voice_status(self, text: str):
        self.voice_status.setText(text)
        self.voice_status.setVisible(text == "Voice unavailable")
        self.replay_btn.setToolTip(text + ". Click to replay or retry narration.")
        self._relayout()

    def set_catalog(self, app_title: str, courses: list[tuple[str, str]]):
        """Populate the app's course list. Course/module IDs are stored as item data."""
        self.app_label.setText(app_title)
        self.course_selector.blockSignals(True)
        self.course_selector.clear()
        for course_id, title in courses:
            self.course_selector.addItem(title, course_id)
        self.course_selector.blockSignals(False)

    def set_modules(self, modules: list[tuple[str, str]]):
        self.module_selector.blockSignals(True)
        self.module_selector.clear()
        for module_id, title in modules:
            self.module_selector.addItem(title, module_id)
        self.module_selector.blockSignals(False)

    def _emit_course(self, index: int):
        value = self.course_selector.itemData(index) if index >= 0 else None
        if value is not None:
            self.course_changed.emit(str(value))

    def _emit_module(self, index: int):
        value = self.module_selector.itemData(index) if index >= 0 else None
        if value is not None:
            self.module_changed.emit(str(value))

    def set_state(self, lesson: str, counter: str, text: str, progress: tuple[int, int],
                  back_enabled: bool, next_label: str, next_enabled: bool = True):
        self._drawing_step = False
        self._retryable = False
        self.recovery_text.clear()
        self._back_enabled, self._next_enabled = back_enabled, next_enabled
        self.set_paused(False)
        self.on_home = False
        self.home.hide()
        self.lesson_view.show()
        self.set_immersive(False)
        self.set_automatic(False)
        self.set_completed(False)
        self.set_details()
        self.lesson.setText(lesson)
        self.counter.setText(counter)
        self.bar.setRange(0, max(1, progress[1]))
        self.bar.setValue(progress[0])
        self.text.setText(text)
        self.back_btn.setEnabled(back_enabled)
        self.next_btn.setText(next_label)
        self.next_btn.setEnabled(next_enabled)
        self.next_btn.setVisible(True)
        self.set_hint("")          # also re-docks the card

    def show_overview(self, course, modules, selected):
        self.on_home = True
        self.lesson_view.hide()
        self.home.show()
        self.set_immersive(False)
        self.home.set_course(course, modules, selected)
        self._relayout()

    def set_next_visible(self, visible: bool):
        self.next_btn.setVisible(visible)
        self._relayout()

    def set_completed(self, completed: bool, can_continue: bool = False):
        self.pause_btn.setVisible(not completed)
        self.restart_btn.setVisible(completed)
        self.finish_btn.setVisible(completed and can_continue)
        self._relayout()

    def set_paused(self, paused: bool):
        self._paused = paused
        self.pause_btn.setText("Resume" if paused else "Pause")
        self.back_btn.setEnabled(not paused and self._back_enabled)
        self.next_btn.setEnabled(not paused and self._next_enabled)
        self.replay_btn.setEnabled(not paused and (not self.mute_btn.isChecked() or self._drawing_step))
        self.check_again_btn.setEnabled(not paused)
        self._relayout()

    def set_drawing(self, enabled):
        self._drawing_step = enabled
        self.replay_btn.setEnabled(not self._paused and (not self.mute_btn.isChecked() or enabled))
        if enabled:
            self.replay_btn.setToolTip("Replay the drawing demonstration and narration.")
        self._relayout()

    def set_details(self, title="", success="", help_text=""):
        self.help_btn.setChecked(False)
        self.step_title.setText(title)
        self.expected.setText("Look for: " + success if success else "")
        self.help_text.setText(help_text)
        self.step_title.setVisible(bool(title) and not self.immersive)
        self.expected.setVisible(bool(success) and not self.immersive)
        self.help_btn.setVisible(bool(help_text) and not self.immersive)
        self.help_text.hide()
        self._relayout()

    def _show_help(self, visible: bool):
        self.help_text.setVisible(visible and not self.immersive)
        self.recovery_text.setVisible(visible and not self.immersive and bool(self.recovery_text.text()))
        self.check_again_btn.setVisible(visible and not self.immersive and (self._retryable or self._automatic))
        self.detection_status.setVisible(not self.immersive and (self._automatic or self._retryable)
                                         and not (visible and self.recovery_text.text()))
        self.help_btn.setText("Hide help" if visible else "I'm stuck")
        if self._automatic:
            self.next_btn.setVisible(visible)
        self._relayout()

    def set_retryable(self, active: bool):
        self._retryable = active
        self.help_btn.setVisible(not self.immersive and bool(active or self.help_text.text()))
        self._show_help(self.help_btn.isChecked())

    def set_recovery(self, text: str):
        self.recovery_text.setText(text)
        self.help_btn.setVisible(not self.immersive)
        self.help_btn.setChecked(True)
        self._show_help(True)

    def set_automatic(self, active: bool):
        self._automatic = active
        self.detection_status.setText("Watching for your action…" if active else "")
        self.detection_status.setVisible(active and not self.immersive)
        if active:
            self.next_btn.setText("Skip step")
            self.next_btn.setVisible(self.help_btn.isChecked())
        self._relayout()

    def set_detection_status(self, text: str):
        if self._automatic or self._retryable:
            self.detection_status.setText(text)
            neutral = text.startswith(('Watching', 'Detected', 'Checking'))
            self.recovery_text.setText('' if neutral else text)
            self._show_help(self.help_btn.isChecked())
            self._relayout()

    def set_immersive(self, active: bool):
        self.immersive = active
        for widget in (self.app_label, self.course_selector, self.module_selector, self.bar, self.text):
            widget.setVisible(not active)
        self.app_label.hide()
        self.course_selector.hide()
        self.module_selector.hide()
        self.voice_status.setVisible(not active and self.voice_status.text() == "Voice unavailable")
        self.step_title.setVisible(not active and bool(self.step_title.text()))
        self.expected.setVisible(not active and bool(self.expected.text()))
        self.help_btn.setVisible(not active and bool(self.help_text.text() or self._retryable))
        self.help_text.setVisible(not active and self.help_btn.isChecked())
        self.recovery_text.setVisible(not active and self.help_btn.isChecked() and bool(self.recovery_text.text()))
        self.check_again_btn.setVisible(not active and self.help_btn.isChecked() and (self._retryable or self._automatic))
        self.detection_status.setVisible(not active and self._automatic
                                         and not (self.help_btn.isChecked() and self.recovery_text.text()))
        if active:
            self.hint.hide()
        self._relayout()

    def set_hint(self, text: str, kind: str = "info"):
        """Show the guide's current message under the lesson text."""
        self.hint.setText(text)
        self.hint.setProperty("kind", kind)
        self.hint.style().unpolish(self.hint)
        self.hint.style().polish(self.hint)
        self.hint.setVisible(bool(text))
        self._relayout()           # the label's height changed: re-dock above the taskbar
