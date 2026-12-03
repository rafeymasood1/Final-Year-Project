"""Dydact's front end: a round "D" button docked bottom-right, just above the taskbar.

Click the D to open the menu:
    Course mode   (placeholder page for now)
    Query mode    the text box: type a target name or a plain-words request and press Enter;
                  the box emits `submitted(str)`. Results are shown with
                  `set_status(text, kind)` where kind is "info", "ok" or "error".
    Settings      capture options (see `settings_changed`)
    Quit Dydact   exit the program

The "-" and "×" buttons hide the dialog and leave the D button available.
"""

from __future__ import annotations

from ctypes import wintypes

from PySide6.QtCore import QRect, QStringListModel, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QCompleter,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..course.page import PRIMARY, SECONDARY
from ..overlay.overlay import ACCENT

MARGIN = 12  # logical px between the box and the screen / taskbar edge
LOGO = 52  # diameter of the D button
MENU_W = 210
PANEL_W = 380
CARD_PAD = 12  # inner padding of the page card (left/right)

TITLES = {
    "query": "What do you want to do?",
    "course": "Your next move",
    "settings": "Settings",
}

STYLE = f"""
QFrame#panel {{
    background: rgba(24, 24, 32, 240);
    border: 1px solid {ACCENT.name()};
    border-radius: 16px;
}}
QLabel {{ color: #E6E6F0; font: 10pt "Segoe UI"; }}
QLabel#title {{ font: 600 10pt "Segoe UI"; }}
QLabel#note {{ color: #9A9AB0; font: 9pt "Segoe UI"; }}
QLabel#status[kind="ok"] {{ color: #7EE787; }}
QLabel#status[kind="error"] {{ color: #FF7B72; }}
QLineEdit {{
    background: #2A2A36; color: white; font: 11pt "Segoe UI";
    border: 1px solid #44445A; border-radius: 6px; padding: 5px 8px;
}}
QLineEdit:focus {{ border-color: {ACCENT.name()}; }}
QSpinBox {{
    background: #2A2A36; color: white; font: 10pt "Segoe UI";
    border: 1px solid #44445A; border-radius: 6px; padding: 3px 6px;
}}
QSpinBox:disabled {{ color: #6A6A80; }}
QCheckBox {{ color: #E6E6F0; font: 10pt "Segoe UI"; spacing: 8px; }}
QCheckBox:disabled {{ color: #6A6A80; }}
QPushButton {{
    background: transparent; color: #9A9AB0; border: none; font: 11pt "Segoe UI";
}}
QPushButton:hover {{ color: white; }}
QPushButton#logo {{
    color: white; font: 700 20pt "Segoe UI";
    border: 2px solid rgba(255, 255, 255, 70); border-radius: {LOGO // 2}px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #9B7CFF, stop:1 #5E3FE0);
}}
QPushButton#logo:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #B197FF, stop:1 #7656F0);
}}
QPushButton#item {{
    text-align: left; color: #E6E6F0; font: 10.5pt "Segoe UI";
    padding: 9px 12px; border-radius: 6px;
}}
QPushButton#item:hover {{ background: rgba(124, 92, 255, 80); color: white; }}
QPushButton#item[active="true"] {{ color: {ACCENT.lighter(130).name()}; font-weight: 600; }}
"""


