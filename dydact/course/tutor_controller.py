"""Gate first Course entry on tutor selection, then use that voice for lessons."""
from PySide6.QtCore import QObject

from .tutors import load_selection, save_selection, tutor_by_id
from ..ui.tutor_picker import TutorPicker


class TutorController(QObject):
    def __init__(self, box, course, *, preference=None, picker_factory=TutorPicker):
        super().__init__(box)
        self.box, self.course = box, course
        self.preference = preference
        self.picker_factory = picker_factory
        self.picker = None
        self.selected = load_selection(preference)
        box.course_entry_guard = self.ensure_selected
        course.page.home.tutor_requested.connect(self.change_tutor)
        box.mode_changed.connect(self._mode_changed)
        if self.selected:
            self._apply(self.selected)

    def _apply(self, tutor):
        self.course.speech.set_voice(tutor.voice)
        self.course.page.home.tutor_btn.setText(f"Tutor: {tutor.name}")
        self.course.page.home.tutor_btn.setToolTip("Choose a different tutor and hear their voice.")

    def ensure_selected(self):
        if self.selected:
            return True
        self.change_tutor()
        return False

    def change_tutor(self):
        self.course.stop()
        if self.picker is None:
            self.picker = self.picker_factory(self.box._screen, self.box)
            self.picker.chosen.connect(self._choose)
        self.picker.open_picker(self.selected.id if self.selected else None)

    def _choose(self, tutor_id):
        tutor = tutor_by_id(tutor_id)
        if tutor is None:
            return
        try:
            save_selection(tutor.id, self.preference)
        except OSError:
            self.picker.status.setText("Couldn't save your tutor. Try Continue again.")
            return
        self.selected = tutor
        self._apply(tutor)
        self.picker.hide()
        self.box.show_mode("course")

    def _mode_changed(self, mode):
        if mode != "course" and self.picker is not None:
            self.picker.hide()

    def close(self):
        if self.picker is not None:
            self.picker.close()
            self.picker.preview.close()
