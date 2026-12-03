"""First-time gating, explicit previews, persistence, cancellation and voice isolation."""
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, QRect, Signal

from dydact.course.speech import CourseSpeech, audio_path
from dydact.course.tutor_controller import TutorController
from dydact.course.tutors import TUTORS, load_selection, save_selection
from dydact.ui.frontend import PromptBox
from dydact.ui.tutor_picker import TutorPicker
import test_narration as fixtures


class Preview(QObject):
    status_changed = Signal(str)
    session_finished = Signal(int, bool)

    def __init__(self):
        super().__init__()
        self.voice = ""
        self.calls = []
        self.stops = 0

    def set_voice(self, voice): self.voice = voice
    def say(self, text, **kwargs): self.calls.append((self.voice, text, kwargs["request_id"]))
    def prepare(self, *args, **kwargs): pass
    def register_clip(self, *args, **kwargs): return True
    def stop(self): self.stops += 1
    def close(self): self.stop()


class PickerTests(unittest.TestCase):
    def setUp(self):
        self.preview = Preview()
        self.picker = TutorPicker(fixtures.APP.primaryScreen(), preview=self.preview)
        self.addCleanup(self.picker.close)

    def test_open_is_silent_until_a_tutor_is_clicked(self):
        self.picker.open_picker()
        self.assertEqual(self.preview.calls, [])
        self.assertFalse(self.picker.continue_btn.isEnabled())
        self.picker.cards["nova"].click()
        self.assertEqual(self.preview.calls[-1][:2], (TUTORS[0].voice, TUTORS[0].sample))
        self.assertTrue(self.picker.continue_btn.isEnabled())

    def test_switching_and_replaying_use_the_selected_voice(self):
        self.picker.open_picker()
        self.picker.cards["nova"].click()
        self.picker.cards["atlas"].click()
        self.picker.cards["atlas"].click()
        self.assertEqual([call[0] for call in self.preview.calls], [TUTORS[0].voice, TUTORS[3].voice, TUTORS[3].voice])
        self.assertTrue(self.picker.cards["atlas"].isChecked())
        self.assertFalse(self.picker.cards["nova"].isChecked())
        self.assertEqual(len({call[2] for call in self.preview.calls}), 3)

    def test_old_sample_completion_cannot_overwrite_current_tutor_status(self):
        self.picker.select("nova")
        old = self.preview.calls[-1][2]
        self.picker.select("pip")
        before = self.picker.status.text()
        self.preview.session_finished.emit(old, True)
        self.assertEqual(self.picker.status.text(), before)
        self.preview.session_finished.emit(self.preview.calls[-1][2], False)
        self.assertIn("retry", self.picker.status.text())

    def test_hiding_stops_audio_and_avatar_timers(self):
        self.picker.open_picker()
        self.picker.select("milo")
        self.picker.hide()
        self.assertGreater(self.preview.stops, 0)
        self.assertTrue(all(not card.avatar.timer.isActive() for card in self.picker.cards.values()))

    def test_saved_selection_is_highlighted_without_autoplay(self):
        self.picker.open_picker("atlas")
        self.assertTrue(self.picker.cards["atlas"].isChecked())
        self.assertEqual(self.preview.calls, [])

    def test_small_screen_keeps_confirmation_visible_and_cards_scrollable(self):
        picker = TutorPicker(SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 640, 600)), preview=Preview())
        self.addCleanup(picker.close)
        picker.open_picker()
        fixtures.APP.processEvents()
        self.assertLessEqual(picker.height(), 600)
        self.assertLessEqual(picker.width(), 640)
        self.assertTrue(picker.continue_btn.isVisible())
        self.assertGreater(picker.scroll.verticalScrollBar().maximum(), 0)


class TutorEntryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.preference = Path(directory.name)/"tutor.json"
        self.box = PromptBox(fixtures.APP.primaryScreen())
        self.addCleanup(self.box.close)
        self.course = SimpleNamespace(page=self.box.course_page, speech=Preview(), stop=Mock())
        self.created = []

    def controller(self):
        def factory(screen, parent):
            picker = TutorPicker(screen, parent, preview=Preview())
            self.created.append(picker)
            return picker
        controller = TutorController(self.box, self.course, preference=self.preference, picker_factory=factory)
        self.addCleanup(controller.close)
        return controller

    def test_first_course_entry_requires_explicit_choice_and_saves_voice(self):
        controller = self.controller()
        self.box.show_mode("course")
        self.assertIsNone(self.box.mode)
        self.assertEqual(len(self.created), 1)
        self.assertFalse(self.preference.exists())
        controller.picker.cards["nova"].click()
        self.assertFalse(self.preference.exists())
        controller.picker.continue_btn.click()
        self.assertEqual(self.box.mode, "course")
        self.assertEqual(load_selection(self.preference).id, "nova")
        self.assertEqual(self.course.speech.voice, TUTORS[0].voice)
        self.assertEqual(self.course.speech.calls, [])

    def test_returning_user_bypasses_picker_and_can_change_tutor_from_library(self):
        save_selection("nova", self.preference)
        controller = self.controller()
        self.box.show_mode("course")
        self.assertEqual(self.created, [])
        self.assertEqual(self.course.speech.voice, TUTORS[0].voice)
        self.course.page.home.tutor_btn.click()
        self.assertEqual(len(self.created), 1)
        controller.picker.select("atlas")
        controller.picker.confirm()
        self.assertEqual(load_selection(self.preference).id, "atlas")
        self.assertEqual(self.course.speech.voice, TUTORS[3].voice)

    def test_cancel_does_not_save_choice_or_enter_course(self):
        controller = self.controller()
        self.box.show_mode("course")
        controller.picker.select("pip")
        controller.picker.close()
        self.assertIsNone(self.box.mode)
        self.assertFalse(self.preference.exists())

    def test_save_error_keeps_the_choice_reviewable_and_does_not_continue(self):
        controller = self.controller()
        self.box.show_mode("course")
        controller.picker.select("nova")
        with patch("dydact.course.tutor_controller.save_selection", side_effect=OSError("Read only")):
            controller.picker.confirm()
        self.assertIsNone(controller.selected)
        self.assertIn("Couldn't save", controller.picker.status.text())
        self.assertIsNone(self.box.mode)

    def test_invalid_preference_is_treated_as_first_use(self):
        self.preference.write_text('{"id":"missing"}')
        controller = self.controller()
        self.box.show_mode("course")
        self.assertIsNone(controller.selected)
        self.assertEqual(len(self.created), 1)


class TutorAudioTests(unittest.TestCase):
    def test_bundled_samples_are_ready_without_network_or_synthesis_jobs(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        picker = TutorPicker(fixtures.APP.primaryScreen(), preview=speech)
        self.addCleanup(picker.close)
        with patch.object(speech._pool, "submit") as live, patch.object(speech._prefetch_pool, "submit") as background:
            picker.open_picker()
            for tutor in TUTORS:
                self.assertGreater(tutor.sample_path.stat().st_size, 3000)
                future = speech._request(tutor.sample, voice=tutor.voice)
                self.assertTrue(future.done())
                self.assertEqual(future.result(), tutor.sample_path)
        live.assert_not_called()
        background.assert_not_called()

    def test_same_text_uses_separate_voices_and_cache_entries(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        first, second = Future(), Future()
        with patch.object(speech._pool, "submit", side_effect=[first, second]) as submit:
            speech.set_voice(TUTORS[0].voice)
            self.assertIs(speech._request("Tutor voice isolation check."), first)
            speech.set_voice(TUTORS[3].voice)
            self.assertIs(speech._request("Tutor voice isolation check."), second)
        self.assertEqual([call.kwargs["voice"] for call in submit.call_args_list], [TUTORS[0].voice, TUTORS[3].voice])
        self.assertNotEqual(audio_path("Same text", voice=TUTORS[0].voice), audio_path("Same text", voice=TUTORS[3].voice))

    def test_switching_voice_discards_the_old_async_preview(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        first, second = Future(), Future()
        with patch.object(speech, "_request", side_effect=[first, second]), patch.object(speech.player, "setSource") as source:
            speech.set_voice(TUTORS[0].voice)
            speech.say("First tutor.")
            old = speech._token
            speech.set_voice(TUTORS[3].voice)
            speech.say("Second tutor.")
            source.reset_mock()
            speech._ready(old, "old-tutor.mp3", "")
            source.assert_not_called()
