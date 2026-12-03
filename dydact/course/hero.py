"""A click-through typography stage for short narrated lesson openings."""
from __future__ import annotations

import re

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPen,
    QRadialGradient,
    QTextCharFormat,
    QTextLayout,
)
from PySide6.QtWidgets import QApplication, QWidget

from ..overlay.overlay import exclude_from_capture


def text_phrases(text: str) -> tuple[str, ...]:
    """Display complete sentences; never cut at a word limit, colon, or semicolon."""
    text = text.strip()
    sentences, start = [], 0
    abbreviations = {"e.g.", "i.e.", "etc.", "mr.", "mrs.", "ms.", "dr.", "vs.", "fig.", "no."}
    for end in re.finditer(r'''[.!?]+["”’']*(?=\s|$)''', text):
        prefix = text[:end.end()].rstrip('"”’\'')
        word = prefix.split()[-1]
        if word.lower() in abbreviations or re.fullmatch(r"(?:[A-Za-z]\.)+", word):
            continue
        sentence = text[start:end.end()].strip()
        if sentence:
            sentences.append(sentence)
        start = end.end()
    if text[start:].strip():
        sentences.append(text[start:].strip())
    return tuple(sentences)


class LessonHero(QWidget):
    def __init__(self, screen=None):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._screen = screen or QApplication.primaryScreen()
        self._phrases = ()
        self._text = ""
        self._title = ""
        self._visual = ""
        self._index = 0
        self._progress = 0.0
        self._reveal = 1.0
        self._static = False
        self._practice = False
        self._settled = False
        self._step_label = "01"
        self._resume_visible = False
        self._transition = QVariantAnimation(self, duration=440)
        self._transition.setStartValue(0.0)
        self._transition.setEndValue(1.0)
        self._transition.setEasingCurve(QEasingCurve.OutCubic)
        self._transition.valueChanged.connect(self._animate)
        if self._screen:
            self._screen.availableGeometryChanged.connect(self._resize_to_screen)

    def _resize_to_screen(self):
        if self._screen:
            self.setGeometry(self._screen.availableGeometry())

    def present(self, title: str, text: str, phrases: tuple[str, ...], *, animated=True,
                practice=False, step_number=1, visual=""):
        self._resize_to_screen()
        self._title, self._text = title, text
        # Narration is authoritative. Legacy custom fragments cannot reintroduce
        # half-sentence displays through a different caller or lesson file.
        self._phrases = text_phrases(text)
        self._visual = visual
        self._index, self._progress = 0, 0.0
        self._static = not animated
        self._practice, self._settled = practice, practice and not animated
        self._step_label = f"{step_number:02}" if step_number is not None else "COMPLETE"
        self.setAccessibleName(title)
        self.setAccessibleDescription(text)
        self.show()
        exclude_from_capture(self)
        if animated:
            self._transition.start()
        else:
            self.show_static()

    def clear(self):
        self._resume_visible = False
        self._transition.stop()
        self.hide()

    def pause(self):
        self._resume_visible = not self.isHidden()
        if self._transition.state() == QAbstractAnimation.Running:
            self._transition.pause()
        self.hide()

    def resume(self):
        if self._resume_visible:
            self._resize_to_screen()
            self.show()
            if self._transition.state() == QAbstractAnimation.Paused:
                self._transition.resume()
            self._resume_visible = False

    def show_static(self):
        self._static = True
        self._transition.stop()
        self._reveal = 1.0
        if self._practice:
            self._settled = True
        self.update()

    def settle(self):
        """Keep practice instructions readable above the canvas after narration."""
        self.show_static()

    def position(self, position: int, duration: int):
        if self.isHidden() or self._static or duration <= 0 or not self._phrases:
            return
        fraction = max(0.0, min(1.0, position / duration))
        self._progress = (self._index + fraction) / len(self._phrases)
        self.update()

    def sentence(self, index: int):
        """Switch only when this sentence's audio actually enters playback."""
        if self.isHidden() or self._static or not 0 <= index < len(self._phrases):
            return
        self._index = index
        self._progress = index / len(self._phrases)
        self._transition.stop()
        self._reveal = 1.0  # show the entire sentence when its first word plays
        self.update()

    def _animate(self, value):
        self._reveal = float(value)
        self.update()

    @staticmethod
    def _font(pixels: int, *, bold=False, tracking=0.0):
        font = QFont("Bahnschrift")
        font.setStyleHint(QFont.SansSerif)
        font.setPixelSize(pixels)
        font.setWeight(QFont.Bold if bold else QFont.Normal)
        font.setLetterSpacing(QFont.AbsoluteSpacing, tracking)
        return font

    def _sentence_layout(self, text, width, height, pixels):
        """Wrap and fit the whole sentence instead of dividing it into screens."""
        while True:
            layout = QTextLayout(text, self._font(pixels, bold=True, tracking=-.4))
            if not self._static:
                words = list(re.finditer(r"\b[\w']+\b", text))
                if words:
                    accent = QTextCharFormat()
                    accent.setForeground(QColor("#BEA3FF"))
                    span = QTextLayout.FormatRange()
                    span.start, span.length, span.format = words[-1].start(), len(words[-1].group()), accent
                    layout.setFormats([span])
            layout.beginLayout()
            measured_height = 0.0
            while True:
                line = layout.createLine()
                if not line.isValid():
                    break
                line.setLineWidth(width)
                line.setPosition(QPointF((width-line.naturalTextWidth()) / 2, measured_height))
                measured_height += line.height() * 1.12
            layout.endLayout()
            if measured_height <= height or pixels <= 14:
                return layout, measured_height
            pixels -= 2

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        width, height = self.width(), self.height()
        if self._practice:
            self._paint_practice(p, width, height)
            return
        bounds = QRectF(self.rect())
        background = QLinearGradient(0, 0, width, height)
        background.setColorAt(0, QColor(12, 15, 25, 248))
        background.setColorAt(1, QColor(19, 17, 34, 248))
        p.fillRect(bounds, background)
        for center, radius, color in (
            (QPointF(width * .3, height * .4), width * .42, QColor(115, 70, 240, 48)),
            (QPointF(width * .76, height * .6), width * .3, QColor(56, 203, 187, 24)),
        ):
            glow = QRadialGradient(center, radius)
            glow.setColorAt(0, color)
            glow.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(bounds, glow)

        margin = max(28, min(72, width * .055))
        p.setPen(QColor("#D5C5FF"))
        p.setFont(self._font(16, bold=True, tracking=4))
        p.drawText(QRectF(margin, margin, 240, 28), Qt.AlignLeft, "DYDACT / LEARN")
        p.setPen(QColor("#77758C"))
        p.setFont(self._font(11, tracking=2))
        p.drawText(QRectF(width - margin - 250, margin, 250, 28),
                   Qt.AlignRight | Qt.AlignVCenter, f"ILLUSTRATOR  /  {self._step_label}")

        # A sparse path and anchor points echo Illustrator's visual vocabulary.
        p.setPen(QPen(QColor(170, 148, 237, 45), 1))
        p.drawLine(QPointF(margin, height * .29), QPointF(margin, height * .7))
        for y in (height * .29, height * .7):
            p.fillRect(QRectF(margin - 3, y - 3, 6, 6), QColor("#766393"))

        p.setFont(self._font(12, tracking=3))
        p.setPen(QColor("#A89DBE"))
        p.drawText(QRectF(margin, height * .23, width - 2 * margin, 30),
                   Qt.AlignCenter, self._title.upper())

        if self._visual:
            self._paint_example(p, width, height)

        text = self._text if self._static else self._phrases[self._index]
        text = text.strip()
        size = min(92, max(32, round(width * .064))) if not self._static else min(46, max(23, round(width * .035)))
        if self._visual:
            size = min(size, 48 if not self._static else 27)
        content_width = max(160, min(1050, width - margin * 3))
        if self._visual:
            unit = min(width * .32, height * .5, 440)
            top = height * .30 + unit * .49 + 48
            bottom = height * .88 - 30
        else:
            top, bottom = height * .30, height * .70
        layout, y = self._sentence_layout(text, content_width, bottom-top, size)
        p.save()
        p.setOpacity(self._reveal)
        p.setPen(QColor("#F7F2FF"))
        layout.draw(p, QPointF((width - content_width) / 2,
                              (top+bottom-y) / 2
                              + 22 * (1 - self._reveal)))
        p.restore()

        # Phrase markers and a fine progress line, below the typography.
        center_y = height * (.88 if self._visual else .76)
        count = len(self._phrases)
        for i in range(count):
            x = width / 2 + (i - (count - 1) / 2) * 24
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#C2ADFF") if i == self._index and not self._static else QColor("#484056"))
            p.drawEllipse(QPointF(x, center_y), 3, 3)
        track = QRectF(width / 2 - 100, center_y + 26, 200, 2)
        p.fillRect(track, QColor("#302A40"))
        p.fillRect(QRectF(track.x(), track.y(), 200 * self._progress, 2), QColor("#B39AFA"))

    def _paint_example(self, painter, width, height):
        """A course illustration, separate from the learner's actual document."""
        painter.save()
        painter.setOpacity(self._reveal)
        unit = min(width * .32, height * .5, 440)
        x, y = (width - unit) / 2, height * .30
        board = QRectF(x, y, unit, unit * .49)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#F7F2ED"))
        painter.drawRoundedRect(board, 8, 8)
        if self._visual == "color_study":
            for dx, dy, w, h, color in (
                (.09, .09, .28, .31, "#6854DA"),
                (.40, .09, .22, .31, "#F0AC63"),
                (.65, .09, .26, .31, "#57B9A2"),
            ):
                painter.fillRect(QRectF(x + unit * dx, y + unit * dy, unit * w, unit * h), QColor(color))
        else:
            shape = QRectF(x + unit * .28, y + unit * .10, unit * .44, unit * .29)
            painter.fillRect(shape, QColor("#6854DA"))
            painter.setPen(QPen(QColor("#3796FF"), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(shape.adjusted(-4, -4, 4, 4))
            for px in (shape.left() - 4, shape.center().x(), shape.right() + 4):
                for py in (shape.top() - 4, shape.bottom() + 4):
                    painter.fillRect(QRectF(px - 3, py - 3, 6, 6), QColor("#3796FF"))
        painter.setFont(self._font(10, tracking=2))
        painter.setPen(QColor("#A89DBE"))
        painter.drawText(QRectF(x, board.bottom() + 12, unit, 20), Qt.AlignCenter, "EXAMPLE / YOUR COLORS CAN DIFFER")
        painter.restore()

    def _paint_practice(self, painter, width, height):
        card_width = min(940, width - 64)
        text = self._text if self._settled else self._phrases[self._index]
        pixels = min(25, max(19, round(width * .02))) if self._settled else min(56, max(28, round(width * .045)))
        layout = QTextLayout(text, self._font(pixels, bold=not self._settled, tracking=-.4))
        layout.beginLayout()
        text_height = 0.0
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(card_width - 64)
            line.setPosition(QPointF((card_width - 64 - line.naturalTextWidth()) / 2, text_height))
            text_height += line.height() * 1.15
        layout.endLayout()
        card_height = text_height + 92
        x = (width - card_width) / 2
        y = 24 if self._settled else (height - card_height) / 2
        card = QRectF(x, y, card_width, card_height)
        painter.setBrush(QColor(19, 18, 32, 242))
        painter.setPen(QPen(QColor(146, 115, 225, 130), 1))
        painter.drawRoundedRect(card, 20, 20)
        painter.setFont(self._font(11, tracking=2))
        painter.setPen(QColor("#BDA6EE"))
        painter.drawText(QRectF(x + 24, y + 20, card_width - 48, 20), Qt.AlignCenter,
                         f"YOUR TURN  /  {self._step_label}")
        painter.save()
        painter.setOpacity(1 if self._settled else self._reveal)
        painter.setPen(QColor("#F7F2FF"))
        layout.draw(painter, QPointF(x + 32, y + 54))
        painter.restore()
        track = QRectF(x + card_width / 2 - 60, card.bottom() - 18, 120, 2)
        painter.fillRect(track, QColor("#494058"))
        painter.fillRect(QRectF(track.x(), track.y(), 120 * self._progress, 2), QColor("#B39AFA"))
