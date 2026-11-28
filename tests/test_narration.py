"""Narration must not replay stale audio or cut off an automatically completed step."""
import unittest
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QObject, Signal
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QApplication

from dydact.course.page import CoursePage
from dydact.course.runner import CourseRunner
from dydact.course.speech import VOICE, CourseSpeech, spoken_text, synthesize
from dydact.uigraph.graph import UIGraph

APP = QApplication.instance() or QApplication([])


class FakeSpeech(QObject):
    status_changed = Signal(str)
    finished = Signal(bool)
    position_changed = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.busy = False
        self.enabled = True
        self.text = ""

    def say(self, text):
        self.text = text
        self.busy = self.enabled

    def stop(self):
        self.busy = False

    def prepare(self, text):
        pass

    def set_enabled(self, enabled):
        self.enabled = enabled
        if not enabled:
            self.stop()


class FakeGuide(QObject):
    route_finished = Signal(str)
    target = None

    def search(self, target):
        self.target = target

    def clear(self):
        self.target = None


class FakeBox(QObject):
    mode_changed = Signal(str)
    folded = Signal()

    def __init__(self):
        super().__init__()
        self.course_page = CoursePage([], lambda: None)

    def raise_(self):
        pass


class FakePresentation:
    visible = False
    static = False

    def present(self, title, text, phrases, *, animated, practice=False, step_number=1):
        self.visible = True
        self.static = not animated
        self.practice = practice
        self.text = text
        self.phrases = phrases
        self.step_number = step_number

    def clear(self):
        self.visible = False

    def show_static(self):
        self.static = True

    def settle(self):
        self.static = True

    def position(self, position, duration):
        pass


