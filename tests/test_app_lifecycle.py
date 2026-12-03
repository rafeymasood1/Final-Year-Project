"""Supported-app lifecycle follows actual main windows, not screen occlusion."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from dydact.app_lifecycle import AppLifecycle
from dydact.course import progress
from dydact.course.runner import CourseRunner
from dydact.ui.frontend import LOGO, PromptBox
from dydact.uigraph.graph import UIGraph
from dydact.vision.app_state import classify_windows
from test_narration import APP, FakeActivity, FakeGuide, FakePresentation, FakeSpeech


class WindowStateTests(unittest.TestCase):
    def test_minimized_main_window_is_not_kept_alive_by_a_palette_or_dialog(self):
        windows = [dict(process="illustrator.exe", minimized=True),
                   dict(process="illustrator.exe", owner=123, minimized=False),
                   dict(process="illustrator.exe", tool_window=True, minimized=False)]
        self.assertEqual(classify_windows(windows, ["illustrator.exe"]), "minimized")

    def test_one_restored_main_window_keeps_the_app_available(self):
        windows = [dict(process="illustrator.exe", minimized=True),
                   dict(process="Illustrator.EXE", minimized=False)]
        self.assertEqual(classify_windows(windows, ["illustrator.exe"]), "restored")

    def test_another_foreground_app_hides_dydact_but_its_own_controls_do_not(self):
        windows = [dict(process="illustrator.exe")]
        self.assertEqual(classify_windows(windows, ["illustrator.exe"], "ChatGPT.exe"), "background")
        self.assertEqual(classify_windows(windows, ["illustrator.exe"], "Illustrator.exe"), "restored")
        self.assertEqual(classify_windows(windows, ["illustrator.exe"], "python.exe", companion_foreground=True), "restored")

    def test_closed_or_hidden_app_and_unrelated_processes(self):
        self.assertEqual(classify_windows([], ["illustrator.exe"]), "closed")
        windows = [dict(process="illustrator.exe", visible=False), dict(process="other.exe")]
        self.assertEqual(classify_windows(windows, ["illustrator.exe"]), "closed")


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.box, self.guide, self.overlay = Mock(), Mock(), Mock()
        self.probe = Mock(return_value="restored")
        self.follower = AppLifecycle(self.box, self.guide, self.overlay, ["illustrator.exe"], probe=self.probe)
        self.addCleanup(self.follower.stop)

    def test_minimize_hides_once_and_restores_the_preserved_view(self):
        self.probe.side_effect = ["restored", "minimized", "minimized", "restored"]
        for _ in range(4):
            self.follower.check()
        self.box.minimize.assert_not_called()
        self.box.hide.assert_called_once()
        self.box.restore_after_app.assert_called_once()
        self.guide.clear.assert_called_once()
        self.overlay.hide.assert_not_called()
        self.assertEqual([call.args[0] for call in self.overlay.set_app_active.call_args_list],
                         [True, False, False, True])

    def test_background_app_pauses_and_query_target_is_restored(self):
        self.follower.course = Mock()
        self.box.mode = "query"
        self.guide.target = "fill"
        self.probe.side_effect = ["restored", "background", "background", "restored"]
        for _ in range(4):
            self.follower.check()
        self.box.hide.assert_called_once()
        self.box.minimize.assert_not_called()
        self.guide.search.assert_called_once_with("fill")
        self.assertEqual([call.args[0] for call in self.overlay.set_app_active.call_args_list],
                         [True, False, False, True])
        self.follower.course.pause_for_app.assert_called_once()
        self.follower.course.resume_for_app.assert_called_once()

    def test_closing_after_app_was_seen_hides_but_starting_without_app_allows_browsing(self):
        self.probe.side_effect = ["closed", "restored", "closed"]
        self.follower.check()
        self.box.hide.assert_not_called()
        self.overlay.set_app_active.assert_called_with(False)
        self.follower.check()
        self.follower.check()
        self.box.hide.assert_called_once()

    def test_already_minimized_app_is_followed_at_startup(self):
        self.probe.return_value = "minimized"
        self.follower.start()
        self.box.hide.assert_called_once()
        self.assertTrue(self.follower.timer.isActive())

    def test_probe_failure_does_not_hide_and_recovery_still_detects_closure(self):
        self.follower.check()
        self.probe.side_effect = OSError("Native probe unavailable")
        with self.assertLogs("dydact.app_lifecycle", level="WARNING") as logs:
            self.follower.check()
            self.follower.check()
        self.assertEqual(len(logs.output), 1)
        self.box.hide.assert_not_called()
        self.probe.side_effect = None
        self.probe.return_value = "closed"
        self.follower.check()
        self.box.hide.assert_called_once()

    def test_unconfigured_app_does_not_start_polling(self):
        follower = AppLifecycle(self.box, self.guide, self.overlay, [], probe=self.probe)
        follower.start()
        self.assertFalse(follower.timer.isActive())
        self.probe.assert_not_called()


class CourseLifecycleTests(unittest.TestCase):
    def test_minimizing_stops_narration_detection_visuals_and_saves_the_resume_step(self):
        with TemporaryDirectory() as directory, \
                patch("dydact.course.progress.PROGRESS_FILE", Path(directory)/"progress.json"), \
                patch("dydact.course.runner.CourseSpeech", FakeSpeech):
            box = PromptBox(APP.primaryScreen())
            guide, stage = FakeGuide(), FakePresentation()
            course = CourseRunner(box, guide, UIGraph.load(), activity=FakeActivity(), presentation=stage)
            overlay = Mock()
            probe = Mock(return_value="restored")
            follower = AppLifecycle(box, guide, overlay, ["illustrator.exe"], probe=probe, course=course)
            try:
                box.show_mode("course")
                box.show()
                box.course_page.home.begin_btn.click()
                token = course._render_token
                self.assertTrue(course.speech.busy)
                self.assertTrue(stage.visible)
                course.speech.position = 2300
                course.speech.sentence_started.emit(1)
                follower.check()
                probe.return_value = "minimized"
                follower.check()
                self.assertTrue(box.isHidden())
                self.assertEqual(box.mode, "course")
                self.assertFalse(course.active)
                self.assertFalse(course.speech.busy)
                self.assertFalse(stage.visible)
                self.assertTrue(course.activity.suspended)
                self.assertIn("illustrator/basics/getting_started", progress.load()["positions"])
                course.activity.completed.emit(token)
                self.assertEqual(course.i, 0)
                probe.return_value = "restored"
                follower.check()
                self.assertFalse(box.isHidden())
                self.assertEqual(box.mode, "course")
                self.assertTrue(course.active)
                self.assertFalse(course.speech.paused)
                self.assertEqual(course.speech.position, 0)
                self.assertEqual(stage.sentence_index, 0)
                self.assertTrue(course.speech.busy)
                self.assertTrue(stage.visible)
                self.assertFalse(box.course_page.on_home)
            finally:
                follower.stop()
                course.stop()
                box.close()


if __name__ == "__main__":
    unittest.main()
