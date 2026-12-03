"""First-course tutor selection with code-drawn characters and explicit voice previews."""
import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPainterPath, QPen, QPolygonF, QShortcut
from PySide6.QtWidgets import QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ..course.speech import CourseSpeech
from ..course.tutors import TUTORS, tutor_by_id


class TutorAvatar(QWidget):
    def __init__(self, tutor, parent=None):
        super().__init__(parent)
        self.tutor = tutor
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.timer = QTimer(self, interval=50)
        self.timer.timeout.connect(self.update)
        self.setAccessibleName(f"{tutor.name}, a friendly {tutor.character}")

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(self.width()/160, self.height()/160)
        p.translate(0, math.sin(time.monotonic()*1.8)*1.5)
        accent = QColor(self.tutor.color)
        halo = QColor(accent)
        halo.setAlpha(24)
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QRectF(8, 8, 144, 144))
        shadow = QColor("#090711")
        shadow.setAlpha(60)
        p.setBrush(shadow)
        p.drawEllipse(QRectF(42, 137, 76, 9))
        p.setBrush(accent)
        kind = self.tutor.character
        if kind == "star":
            p.drawEllipse(QRectF(31, 31, 98, 104))
            p.setBrush(QColor("#E8DFFF"))
            p.drawEllipse(QRectF(41, 44, 78, 78))
            p.setBrush(QColor("#544080"))
            p.drawRoundedRect(QRectF(46, 57, 68, 42), 19, 19)
            p.setBrush(QColor("#FFE4A3"))
            points = []
            for i in range(10):
                angle, radius = -math.pi/2+i*math.pi/5, 18 if i % 2 == 0 else 8
                points.append(QPointF(118+math.cos(angle)*radius, 35+math.sin(angle)*radius))
            p.drawPolygon(QPolygonF(points))
        elif kind == "fox":
            p.drawPolygon(QPolygonF([QPointF(34, 75), QPointF(35, 20), QPointF(74, 53)]))
            p.drawPolygon(QPolygonF([QPointF(86, 53), QPointF(125, 20), QPointF(126, 75)]))
            p.drawRoundedRect(QRectF(30, 48, 100, 86), 37, 37)
            p.setBrush(QColor("#FFE8D0"))
            p.drawEllipse(QRectF(39, 79, 45, 47))
            p.drawEllipse(QRectF(77, 79, 45, 47))
            p.setBrush(QColor("#D87A70"))
            p.drawPolygon(QPolygonF([QPointF(42, 54), QPointF(42, 33), QPointF(60, 51)]))
            p.drawPolygon(QPolygonF([QPointF(100, 51), QPointF(118, 33), QPointF(118, 54)]))
            p.setBrush(QColor("#463033"))
            p.drawEllipse(QRectF(74, 103, 12, 8))
        elif kind == "sprout":
            p.drawRoundedRect(QRectF(38, 57, 84, 78), 30, 30)
            p.setPen(QPen(accent, 6, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(80, 60), QPointF(80, 30))
            p.setPen(Qt.NoPen)
            for flip in (-1, 1):
                leaf = QPainterPath(QPointF(80, 43))
                leaf.cubicTo(80+flip*42, 48, 80+flip*45, 10, 80+flip*14, 21)
                leaf.cubicTo(80+flip*2, 26, 80, 34, 80, 43)
                p.drawPath(leaf)
            p.setBrush(QColor("#C7F0C5"))
            p.drawRoundedRect(QRectF(42, 111, 76, 19), 9, 9)
        else:
            p.setPen(QPen(accent, 5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(80, 47), QPointF(80, 26))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QRectF(73, 17, 14, 14))
            p.drawRoundedRect(QRectF(22, 72, 16, 32), 6, 6)
            p.drawRoundedRect(QRectF(122, 72, 16, 32), 6, 6)
            p.drawRoundedRect(QRectF(33, 45, 94, 87), 23, 23)
            p.setBrush(QColor("#24465B"))
            p.drawRoundedRect(QRectF(43, 66, 74, 40), 14, 14)
        eyes_y = 76 if kind == "star" else 82
        dark_face = kind in ("star", "robot")
        p.setBrush(QColor("#F7F4FF" if dark_face else "#30333E"))
        blinking = time.monotonic() % 4.8 < .12
        for x in (61, 93):
            p.drawRoundedRect(QRectF(x, eyes_y, 7, 2 if blinking else 11), 3, 3)
        p.setPen(QPen(QColor("#3E3448"), 2.5, Qt.SolidLine, Qt.RoundCap))
        mouth = QPainterPath(QPointF(71, 115))
        mouth.quadTo(80, 123, 89, 115)
        p.drawPath(mouth)


class TutorCard(QPushButton):
    def __init__(self, tutor, compact=False):
        super().__init__()
        self.tutor, self.compact = tutor, compact
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(204 if compact else 280)
        self.setMinimumWidth(160)
        self.setAccessibleName(f"{tutor.name}. {tutor.description}. Select and hear a voice sample.")
        self.avatar = TutorAvatar(tutor, self)
        self.toggled.connect(lambda *_: self.update())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        size = 108 if self.compact else 150
        self.avatar.setGeometry((self.width()-size)//2, 9, size, size)

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        accent = QColor(self.tutor.color)
        p.setBrush(QColor("#30263F" if self.isChecked() else "#272231" if self.underMouse() else "#211C2A"))
        p.setPen(QPen(accent if self.isChecked() or self.hasFocus() else QColor("#3A3048"), 2 if self.isChecked() else 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 18, 18)
        y = 121 if self.compact else 170
        p.setPen(QColor("#FAF6FF"))
        p.setFont(QFont("Segoe UI", 15, QFont.DemiBold))
        p.drawText(QRectF(8, y, self.width()-16, 30), Qt.AlignCenter, self.tutor.name)
        p.setPen(QColor("#BFB4CF"))
        p.setFont(QFont("Segoe UI", 9))
        p.drawText(QRectF(8, y+29, self.width()-16, 24), Qt.AlignCenter, self.tutor.description)
        p.setPen(accent)
        p.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        p.drawText(QRectF(8, self.height()-31, self.width()-16, 22), Qt.AlignCenter,
                   "PLAY AGAIN" if self.isChecked() else "HEAR MY VOICE")
        if self.isChecked():
            p.setPen(Qt.NoPen)
            p.setBrush(accent)
            p.drawEllipse(QRectF(self.width()-26, 13, 12, 12))


class TutorPicker(QWidget):
    chosen = Signal(str)

    def __init__(self, screen, parent=None, preview=None):
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.screen = screen
        self.preview = preview or CourseSpeech(self)
        self.selected_id = None
        self._preview_request = 0
        self._prepared = False
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Choose your Dydact tutor")
        self.setAccessibleName("Choose your tutor and preview their voice")
        compact = screen.availableGeometry().width() < 1050
        self.resize(min(740 if compact else 1000, screen.availableGeometry().width()-40),
                    min(720 if compact else 540, screen.availableGeometry().height()-40))
        self.setStyleSheet("QLabel { color: #F6F1FF; background: transparent; font: 10pt 'Segoe UI'; }"
                           "QPushButton#continue { background: #9875EF; color: #171020; border: none; border-radius: 11px;"
                           " padding: 13px 22px; font: 600 11pt 'Segoe UI'; }"
                           "QPushButton#continue:hover { background: #B69AFF; }"
                           "QPushButton#continue:disabled { background: #342B42; color: #8F839F; }")
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 24)
        root.setSpacing(14)
        top = QHBoxLayout()
        eyebrow = QLabel("A LITTLE PERSONALITY. A CLEAR WAY FORWARD.")
        eyebrow.setStyleSheet("color: #B9A1E7; font: 600 8pt 'Segoe UI';")
        top.addWidget(eyebrow)
        top.addStretch()
        close = QPushButton("×", cursor=Qt.PointingHandCursor)
        close.setFixedSize(30, 30)
        close.setAccessibleName("Close tutor selection")
        close.setStyleSheet("color: #CBBEDD; background: transparent; border: none; font: 18pt 'Segoe UI';")
        close.clicked.connect(self.close)
        top.addWidget(close)
        root.addLayout(top)
        heading = QLabel("Meet your tutor.")
        heading.setStyleSheet("font: 600 27pt 'Segoe UI';")
        root.addWidget(heading)
        root.addWidget(QLabel("Four friendly faces. Tap one to hear their voice."))
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(14)
        self.cards = {}
        self.group = QButtonGroup(self)
        for i, tutor in enumerate(TUTORS):
            card = TutorCard(tutor, compact)
            self.cards[tutor.id] = card
            self.group.addButton(card)
            card.clicked.connect(lambda checked=False, key=tutor.id: self.select(key))
            columns = 2 if compact else 4
            grid.addWidget(card, i//columns, i % columns)
        content = QWidget()
        content.setLayout(grid)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }")
        self.scroll.setWidget(content)
        content.setAutoFillBackground(False)
        root.addWidget(self.scroll, 1)
        footer = QHBoxLayout()
        self.status = QLabel("Tap a tutor to hear them.")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #BFB3CF; font: 9pt 'Segoe UI';")
        footer.addWidget(self.status, 1)
        self.continue_btn = QPushButton("Choose a tutor", objectName="continue", cursor=Qt.PointingHandCursor)
        self.continue_btn.setEnabled(False)
        self.continue_btn.clicked.connect(self.confirm)
        footer.addWidget(self.continue_btn)
        root.addLayout(footer)
        self.preview.status_changed.connect(self._voice_status)
        self.preview.session_finished.connect(self._voice_finished)
        QShortcut(QKeySequence(Qt.Key_Escape), self).activated.connect(self.close)
        QShortcut(QKeySequence(Qt.Key_Return), self).activated.connect(self.confirm)

    def open_picker(self, selected_id=None):
        self.preview.stop()
        if selected_id and tutor_by_id(selected_id):
            self.selected_id = selected_id
            self.cards[selected_id].setChecked(True)
            self.continue_btn.setText(f"Learn with {tutor_by_id(selected_id).name} →")
            self.continue_btn.setEnabled(True)
        bounds = self.screen.availableGeometry()
        self.move(bounds.center().x()-self.width()//2, bounds.center().y()-self.height()//2)
        self.show()
        self.raise_()
        self.activateWindow()
        if not self._prepared:
            self._prepared = True
            for tutor in TUTORS:
                if not self.preview.register_clip(tutor.sample, tutor.sample_path, voice=tutor.voice):
                    self.preview.prepare(tutor.sample, voice=tutor.voice)

    def select(self, tutor_id):
        tutor = tutor_by_id(tutor_id)
        if tutor is None:
            return
        self.selected_id = tutor.id
        self.cards[tutor.id].setChecked(True)
        self.continue_btn.setEnabled(True)
        self.continue_btn.setText(f"Learn with {tutor.name} →")
        self._preview_request += 1
        self.preview.set_voice(tutor.voice)
        self.status.setText(f"Getting {tutor.name}’s sample ready…")
        self.preview.say(tutor.sample, request_id=self._preview_request)

    def confirm(self):
        if self.selected_id:
            self.chosen.emit(self.selected_id)

    def _voice_status(self, text):
        tutor = tutor_by_id(self.selected_id)
        if tutor is None:
            return
        if text == "Voice unavailable":
            self.status.setText("Sample unavailable. Tap the tutor to retry.")
        elif text != "Preparing voice...":
            self.status.setText(f"Listening to {tutor.name}…")

    def _voice_finished(self, request, success):
        tutor = tutor_by_id(self.selected_id)
        if request == self._preview_request and tutor:
            self.status.setText(f"That's {tutor.name}. Tap again to replay." if success
                                else "Sample unavailable. Tap the tutor to retry.")

    def hideEvent(self, event):
        self.preview.stop()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.preview.stop()
        super().closeEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor("#17131F"))
        p.setPen(QPen(QColor("#574268"), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 24, 24)