class NarrationTests(unittest.TestCase):
    def test_shortcuts_are_spoken_as_words(self):
        self.assertEqual(spoken_text("Ctrl+Z, Ctrl+0, Alt+click"),
                         "Control plus Z, Control plus 0, Alt plus click")

    def test_stale_generation_and_muting_cannot_start_playback(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        pending = Future()
        pending.set_running_or_notify_cancel()
        with patch.object(speech._pool, "submit", return_value=pending), \
                patch.object(speech.player, "play") as play, \
                patch.object(speech.player, "setSource"):
            speech.say("First step")
            token = speech._token
            speech.say("Second step")
            speech._ready(token, str(Path("old.mp3").resolve()), "")
            play.assert_not_called()
            token = speech._token
            speech.set_enabled(False)
            speech._ready(token, str(Path("new.mp3").resolve()), "")
            play.assert_not_called()
            self.assertFalse(speech.busy)

    def test_online_failure_reports_error_without_substituting_voice(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        outcomes, statuses = [], []
        speech.finished.connect(outcomes.append)
        speech.status_changed.connect(statuses.append)
        speech.busy = True
        speech._ready(speech._token, "", "Network unavailable")
        self.assertFalse(speech.busy)
        self.assertEqual(outcomes, [False])
        self.assertEqual(statuses, ["Voice unavailable"])
        self.assertFalse(hasattr(speech, "local"))

    def test_synthesis_retries_same_voice_and_reuses_completed_cache(self):
        calls = []

        class Provider:
            def __init__(self, text, voice, **kwargs):
                calls.append(voice)

            async def save(self, path):
                Path(path).write_bytes(b"partial")
                if len(calls) < 3:
                    raise OSError("Temporary connection failure")
                Path(path).write_bytes(b"complete audio")

        with TemporaryDirectory() as directory, patch("edge_tts.Communicate", Provider):
            path = synthesize("Hello", Path(directory))
            self.assertEqual(path.read_bytes(), b"complete audio")
            self.assertEqual(calls, [VOICE] * 3)
            self.assertEqual(synthesize("Hello", Path(directory)), path)
            self.assertEqual(len(calls), 3)
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def test_completion_is_only_emitted_once_and_not_on_stop(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        outcomes = []
        speech.finished.connect(outcomes.append)
        speech.busy = True
        speech.stop()
        self.assertEqual(outcomes, [])
        speech.busy = True
        speech._media_status(QMediaPlayer.MediaStatus.EndOfMedia)
        speech._media_status(QMediaPlayer.MediaStatus.EndOfMedia)
        self.assertEqual(outcomes, [True])

    def test_concurrent_cache_writer_does_not_fail_on_windows_file_lock(self):
        class Provider:
            def __init__(self, *args, **kwargs):
                pass

            async def save(self, path):
                Path(path).write_bytes(b"generated audio")

        def concurrent_replace(temporary, path):
            path.write_bytes(b"audio from another request")
            raise PermissionError("Destination is being played")

        with TemporaryDirectory() as directory, patch("edge_tts.Communicate", Provider), \
                patch.object(Path, "replace", concurrent_replace):
            path = synthesize("Concurrent prompt", Path(directory))
            self.assertEqual(path.read_bytes(), b"audio from another request")
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def make_runner(self, presentation=None):
        box, guide = FakeBox(), FakeGuide()
        with patch("dydact.course.runner.CourseSpeech", FakeSpeech):
            runner = CourseRunner(box, guide, UIGraph.load(), presentation=presentation)
        runner._on_mode("course")
        self.addCleanup(runner.stop)
        self.addCleanup(box.course_page.close)
        return runner

    def test_intro_stage_clears_on_navigation_fold_and_mode_switch(self):
        stage = FakePresentation()
        runner = self.make_runner(presentation=stage)
        self.assertTrue(stage.visible)
        self.assertTrue(runner.page.text.isHidden())
        runner.next()
        self.assertTrue(stage.visible)
        self.assertTrue(stage.practice)
        runner._move(3)
        self.assertFalse(stage.visible)
        self.assertFalse(runner.page.text.isHidden())
        runner._move(0)
        self.assertTrue(stage.visible)
        runner.box.folded.emit()
        self.assertFalse(stage.visible)
        self.assertFalse(runner.speech.busy)
        runner._on_mode("course")
        self.assertTrue(stage.visible)
        runner._on_mode("settings")
        self.assertFalse(stage.visible)

    def test_muted_intro_displays_full_static_text(self):
        stage = FakePresentation()
        runner = self.make_runner(presentation=stage)
        runner._toggle_narration(False)
        self.assertTrue(stage.static)
        self.assertFalse(runner.page.next_btn.isHidden())

    def test_every_text_step_and_summary_get_a_presentation(self):
        stage = FakePresentation()
        runner = self.make_runner(presentation=stage)
        for index, step in enumerate(runner.lesson.steps):
            runner._move(index)
            self.assertEqual(stage.visible, step.type != "do")
            if step.type != "do":
                self.assertEqual(stage.text, step.say)
                self.assertEqual(stage.practice, step.type == "try")
                self.assertEqual(stage.step_number, index + 1)
                self.assertTrue(stage.phrases)
        runner._move(len(runner.lesson.steps))
        self.assertTrue(stage.visible)
        self.assertEqual(stage.text, runner.lesson.summary)
        self.assertIsNone(stage.step_number)

    def test_practice_presentation_settles_without_advancing(self):
        stage = FakePresentation()
        runner = self.make_runner(presentation=stage)
        runner._move(1)
        runner.speech.finished.emit(True)
        self.assertTrue(stage.static)
        self.assertEqual(runner.i, 1)
        self.assertFalse(runner.page.next_btn.isHidden())

    def test_navigation_narrates_step_and_summary(self):
        runner = self.make_runner()
        self.assertEqual(runner.speech.text, runner.lesson.steps[0].say)
        runner.next()
        self.assertEqual(runner.speech.text, runner.lesson.steps[1].say)
        runner.back()
        self.assertEqual(runner.speech.text, runner.lesson.steps[0].say)
        runner._move(len(runner.lesson.steps))
        self.assertEqual(runner.speech.text, runner.lesson.summary)
        runner._on_mode("query")
        self.assertFalse(runner.speech.busy)

    def test_auto_advance_waits_and_stale_timers_are_ignored(self):
        runner = self.make_runner()
        i = next(i for i, step in enumerate(runner.lesson.steps) if step.type == "do")
        runner._move(i)
        token = runner._render_token
        runner._route_finished(runner._waiting)
        runner._advance_after_speech(token)
        self.assertEqual(runner.i, i)
        runner.speech.busy = False
        runner._advance_after_speech(token)
        self.assertEqual(runner.i, i + 1)
        runner._advance_after_speech(token)
        self.assertEqual(runner.i, i + 1)

    def test_settings_stop_voice_and_prevent_hidden_auto_advance(self):
        runner = self.make_runner()
        token = runner._render_token
        runner._on_mode("settings")
        self.assertFalse(runner.speech.busy)
        runner._advance_after_speech(token)
        self.assertEqual(runner.i, 0)
        runner._on_mode("course")
        self.assertTrue(runner.speech.busy)

    def test_info_advances_after_narration_but_practice_requires_confirmation(self):
        runner = self.make_runner()
        self.assertTrue(runner.page.next_btn.isHidden())
        token = runner._render_token
        runner.speech.busy = False
        runner.speech.finished.emit(True)
        runner._advance_after_speech(token)
        self.assertEqual(runner.i, 1)
        self.assertFalse(runner.page.next_btn.isHidden())
        self.assertEqual(runner.page.next_btn.text(), "I did it")
        runner.speech.finished.emit(True)
        self.assertEqual(runner.i, 1)

    def test_muted_or_failed_info_allows_manual_next_and_replay_recovers(self):
        runner = self.make_runner()
        runner._toggle_narration(False)
        self.assertFalse(runner.page.next_btn.isHidden())
        runner._advance_after_speech(runner._render_token)
        self.assertEqual(runner.i, 0)
        runner._toggle_narration(True)
        self.assertTrue(runner.page.next_btn.isHidden())
        runner.speech.finished.emit(False)
        self.assertFalse(runner.page.next_btn.isHidden())
        self.assertEqual(runner.i, 0)
        runner._replay()
        self.assertTrue(runner.page.next_btn.isHidden())
        self.assertTrue(runner._auto_info)


if __name__ == "__main__":
    unittest.main()
