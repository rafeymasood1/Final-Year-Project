"""Pause and hide lesson surfaces when the supported app goes away."""
import logging

from PySide6.QtCore import QObject, Qt, QTimer

from .vision.app_state import application_state

log = logging.getLogger(__name__)


class AppLifecycle(QObject):
    def __init__(self, box, guide, overlay, processes, parent=None, probe=application_state, course=None):
        super().__init__(parent)
        self.box, self.guide, self.overlay = box, guide, overlay
        self.processes = tuple(processes)
        self.probe = probe
        self.course = course
        self._query_target = None
        self._associated = False
        self._hidden_for_app = False
        self._error = ""
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.check)
        self.box.lesson_focus_requested.connect(self.focus_for_lesson)

    def focus_for_lesson(self):
        try:
            application_state(self.processes, focus_from_companion=True)
        except OSError:
            log.warning("Could not return keyboard focus to the supported app", exc_info=True)

    def start(self):
        if self.processes:
            self.check()
            self.timer.start()

    def stop(self):
        self.timer.stop()

    def check(self):
        try:
            state = self.probe(self.processes)
        except OSError as error:
            if str(error) != self._error:
                log.warning("Could not read supported-app window state: %s", error)
                self._error = str(error)
            return  # a failed probe must not masquerade as an app closure
        self._error = ""
        self.overlay.set_app_active(state == "restored")
        if state == "restored":
            self._associated = True
            if self._hidden_for_app:
                self._hidden_for_app = False
                self.overlay.clear()
                self.box.setAttribute(Qt.WA_ShowWithoutActivating, True)
                self.box.restore_after_app()
                if self.course:
                    self.course.resume_for_app()
                if self.box.mode == "query" and self._query_target:
                    self.guide.search(self._query_target)
                self._query_target = None
            return
        if state in ("minimized", "background"):
            self._associated = True
        if state not in ("closed", "minimized", "background") or not self._associated or self._hidden_for_app:
            return
        self._hidden_for_app = True
        # A temporary hide must not emit folded: manual folding deliberately
        # stops a lesson, while app switching repeats the current step on return.
        self._query_target = self.guide.target if self.box.mode == "query" else None
        if self.course:
            self.course.pause_for_app()
        self.guide.clear()
        self.overlay.clear()
        self.box.hide()
