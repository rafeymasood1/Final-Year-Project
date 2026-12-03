"""Quiet, browsable course overview. Selection never starts playback."""
import re

from PySide6.QtCore import Qt, QRectF, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel,
    QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)


class ProjectPreview(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(76)
        self.setAccessibleName("Example project: three colored rectangular tiles arranged on an artboard")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#242137"))
        p.drawRoundedRect(QRectF(self.rect()), 10, 10)
        width = min(260, self.width()-32)
        x = (self.width()-width)/2
        p.setBrush(QColor("#F4F0EB"))
        p.drawRoundedRect(QRectF(x, 8, width, 60), 5, 5)
        for i, color in enumerate(("#7560DE", "#F0AC63", "#57B9A2")):
            p.fillRect(QRectF(x+16+i*(width-24)/3, 18, (width-48)/3, 40), QColor(color))


class CourseHome(QWidget):
    course_selected = Signal(str)
    lesson_selected = Signal(str)
    begin_clicked = Signal()
    narration_changed = Signal(bool)
    reset_lesson_clicked = Signal()
    reset_course_clicked = Signal()
    tutor_requested = Signal()

    def __init__(self):
        super().__init__()
        from .page import PRIMARY, SECONDARY, SELECTOR, BAR

        self.lesson_buttons = {}
        self._group = QButtonGroup(self)
        self._can_begin = False
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        self.course_selector = QComboBox()
        self.course_selector.setStyleSheet(SELECTOR)
        self.course_selector.currentIndexChanged.connect(self._course_changed)
        self.course_selector.hide()
        root.addWidget(self.course_selector)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.scroll = scroll
        content = QWidget()
        self.content = content
        body = QVBoxLayout(content)
        body.setContentsMargins(2, 2, 8, 2)
        body.setSpacing(8)
        self.eyebrow = QLabel("ILLUSTRATOR  /  BEGINNER")
        self.eyebrow.setMinimumHeight(16)
        self.eyebrow.setStyleSheet("color: #BBA7F7; font: 600 9pt 'Segoe UI';")
        self.heading = QLabel("", wordWrap=True)
        self.heading.setStyleSheet("color: white; font: 600 22pt 'Segoe UI';")
        self.description = QLabel("", wordWrap=True)
        self.description.setStyleSheet("color: #C9C7D8; font: 10pt 'Segoe UI';")
        self.preview = ProjectPreview()
        self.facts = QLabel("")
        self.facts.setWordWrap(True)
        self.facts.setStyleSheet("color: #A8A5BD; font: 9pt 'Segoe UI';")
        self.progress_label = QLabel("")
        self.progress_label.setStyleSheet("color: #BBA7F7; font: 600 9pt 'Segoe UI';")
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(5)
        self.progress_bar.setStyleSheet(BAR)
        self.lesson_heading = QLabel("CHOOSE YOUR LESSON")
        self.lesson_heading.setStyleSheet("color: #DBD2F7; font: 600 9pt 'Segoe UI';")
        for widget in (self.eyebrow, self.heading, self.description, self.preview):
            body.addWidget(widget)
        facts_row = QHBoxLayout()
        facts_row.addWidget(self.facts, 1)
        facts_row.addWidget(self.progress_label)
        body.addLayout(facts_row)
        body.addWidget(self.progress_bar)
        body.addWidget(self.lesson_heading)
        self.lesson_list = QVBoxLayout()
        self.lesson_list.setSpacing(8)
        body.addLayout(self.lesson_list)
        body.addStretch()
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        self.selection_note = QLabel("", wordWrap=True)
        self.selection_note.setStyleSheet("color: #C8C2D8; font: 9pt 'Segoe UI';")
        root.addWidget(self.selection_note)
        self.reset_panel = QFrame()
        self.reset_panel.setStyleSheet("QFrame { background: #282331; border-radius: 8px; }")
        reset_layout = QVBoxLayout(self.reset_panel)
        reset_layout.setContentsMargins(10, 8, 10, 8)
        self.reset_notice = QLabel("Clear completion marks and saved checkpoints? Your Illustrator artwork stays unchanged.", wordWrap=True)
        self.reset_notice.setStyleSheet("color: #D8C9DF; font: 9pt 'Segoe UI';")
        reset_layout.addWidget(self.reset_notice)
        reset_actions = QHBoxLayout()
        self.reset_lesson_btn = QPushButton("Reset lesson", cursor=Qt.PointingHandCursor)
        self.reset_course_btn = QPushButton("Reset course", cursor=Qt.PointingHandCursor)
        self.reset_cancel_btn = QPushButton("Cancel", cursor=Qt.PointingHandCursor)
        for button in (self.reset_lesson_btn, self.reset_course_btn, self.reset_cancel_btn):
            button.setStyleSheet(SECONDARY)
            reset_actions.addWidget(button)
        self.reset_lesson_btn.clicked.connect(self.reset_lesson_clicked)
        self.reset_course_btn.clicked.connect(self.reset_course_clicked)
        self.reset_cancel_btn.clicked.connect(lambda: self.reset_btn.setChecked(False))
        reset_layout.addLayout(reset_actions)
        self.reset_panel.hide()
        root.addWidget(self.reset_panel)
        footer = QHBoxLayout()
        self.narration = QCheckBox("Spoken guidance")
        self.narration.setChecked(True)
        self.narration.setStyleSheet("color: #C9C7D8; font: 9pt 'Segoe UI';")
        self.narration.toggled.connect(self.narration_changed)
        self.begin_btn = QPushButton("Start lesson", cursor=Qt.PointingHandCursor)
        self.begin_btn.setStyleSheet(PRIMARY)
        self.begin_btn.clicked.connect(self.begin_clicked)
        footer.addWidget(self.narration)
        self.tutor_btn = QPushButton("Choose tutor", cursor=Qt.PointingHandCursor)
        self.tutor_btn.setStyleSheet("QPushButton { background: transparent; color: #C8B4FA; border: none; font: 9pt 'Segoe UI'; padding: 5px; } QPushButton:hover { color: white; }")
        self.tutor_btn.clicked.connect(self.tutor_requested)
        footer.addWidget(self.tutor_btn)
        self.reset_btn = QPushButton("Reset progress", cursor=Qt.PointingHandCursor)
        self.reset_btn.setCheckable(True)
        self.reset_btn.setStyleSheet("QPushButton { background: transparent; color: #AAA4BD; border: none; font: 9pt 'Segoe UI'; padding: 5px; } QPushButton:hover { color: white; }")
        self.reset_btn.toggled.connect(self._show_reset)
        footer.addWidget(self.reset_btn)
        footer.addStretch()
        footer.addWidget(self.begin_btn)
        root.addLayout(footer)

    def _show_reset(self, visible):
        self.reset_panel.setVisible(visible)
        self.begin_btn.setEnabled(self._can_begin and not visible)

    def show_reset_error(self):
        self.reset_notice.setText("Progress could not be reset. Please try again. Your saved progress has been kept.")

    def _course_changed(self, index):
        course_id = self.course_selector.itemData(index)
        if course_id is not None:
            self.course_selected.emit(str(course_id))

    def set_courses(self, courses, selected):
        self.course_selector.blockSignals(True)
        self.course_selector.clear()
        for course_id, title in courses:
            self.course_selector.addItem(title, course_id)
        self.course_selector.setCurrentIndex(self.course_selector.findData(selected))
        self.course_selector.blockSignals(False)
        self.course_selector.setVisible(len(courses) > 1)

    def set_course(self, course, modules, selected):
        self.reset_btn.setChecked(False)
        self.heading.setText(course.get("title", "Choose a course"))
        self.eyebrow.setText(f"{course.get('app_title', 'Illustrator').upper()}  /  {course.get('level', 'Self-paced').upper()}")
        self.description.setText(course.get("description", "Choose a lesson to see what you'll learn."))
        self.preview.setVisible(course.get("preview") == "color_study")
        duration = course.get("duration", "")
        self.facts.setText("  •  ".join(filter(None, (f"{len(modules)} lessons", f"About {duration}" if duration else "", "Learn in your own app"))))
        self.facts.setToolTip(course.get("preparation", ""))
        completed = sum(m.get("completed", m["status"] == "Completed") for m in modules)
        self.progress_label.setText(f"{completed}/{len(modules)} completed")
        self.progress_bar.setRange(0, max(1, len(modules)))
        self.progress_bar.setValue(completed)
        while self.lesson_list.count():
            widget = self.lesson_list.takeAt(0).widget()
            self._group.removeButton(widget)
            widget.hide()
            widget.deleteLater()
        self.lesson_buttons = {}
        for i, module in enumerate(modules):
            button = QPushButton(cursor=Qt.PointingHandCursor)
            button.setCheckable(True)
            button.setMinimumHeight(94)
            button.setStyleSheet(
                "QPushButton { background: #20212E; border: 1px solid #393949; border-radius: 9px; padding: 0; }"
                "QPushButton:hover { background: #2A293B; border-color: #766A99; }"
                "QPushButton:checked { background: #2B2441; border: 1px solid #B9A0FA; }")
            button.setAccessibleName(module["title"] + ". " + module["status"])
            button.setAccessibleDescription(module["goal"])
            layout = QVBoxLayout(button)
            layout.setContentsMargins(13, 10, 13, 10)
            layout.setSpacing(4)
            top = QHBoxLayout()
            name = QLabel(f"{i+1:02}   " + re.sub(r"^\d+\.\s*", "", module["title"]))
            name.setStyleSheet("font: 600 10pt 'Segoe UI'; color: #F3EDF9;")
            status = QLabel(module["status"])
            status.setStyleSheet("font: 9pt 'Segoe UI'; color: #BBA7F7;")
            top.addWidget(name, 1)
            top.addWidget(status)
            goal = QLabel(module["goal"], wordWrap=True)
            goal.setStyleSheet("font: 9pt 'Segoe UI'; color: #B7B3C8;")
            details = QLabel(module.get("duration", "Self-paced"))
            details.setStyleSheet("font: 8pt 'Segoe UI'; color: #918CA6;")
            for label in (name, status, goal, details):
                label.setAttribute(Qt.WA_TransparentForMouseEvents)
            layout.addLayout(top)
            layout.addWidget(goal)
            layout.addWidget(details)
            button.clicked.connect(lambda _=False, value=module["id"]: self.lesson_selected.emit(value))
            self._group.addButton(button)
            self.lesson_list.addWidget(button)
            self.lesson_buttons[module["id"]] = button
            button.setChecked(module["id"] == selected)
        current = next((m for m in modules if m["id"] == selected), None)
        self._can_begin = bool(current and current.get("available", True))
        self.begin_btn.setEnabled(self._can_begin)
        has_progress = any(m.get("completed") or m["status"] in ("In progress", "Reviewing") for m in modules)
        self.reset_btn.setEnabled(has_progress)
        self.reset_course_btn.setEnabled(has_progress)
        self.reset_lesson_btn.setEnabled(bool(current and (current.get("completed") or current["status"] in ("In progress", "Reviewing"))))
        self.reset_notice.setText("Clear completion marks and saved checkpoints? Your Illustrator artwork stays unchanged.")
        if current:
            self.begin_btn.setText(current["action"])
            self.selection_note.setText(current.get("note", current["goal"]))
        else:
            self.selection_note.setText("No lessons are available in this course.")