class PromptBox(QWidget):
    submitted = Signal(str)  # text typed in query mode
    quit_requested = Signal()
    mode_changed = Signal(str)  # "query" | "course" | "settings"
    folded = Signal()
    lesson_focus_requested = Signal()
    course_details_changed = Signal()
    settings_changed = Signal(bool, int)  # fast_capture, hide_delay_ms

    def __init__(self, screen, suggestions: list[str] = (), width: int = PANEL_W):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._restoring_app = False
        self._course_compact = False
        self._course_details = False
        self.course_entry_guard = None
        self.setStyleSheet(STYLE)
        self._screen = screen
        self._panel_w = width
        self._mode: str | None = None
        self._menu_buttons: dict[str, QPushButton] = {}
        self._pages: dict[str, QWidget] = {}
        self._wrapped: list[
            QLabel
        ] = []  # word-wrapped labels whose height we set explicitly

        # ---- the D button (always visible)
        self.logo = QPushButton(
            "D", objectName="logo", toolTip="Dydact", cursor=Qt.PointingHandCursor
        )
        self.logo.setFixedSize(LOGO, LOGO)
        self.logo.clicked.connect(self.toggle_menu)

        # ---- the D menu
        self.menu = QFrame(objectName="panel")
        self.menu.setFixedWidth(MENU_W)
        mlay = QVBoxLayout(self.menu)
        mlay.setContentsMargins(6, 6, 6, 6)
        mlay.setSpacing(2)
        for key, label in (
            ("course", "Course mode"),
            ("query", "Query mode"),
            ("settings", "Settings"),
        ):
            b = QPushButton(label, objectName="item", cursor=Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.show_mode(k))
            mlay.addWidget(b)
            self._menu_buttons[key] = b
        quit_button = QPushButton(
            "Quit Dydact", objectName="item", cursor=Qt.PointingHandCursor
        )
        quit_button.clicked.connect(self.quit_requested)
        mlay.addWidget(quit_button)
        self.menu.hide()

        # ---- the page card: header + one page per mode
        self.card = QFrame(objectName="panel")
        self.card.setFixedWidth(width)
        self.title = QLabel("", objectName="title")
        mini = QPushButton(
            "–", toolTip="Fold back into the D button", cursor=Qt.PointingHandCursor
        )
        close = QPushButton("✕", toolTip="Close dialog", cursor=Qt.PointingHandCursor)
        mini.clicked.connect(self.minimize)
        close.clicked.connect(self.minimize)
        head = QHBoxLayout()
        head.addWidget(self.title)
        head.addStretch()
        head.addWidget(mini)
        head.addWidget(close)

        clay = QVBoxLayout(self.card)
        clay.setContentsMargins(12, 8, 12, 12)
        clay.setSpacing(8)
        clay.addLayout(head)
        for key, page in (
            ("query", self._build_query(suggestions)),
            ("course", self._build_course()),
            ("settings", self._build_settings()),
        ):
            self._pages[key] = page
            clay.addWidget(page)
            page.hide()
        self.card.hide()

        # Immersive lessons use an action strip, never an empty lesson card.
        self.course_controls = QFrame(objectName="panel")
        controls = QHBoxLayout(self.course_controls)
        controls.setContentsMargins(10, 8, 10, 8)
        controls.setSpacing(6)
        self.compact_back = QPushButton("Back", cursor=Qt.PointingHandCursor)
        self.compact_replay = QPushButton("Replay", cursor=Qt.PointingHandCursor)
        self.compact_mute = QPushButton("Mute", cursor=Qt.PointingHandCursor)
        self.compact_next = QPushButton("Continue", cursor=Qt.PointingHandCursor)
        for button, source in ((self.compact_back, self.course_page.back_btn),
                               (self.compact_replay, self.course_page.replay_btn),
                               (self.compact_mute, self.course_page.mute_btn),
                               (self.compact_next, self.course_page.next_btn)):
            button.setStyleSheet(PRIMARY if button is self.compact_next else SECONDARY)
            button.clicked.connect(source.click)
            controls.addWidget(button)
        self.course_controls.hide()

        # Narration controls remain reachable through D when no panel is needed.
        menu_layout = self.menu.layout()
        self.menu_replay = QPushButton("Replay narration", objectName="item")
        self.menu_mute = QPushButton("Mute narration", objectName="item")
        self.menu_back = QPushButton("Previous step", objectName="item")
        self.menu_overview = QPushButton("Course overview", objectName="item")
        self.menu_pause = QPushButton("Pause lesson", objectName="item")
        self.menu_pause.clicked.connect(lambda: self._course_action(self.course_page.pause_btn))
        menu_layout.insertWidget(0, self.menu_pause)
        self.menu_pause.hide()
        self.menu_overview.clicked.connect(lambda: self._course_action(self.course_page.overview_btn))
        menu_layout.insertWidget(0, self.menu_overview)
        self.menu_overview.hide()
        for index, (button, source) in enumerate(((self.menu_replay, self.course_page.replay_btn),
                                                (self.menu_mute, self.course_page.mute_btn),
                                                (self.menu_back, self.course_page.back_btn))):
            button.clicked.connect(lambda _=False, source=source: self._course_action(source))
            menu_layout.insertWidget(index, button)
            button.hide()

        self.menu_details = QPushButton("Step details and help", objectName="item")
        self.menu_details.clicked.connect(self._toggle_course_details)
        menu_layout.insertWidget(0, self.menu_details)
        self.menu_details.hide()
        self.course_page.help_btn.toggled.connect(self._help_visibility_changed)
        self.menu_next = QPushButton("Skip step", objectName="item")
        self.menu_next.clicked.connect(lambda: self._course_action(self.course_page.next_btn))
        menu_layout.insertWidget(1, self.menu_next)
        self.menu_next.hide()

        root = QVBoxLayout(self)
        root.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        root.addWidget(self.card, 0, Qt.AlignRight)
        root.addWidget(self.course_controls, 0, Qt.AlignRight)
        root.addWidget(self.menu, 0, Qt.AlignRight)
        root.addWidget(self.logo, 0, Qt.AlignRight)

        self.esc_pressed = QShortcut(QKeySequence(Qt.Key_Escape), self).activated
        screen.availableGeometryChanged.connect(self.dock)  # taskbar moved / resized
        self._fit()
        for button in self.findChildren(QPushButton):
            button.clicked.connect(self._schedule_lesson_focus)

    def _schedule_lesson_focus(self):
        # Run after the button's action has updated the course/mode state.
        QTimer.singleShot(0, self._request_lesson_focus)

    def _request_lesson_focus(self):
        if self.mode == "course" and not self.course_page.on_home and not self.course_page._paused:
            self.lesson_focus_requested.emit()

    def nativeEvent(self, event_type, message):
        if (event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG")
                and self.mode == "course" and not self.course_page.on_home):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0021:  # WM_MOUSEACTIVATE
                return True, 3  # MA_NOACTIVATE: deliver the click, preserve keyboard focus.
        return super().nativeEvent(event_type, message)

    # ---- pages ----
    def _build_query(self, suggestions) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.input = QLineEdit(placeholderText="Type a target, e.g. pen   (Esc clears)")
        self.input.returnPressed.connect(self._submit)
        completer = QCompleter(QStringListModel(list(suggestions)), self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        self.input.setCompleter(completer)
        self.status = QLabel("", objectName="status", wordWrap=True)
        self.status.hide()
        self._wrapped.append(self.status)
        lay.addWidget(self.input)
        lay.addWidget(self.status)
        return page

    def _build_course(self) -> QWidget:
        from ..course.page import CoursePage
        self.course_page = CoursePage(self._wrapped, self.dock)
        return self.course_page

    def _build_settings(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.fast = QCheckBox("Fast capture")
        self.fast.setEnabled(False)
        self.fast_note = QLabel(
            "Hides Dydact from screenshots, so no hide-and-wait is needed.",
            objectName="note",
            wordWrap=True,
        )
        self._wrapped.append(self.fast_note)
        self.delay = QSpinBox()
        self.delay.setRange(0, 1000)
        self.delay.setSingleStep(25)
        self.delay.setValue(150)
        self.delay.setSuffix(" ms")
        row = QHBoxLayout()
        row.addWidget(QLabel("Hide delay"))
        row.addStretch()
        row.addWidget(self.delay)
        self.fast.toggled.connect(self._emit_settings)
        self.delay.valueChanged.connect(self._emit_settings)
        lay.addWidget(self.fast)
        lay.addWidget(self.fast_note)
        lay.addLayout(row)
        return page

    # ---- menu / modes ----
    @Slot()
    def toggle_menu(self):
        self.menu.setVisible(self.menu.isHidden())
        self._fit()

    @Slot(str)
    def show_mode(self, mode: str):
        if mode == "course" and self.course_entry_guard is not None and not self.course_entry_guard():
            self.menu.hide()
            self._fit()
            return
        self._mode = mode
        self.menu.hide()
        for k, page in self._pages.items():
            page.setVisible(k == mode)
        for k, b in self._menu_buttons.items():
            b.setProperty("active", k == mode)
            b.style().unpolish(b)
            b.style().polish(b)
        self.title.setText(TITLES[mode])
        self.card.show()
        self.mode_changed.emit(mode)
        self._fit()
        if mode == "query":
            self.activateWindow()
            self.input.setFocus()

    @Slot()
    def minimize(self):
        """Fold the page and menu away; only the D button stays."""
        self.card.hide()
        self.menu.hide()
        self._mode = None
        self.folded.emit()
        for b in self._menu_buttons.values():
            b.setProperty("active", False)
            b.style().unpolish(b)
            b.style().polish(b)
        self._fit()

    def restore_after_app(self):
        """Show the preserved view without activating Query or changing modes."""
        self._restoring_app = True
        try:
            self.show()
        finally:
            self._restoring_app = False

    @property
    def mode(self) -> str | None:
        return self._mode

    # ---- placement ----
    def _fit(self):
        self.dock()

    def _course_action(self, source):
        self.menu.hide()
        source.click()
        self._fit()

    def set_course_compact(self, active):
        if self._course_compact != active:
            self._course_compact = active
            self._fit()

    def reset_course_details(self):
        self._course_details = False

    def _help_visibility_changed(self, visible):
        self._course_details = visible
        self._fit()

    def _toggle_course_details(self):
        self._course_details = not self._course_details
        self.menu.hide()
        self.course_page.help_btn.setChecked(self._course_details)
        self._fit()
        self.course_details_changed.emit()

    def _sync_surfaces(self):
        page = self.course_page
        immersive = self._mode == "course" and page.immersive
        home = self._mode == "course" and page.on_home
        compact = self._mode == "course" and not home and self._course_compact and not page._paused
        has_content = self._mode != "course" or home or bool(page.text.text().strip() or page.hint.text().strip())
        self.card.setVisible(self._mode is not None and not immersive and has_content and (not compact or self._course_details))
        needs_action = not page.next_btn.isHidden() and page.next_btn.isEnabled()
        self.course_controls.setVisible(immersive and needs_action)
        self.compact_back.setVisible(page.back_btn.isEnabled())
        self.compact_next.setText(page.next_btn.text())
        self.compact_mute.setText(page.mute_btn.text())
        self.compact_replay.setEnabled(page.replay_btn.isEnabled())
        self.compact_replay.setToolTip(page.replay_btn.toolTip())
        self.menu_details.setVisible(compact)
        self.menu_details.setText("Hide step details" if self._course_details else "Step details and help")
        self.menu_next.setVisible(compact and page.next_btn.isEnabled())
        self.menu_replay.setVisible(immersive or compact)
        self.menu_replay.setEnabled(page.replay_btn.isEnabled())
        self.menu_mute.setVisible(immersive or compact)
        self.menu_mute.setText("Unmute narration" if page.mute_btn.isChecked() else "Mute narration")
        self.menu_back.setVisible((immersive or compact) and page.back_btn.isEnabled())
        self.menu_overview.setVisible(self._mode == "course" and not home)
        self.menu_pause.setVisible(self._mode == "course" and not home and not page.pause_btn.isHidden())
        self.menu_pause.setText("Resume lesson" if page._paused else "Pause lesson")
        if home:
            area = self._screen.availableGeometry()
            card_width = min(620, area.width()-2*MARGIN)
            menu_height = self.menu.layout().totalSizeHint().height()+8 if not self.menu.isHidden() else 0
            page.home.setFixedHeight(max(220, min(610, area.height()-LOGO-2*MARGIN-80-menu_height)))
            self.title.setText("Course library")
        elif self._mode == "course":
            self.title.setText(TITLES["course"])
            text_width = page.text.fontMetrics().horizontalAdvance(page.text.text())
            card_width = max(310, min(self._panel_w + 20, text_width + 36))
        else:
            card_width = 350 if self._mode == "settings" else self._panel_w
        self.card.setFixedWidth(card_width)

    @staticmethod
    def _invalidate_layout(layout):
        for index in range(layout.count()):
            item = layout.itemAt(index)
            nested = item.layout() or (item.widget().layout() if item.widget() else None)
            if nested:
                PromptBox._invalidate_layout(nested)
            if item.widget():
                item.widget().updateGeometry()
        layout.invalidate()

    def _wrap_labels(self):
        """A word-wrapped QLabel inside a fixed-width window reports a one-line height until it is
        laid out, so adjustSize() clipped long text. Give each label the height its text really
        needs at the card's inner width."""
        inner = self.card.width() - 2 * CARD_PAD - 2
        for lbl in self._wrapped:
            lbl.ensurePolished()  # use the stylesheet's font, not the default
            # heightForWidth respects a previous fixed height. Release it before
            # measuring new text, otherwise a shorter step can never shrink.
            lbl.setMinimumHeight(0)
            lbl.setMaximumHeight(16777215)
            visible = lbl.isVisibleTo(self.card)
            measured = lbl.fontMetrics().boundingRect(
                QRect(0, 0, inner, 100000), Qt.TextWordWrap, lbl.text()
            ).height()
            lbl.setFixedHeight(measured + 2 if visible and lbl.text() else 0)

    @Slot()
    def dock(self):
        """Bottom-right of the screen's work area (= above the taskbar)."""
        if self.layout() is None:
            return
        self._sync_surfaces()
        self._wrap_labels()
        # A page may have just been hidden. Recompute the height from the
        # current layout before positioning the window against the taskbar.
        layout = self.layout()
        height, width = LOGO, LOGO
        for panel in (self.card, self.course_controls, self.menu):
            if not panel.isHidden():
                panel.setMinimumHeight(0)
                panel.setMaximumHeight(16777215)
                self._invalidate_layout(panel.layout())
                panel.layout().activate()
                hint = panel.layout().totalSizeHint()
                measured_height = (panel.layout().totalHeightForWidth(panel.width())
                                   if panel.layout().hasHeightForWidth() else hint.height())
                panel_height = measured_height if measured_height >= 0 else hint.height()
                panel.setFixedHeight(panel_height)
                height += panel_height + layout.spacing()
                width = max(width, panel.width() if panel is not self.course_controls else hint.width())
        if not self.course_controls.isHidden():
            self.course_controls.setFixedWidth(self.course_controls.layout().totalSizeHint().width())
        if not self.menu.isHidden():
            width = max(width, MENU_W)
        self.setFixedWidth(width)
        self.setFixedHeight(height)
        layout.invalidate()
        layout.activate()
        area = self._screen.availableGeometry()
        x = area.right() - self.width() - MARGIN + 1
        y = area.bottom() - self.height() - MARGIN + 1
        self.move(
            max(area.left(), x), max(area.top(), y)
        )  # never push the top off-screen

    def showEvent(self, e):
        super().showEvent(e)
        self.dock()
        if self._mode == "query" and not self._restoring_app:
            self.activateWindow()
            self.input.setFocus()

    # ---- state (used by main.Guide) ----
    def set_status(self, text: str, kind: str = "info"):
        self.status.setText(text)
        self.status.setProperty("kind", kind)
        self.status.style().unpolish(self.status)  # re-apply the [kind=...] rule
        self.status.style().polish(self.status)
        self.status.setVisible(bool(text))
        if self._mode == "course":
            self.course_page.set_hint(text, kind)   # show the guide's messages in Course mode
        self.dock()  # height may have changed: stay above taskbar

    def set_busy(self, busy: bool):
        self.input.setReadOnly(busy)

    def set_fast_capture_available(self, ok: bool):
        """main.py calls this once Windows has (or hasn't) excluded our windows from capture."""
        self.fast.blockSignals(True)
        self.fast.setEnabled(ok)
        self.fast.setChecked(ok)
        self.fast.blockSignals(False)
        self.fast_note.setText(
            "Hides Dydact from screenshots, so no hide-and-wait is needed."
            if ok
            else "Not available on this system - the hide delay below is used instead."
        )
        self.dock()
        self._emit_settings()

    def _emit_settings(self, *_):
        fast = self.fast.isEnabled() and self.fast.isChecked()
        self.delay.setEnabled(not fast)
        self.settings_changed.emit(fast, self.delay.value())

    def _submit(self):
        text = self.input.text().strip()
        if text and not self.input.isReadOnly():
            self.submitted.emit(text)
