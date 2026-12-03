"""Development navigation works during buffering and never waits for action detection."""
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtMultimedia import QMediaPlayer

from dydact.course.speech import CourseSpeech
from dydact.ui.development_skip import DevelopmentSkipButton
import test_narration as fixtures


class SentenceSkipTests(unittest.TestCase):
    def test_skip_during_loading_discards_old_audio_and_starts_next_sentence(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        first, second = Future(), Future()
        sentences = []
        speech.sentence_started.connect(sentences.append)
        with patch.object(speech, "_request", side_effect=lambda text, **_: first if text == "First." else second), \
                patch.object(speech.player, "play") as play, patch.object(speech.player, "setSource") as source:
            speech.say("First. Second.", synchronized=True, request_id=9)
            self.assertTrue(speech.skip_sentence())
            source.reset_mock()
            first.set_result(Path("first.wav").resolve())
            source.assert_not_called()
            play.assert_not_called()
            second.set_result(Path("second.wav").resolve())
            source.assert_called_once()
            play.assert_called_once()
            speech._playback_state(QMediaPlayer.PlaybackState.PlayingState)
            self.assertEqual(sentences, [1])
            self.assertFalse(speech.skip_sentence())


class DevelopmentButtonTests(unittest.TestCase):
    make_runner = fixtures.NarrationTests.make_runner

    def button(self, runner):
        button = DevelopmentSkipButton(fixtures.APP.primaryScreen(), runner)
        self.addCleanup(button.close)
        return button

    def test_bottom_left_button_skips_steps_and_hides_when_app_pauses(self):
        runner = self.make_runner()
        button = self.button(runner)
        area = fixtures.APP.primaryScreen().availableGeometry()
        self.assertEqual(button.x(), area.left()+12)
        self.assertEqual(button.y()+button.height(), area.bottom()-11)
        self.assertTrue(button.isVisible())
        self.assertTrue(button.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        button.click()
        self.assertEqual(runner.i, 1)
        button.click()  # Skip action verification entirely for development.
        self.assertEqual(runner.i, 2)
        runner.pause_for_app()
        self.assertFalse(button.isVisible())
        runner.development_skip()
        self.assertEqual(runner.i, 2)
        runner.resume_for_app()
        self.assertTrue(button.isVisible())

    def test_sentence_skip_keeps_current_step_and_pending_context_can_be_skipped(self):
        runner = self.make_runner()
        with patch.object(runner.speech, "skip_sentence", return_value=True) as skip:
            runner.development_skip()
            skip.assert_called_once()
            self.assertEqual(runner.i, 0)
        runner.activity.screen = None
        runner.next()
        self.assertTrue(runner.session.state.screen_pending)
        runner.development_skip()
        self.assertEqual(runner.i, 2)
