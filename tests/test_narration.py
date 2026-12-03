"""Narration must not replay stale audio or cut off an automatically completed step."""
import unittest
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QObject, QUrl, Signal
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
    sentence_started = Signal(int)
    session_finished = Signal(int, bool)
    session_sentence = Signal(int, int)
    session_position = Signal(int, int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.busy = False
        self.enabled = True
        self.text = ""
        self.paused = False
        self.position = 0
        self.request_id = 0
        self.finished.connect(self.finish)
        self.sentence_started.connect(lambda index: self.session_sentence.emit(self.request_id, index))

    def finish(self, success=True):
        self.busy = False
        self.session_finished.emit(self.request_id, success)

    def say(self, text, *, synchronized=False, request_id=0):
        self.request_id = request_id
        self.text = text
        self.paused = False
        self.position = 0
        self.synchronized = synchronized
        self.busy = self.enabled

    def stop(self):
        self.busy = False
        self.paused = False

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def prepare(self, text, *, synchronized=False):
        pass

    def skip_sentence(self):
        return False

    def set_enabled(self, enabled):
        self.enabled = enabled
        if not enabled:
            self.stop()


class FakeGuide(QObject):
    route_finished = Signal(str)
    session_route_finished = Signal(int, str)
    session_status = Signal(int, str)
    session_context = Signal(int, str)
    session_target = Signal(int, object)
    target = None

    def ensure_app_available(self):
        return True

    def search(self, target, *, request_id=0):
        self.target = target
        self.request_id = request_id
        self.session_status.emit(request_id, "ready")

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

    def minimize(self):
        self.folded.emit()


class FakePresentation:
    visible = False
    static = False

    def present(self, title, text, phrases, *, animated, practice=False, step_number=1, visual=""):
        self.sentence_index = 0
        self.visible = True
        self.static = not animated
        self.practice = practice
        self.text = text
        self.phrases = phrases
        self.step_number = step_number
        self.visual = visual

    def clear(self):
        self.visible = False
        self._resume_visible = False

    def pause(self):
        self._resume_visible = self.visible
        self.visible = False

    def resume(self):
        self.visible = getattr(self, "_resume_visible", False)
        self._resume_visible = False

    def show_static(self):
        self.static = True

    def settle(self):
        self.static = True

    def position(self, position, duration):
        pass

    def sentence(self, index):
        self.sentence_index = index


class FakeActivity(QObject):
    completed = Signal(int)
    status_changed = Signal(int, str)
    observed = Signal(int, object)
    unavailable = Signal(int, str)
    invalidated = Signal(int)
    document_observed = Signal(int, object)
    interaction_started = Signal(int)
    view_changed = Signal(int)
    screen_observed = Signal(int, object)
    startup_clicked = Signal(int, object)
    screen = {"screen": "workspace"}

    def arm(self, rule, token, *, repeat=False, demonstration=None):
        self.repeat = repeat
        self.rule, self.token = rule, token
        self.suspended = False
        self._app_paused = False
        if rule.get("screen_context") and self.screen is not None:
            self.screen_observed.emit(token, self.screen)

    def cancel(self):
        self.rule = {}

    def accept_result(self):
        self.cancel()

    def refresh(self):
        pass

    def suspend(self):
        self.suspended = True
        self._app_paused = False

    def pause(self):
        self.suspended = True
        self._app_paused = True

    def resume(self, token):
        if self._app_paused:
            self.suspended = False
            self.token = token
            self._app_paused = False

    def close(self):
        self.suspend()


class NarrationTests(unittest.TestCase):
    def test_pause_preserves_current_clip_and_position_without_reloading(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        speech.busy = True
        speech._chunks = ("First.", "Second.")
        speech._chunk_index = 1
        with patch.object(speech.player, "pause") as pause, \
                patch.object(speech.player, "play") as play, \
                patch.object(speech.player, "source", return_value=QUrl.fromLocalFile(str(Path("second.wav").resolve()))), \
                patch.object(speech.player, "setSource") as set_source, \
                patch.object(speech.player, "setPosition") as seek:
            speech.pause()
            self.assertTrue(speech.paused)
            self.assertTrue(speech.busy)
            speech.resume()
            pause.assert_called_once()
            play.assert_called_once()
            set_source.assert_not_called()
            seek.assert_not_called()
            self.assertEqual(speech._chunk_index, 1)

    def test_audio_ready_or_failed_while_paused_waits_for_return(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        pending = Future()
        finished = []
        speech.finished.connect(finished.append)
        with patch.object(speech, "_request", return_value=pending), \
                patch.object(speech.player, "play") as play, patch.object(speech.player, "setSource"):
            speech.say("First sentence.", synchronized=True)
            speech.pause()
            speech._ready(speech._token, "", "Network unavailable")
            self.assertEqual(finished, [])
            self.assertTrue(speech.busy)
            play.assert_not_called()
            speech.resume()
            self.assertEqual(finished, [False])

    def test_accepted_action_waits_for_paused_narration_then_continues_once(self):
        runner = self.make_runner()
        runner.next()
        old_token = runner._render_token
        runner.activity.completed.emit(old_token)
        runner.pause_for_app()
        self.assertFalse(runner.active)
        runner._advance_after_speech(old_token)
        self.assertEqual(runner.i, 1)
        runner.resume_for_app()
        token = runner._render_token
        runner.activity.completed.emit(token)
        runner._advance_after_speech(token)
        self.assertEqual(runner.i, 1)
        runner.speech.finish()
        runner._advance_after_speech(token)
        self.assertEqual(runner.i, 2)
        runner._advance_after_speech(token)
        self.assertEqual(runner.i, 2)

    def test_app_return_rehighlights_the_current_tool_without_restarting_the_lesson(self):
        runner = self.make_runner()
        index = next(i for i, step in enumerate(runner.lesson.steps) if step.type == "do")
        runner._move(index)
        target = runner.lesson.steps[index].target
        runner.speech.position = 1200
        runner.pause_for_app()
        runner.guide.clear()
        runner.resume_for_app()
        self.assertEqual(runner.i, index)
        self.assertEqual(runner.guide.target, target)
        self.assertEqual(runner.speech.position, 0)
        self.assertEqual(runner.activity.token, runner._render_token)

    def test_queued_sentence_end_while_paused_moves_forward_only_on_return(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        first, second = Future(), Future()
        with patch.object(speech, "_request", side_effect=lambda text, **_: first if text == "First." else second), \
                patch.object(speech.player, "play") as play, patch.object(speech.player, "setSource"):
            speech.say("First. Second.", synchronized=True)
            first.set_result(Path("first.wav").resolve())
            speech._playback_state(QMediaPlayer.PlaybackState.PlayingState)
            speech.pause()
            speech._media_status(QMediaPlayer.MediaStatus.EndOfMedia)
            self.assertEqual(speech._chunk_index, 0)
            speech.resume()
            self.assertEqual(speech._chunk_index, 1)
            self.assertTrue(speech.busy)
            play.assert_called_once()

    def test_sentence_visual_changes_only_when_its_audio_plays_and_prompt_finishes_once(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        text = "This first sentence is longer than the next one. Next comes later."
        chunks = ("This first sentence is longer than the next one.", "Next comes later.")
        first, second = Future(), Future()
        events, finished = [], []
        speech.sentence_started.connect(events.append)
        speech.finished.connect(finished.append)
        with patch.object(speech, "_request", side_effect=lambda value, **_: dict(zip(chunks, (first, second)))[value]), \
                patch.object(speech.player, "play"), patch.object(speech.player, "setSource"):
            speech.say(text, synchronized=True)
            self.assertEqual(events, [])
            first.set_result(Path("first.wav").resolve())
            self.assertEqual(events, [])  # loaded/prepared is not playback
            speech._playback_state(QMediaPlayer.PlaybackState.PlayingState)
            self.assertEqual(events, [0])
            speech._media_status(QMediaPlayer.MediaStatus.EndOfMedia)
            self.assertTrue(speech.busy)
            self.assertEqual(finished, [])
            self.assertEqual(events, [0])  # old text stays during next-clip buffering
            speech._media_status(QMediaPlayer.MediaStatus.EndOfMedia)
            self.assertEqual(finished, [])
            second.set_result(Path("second.wav").resolve())
            self.assertEqual(events, [0])
            speech._playback_state(QMediaPlayer.PlaybackState.PlayingState)
            self.assertEqual(events, [0, 1])
            speech._media_status(QMediaPlayer.MediaStatus.EndOfMedia)
            speech._media_status(QMediaPlayer.MediaStatus.EndOfMedia)
            self.assertEqual(finished, [True])

    def test_stopping_between_sentences_discards_late_audio(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        first, second = Future(), Future()
        second.set_running_or_notify_cancel()
        events = []
        speech.sentence_started.connect(events.append)
        with patch.object(speech, "_request", side_effect=lambda value, **_: first if value == "First." else second), \
                patch.object(speech.player, "play") as play, patch.object(speech.player, "setSource"):
            speech.say("First. Second.", synchronized=True)
            first.set_result(Path("first.wav").resolve())
            speech._playback_state(QMediaPlayer.PlaybackState.PlayingState)
            speech._media_status(QMediaPlayer.MediaStatus.EndOfMedia)
            speech.stop()
            play.reset_mock()
            second.set_result(Path("second.wav").resolve())
            play.assert_not_called()
            self.assertEqual(events, [0])
            self.assertFalse(speech.busy)

    def test_visual_steps_request_sentence_synchronized_narration(self):
        stage = FakePresentation()
        runner = self.make_runner(presentation=stage)
        self.assertTrue(runner.speech.synchronized)
        runner.speech.sentence_started.emit(1)
        self.assertEqual(stage.sentence_index, 1)
        runner.next()
        self.assertFalse(runner.speech.synchronized)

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
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        progress_file = patch("dydact.course.progress.PROGRESS_FILE", Path(directory.name) / "progress.json")
        progress_file.start()
        self.addCleanup(progress_file.stop)
        completed = patch("dydact.course.runner.progress.mark_done")
        completed.start()
        self.addCleanup(completed.stop)
        box, guide = FakeBox(), FakeGuide()
        with patch("dydact.course.runner.CourseSpeech", FakeSpeech):
            runner = CourseRunner(box, guide, UIGraph.load(), presentation=presentation, activity=FakeActivity())
        runner._on_mode("course")
        runner.page.home.begin_btn.click()
        self.addCleanup(runner.stop)
        self.addCleanup(box.course_page.close)
        return runner

    def test_intro_stage_clears_on_navigation_fold_and_mode_switch(self):
        stage = FakePresentation()
        runner = self.make_runner(presentation=stage)
        self.assertTrue(stage.visible)
        self.assertTrue(runner.page.text.isHidden())
        runner.next()
        self.assertFalse(stage.visible)
        self.assertFalse(runner.page.text.isHidden())
        runner._move(next(i for i, step in enumerate(runner.lesson.steps) if step.type == "do"))
        self.assertFalse(stage.visible)
        self.assertFalse(runner.page.text.isHidden())
        runner._move(0)
        self.assertTrue(stage.visible)
        runner.box.folded.emit()
        self.assertFalse(stage.visible)
        self.assertFalse(runner.speech.busy)
        runner._on_mode("course")
        self.assertFalse(stage.visible)
        runner.page.home.begin_btn.click()
        self.assertTrue(stage.visible)
        runner._on_mode("settings")
        self.assertFalse(stage.visible)

    def test_muted_intro_displays_full_static_text(self):
        stage = FakePresentation()
        runner = self.make_runner(presentation=stage)
        runner._toggle_narration(False)
        self.assertTrue(stage.static)
        self.assertFalse(runner.page.next_btn.isHidden())

    def test_concepts_are_visual_and_actions_keep_the_workspace_clear(self):
        stage = FakePresentation()
        runner = self.make_runner(presentation=stage)
        for index, step in enumerate(runner.lesson.steps):
            runner._move(index)
            self.assertEqual(stage.visible, step.type == "info")
            if step.type == "info":
                self.assertEqual(stage.text, step.say)
                self.assertEqual(stage.practice, step.type == "try")
                self.assertEqual(stage.step_number, index + 1)
                self.assertTrue(stage.phrases)
            else:
                self.assertFalse(runner.page.text.isHidden())
        runner._move(len(runner.lesson.steps))
        self.assertFalse(stage.visible)
        self.assertFalse(runner.page.text.isHidden())

    def test_practice_remains_in_side_card_during_narration_replay_and_mute(self):
        stage = FakePresentation()
        runner = self.make_runner(presentation=stage)
        runner._move(1)
        self.assertFalse(stage.visible)
        runner._replay()
        self.assertFalse(stage.visible)
        runner._toggle_narration(False)
        self.assertFalse(stage.visible)
        self.assertFalse(runner.page.text.isHidden())
        runner.speech.finished.emit(True)
        self.assertEqual(runner.i, 1)
        self.assertTrue(runner.page.next_btn.isHidden())

    def test_completion_saves_progress_and_finish_folds_without_restarting(self):
        runner = self.make_runner(presentation=FakePresentation())
        with patch("dydact.course.runner.progress.mark_done") as mark:
            runner._move(len(runner.lesson.steps))
            mark.assert_called_once_with("illustrator/basics/getting_started")
        self.assertEqual(runner.page.next_btn.text(), "Next lesson")
        self.assertFalse(runner.page.finish_btn.isHidden())
        self.assertFalse(runner.page.restart_btn.isHidden())
        runner.page.finish_btn.click()
        self.assertFalse(runner.active)
        self.assertFalse(runner.speech.busy)
        runner._on_mode("course")
        self.assertEqual(runner.i, len(runner.lesson.steps))
        runner.page.home.begin_btn.click()
        self.assertEqual(runner.i, 0)

    def test_completion_starts_next_catalog_module_and_updates_selector(self):
        runner = self.make_runner()
        module = {"id": "second", "title": "Second lesson",
                  "lesson": "basics/getting_started.json"}
        runner.catalog[runner.course_id]["modules"] = [runner.catalog[runner.course_id]["modules"][0], module]
        runner.page.set_modules([("getting_started", "Getting started"), ("second", "Second lesson")])
        runner._move(len(runner.lesson.steps))
        self.assertEqual(runner.page.next_btn.text(), "Next lesson")
        runner.next()
        self.assertEqual(runner.module_id, "second")
        self.assertEqual(runner.page.module_selector.currentData(), "second")
        self.assertEqual(runner.i, 0)

    def test_replay_reads_full_narration_while_card_shows_short_instruction(self):
        runner = self.make_runner()
        runner.next()
        step = runner.lesson.steps[runner.i]
        self.assertEqual(runner.page.text.text(), step.instruction)
        self.assertNotEqual(step.instruction, step.say)
        runner._replay()
        self.assertEqual(runner.speech.text, step.say)

    def test_returning_from_query_resumes_the_current_step(self):
        runner = self.make_runner()
        runner.next()
        runner._on_mode("query")
        runner._on_mode("course")
        self.assertTrue(runner.page.on_home)
        self.assertFalse(runner.active)
        runner.page.home.begin_btn.click()
        self.assertEqual(runner.i, 1)

    def test_last_module_offers_finish_and_saves_its_own_completion(self):
        runner = self.make_runner()
        runner._select_module("navigate_and_save")
        runner.page.home.begin_btn.click()
        runner._move(len(runner.lesson.steps))
        self.assertEqual(runner.page.next_btn.text(), "Finish")
        self.assertTrue(runner.page.finish_btn.isHidden())
        runner.next()
        self.assertFalse(runner.active)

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
        runner._route_finished(token, runner._waiting)
        runner._advance_after_speech(token)
        self.assertEqual(runner.i, i)
        runner.speech.finish()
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
        self.assertFalse(runner.speech.busy)
        runner.page.home.begin_btn.click()
        self.assertTrue(runner.speech.busy)

    def test_info_advances_after_narration_but_practice_waits_for_detection(self):
        runner = self.make_runner()
        self.assertTrue(runner.page.next_btn.isHidden())
        token = runner._render_token
        runner.speech.busy = False
        runner.speech.finished.emit(True)
        runner._advance_after_speech(token)
        self.assertEqual(runner.i, 1)
        self.assertTrue(runner.page.next_btn.isHidden())
        self.assertEqual(runner.page.next_btn.text(), "Skip step")
        runner.speech.finished.emit(True)
        self.assertEqual(runner.i, 1)

    def test_detected_practice_waits_for_speech_and_ignores_duplicate_or_stale_events(self):
        runner = self.make_runner()
        runner.next()
        token = runner._render_token
        runner.activity.completed.emit(token)
        runner.activity.completed.emit(token)
        runner._advance_after_speech(token)
        self.assertEqual(runner.i, 1)
        runner.speech.finish()
        runner._advance_after_speech(token)
        self.assertEqual(runner.i, 2)
        runner.activity.completed.emit(token)
        self.assertEqual(runner.i, 2)

    def test_settings_and_folding_suspend_detection_without_a_presentation(self):
        runner = self.make_runner()
        runner.next()
        token = runner._render_token
        runner._on_mode("settings")
        self.assertTrue(runner.activity.suspended)
        runner.activity.completed.emit(token)
        self.assertEqual(runner.i, 1)
        runner._on_mode("course")
        runner.box.folded.emit()
        self.assertTrue(runner.activity.suspended)
        runner.activity.completed.emit(runner._render_token)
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

    def test_old_speech_and_route_replies_cannot_complete_new_step(self):
        runner = self.make_runner()
        runner._move(2)
        speech, generation = runner.speech.request_id, runner._render_token
        target = runner._waiting
        runner.next()
        index = runner.i
        runner.speech.session_finished.emit(speech, True)
        runner.guide.session_route_finished.emit(generation, target)
        self.assertEqual(runner.i, index)
        self.assertFalse(runner._step_accepted)
        self.assertTrue(runner.session.state.speaking)

    def test_replay_invalidates_real_scheduled_timer(self):
        runner = self.make_runner()
        callbacks = []
        with patch("dydact.course.runner.QTimer.singleShot", side_effect=lambda delay, callback: callbacks.append(callback)):
            runner.speech.finish()
            self.assertEqual(len(callbacks), 1)
            old_timer = callbacks.pop()
            runner._replay()
            old_timer()
            self.assertEqual(runner.i, 0)
            runner.speech.finish()
            callbacks.pop()()
            self.assertEqual(runner.i, 1)
            old_timer()
            self.assertEqual(runner.i, 1)

    def test_synchronous_service_replies_wait_until_command_batch_finishes(self):
        runner = self.make_runner()
        original = runner.activity.arm

        def immediate_observation(rule, token, *, repeat=False, demonstration=None):
            original(rule, token, repeat=repeat)
            runner.activity.completed.emit(token)

        with patch.object(runner.activity, "arm", side_effect=immediate_observation):
            runner._move(2)
        self.assertTrue(runner._step_accepted)
        # Acceptance runs after observe/highlight, so the same command batch
        # cannot re-arm a detector after its synchronous completion.
        self.assertEqual(runner.activity.rule, {})

    def test_media_service_returns_the_original_session_request_id(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        pending = Future()
        replies = []
        speech.session_finished.connect(lambda *reply: replies.append(reply))
        with patch.object(speech, "_request", return_value=pending), patch.object(speech.player, "play"):
            speech.say("Example.", request_id=42)
            speech._failed()
            self.assertEqual(replies, [(42, False)])

    def test_next_during_app_pause_cannot_restart_or_replace_audio(self):
        runner = self.make_runner()
        request = runner.speech.request_id
        runner.pause_for_app()
        runner.next()
        self.assertFalse(runner.active)
        self.assertEqual(runner.speech.request_id, request)
        self.assertFalse(runner.speech.busy)

    def test_pause_button_repeats_current_step_and_keeps_manual_pause_on_app_return(self):
        runner = self.make_runner(presentation=FakePresentation())
        runner.speech.position = 2500
        request = runner.speech.request_id
        runner.page.pause_btn.click()
        self.assertFalse(runner.active)
        self.assertEqual(runner.page.pause_btn.text(), "Resume")
        self.assertFalse(runner.page.next_btn.isEnabled())
        self.assertFalse(runner.speech.busy)
        runner.pause_for_app()
        runner.resume_for_app()
        self.assertFalse(runner.active)
        runner.page.pause_btn.click()
        self.assertTrue(runner.active)
        self.assertEqual(runner.i, 0)
        self.assertEqual(runner.speech.position, 0)
        self.assertEqual(runner.page.pause_btn.text(), "Pause")
        self.assertGreater(runner.speech.request_id, request)
        self.assertTrue(runner.activity.repeat)


if __name__ == "__main__":
    unittest.main()
