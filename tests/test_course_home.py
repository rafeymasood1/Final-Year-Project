"""Course browsing is quiet; only an explicit lesson action starts playback."""
import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, QRect, Signal
from PySide6.QtWidgets import QLabel

from dydact.course import progress
from dydact.course.model import lesson_revision, load_lesson
from dydact.course.runner import CourseRunner
from dydact.ui.frontend import PromptBox
from dydact.uigraph.graph import UIGraph
from test_narration import APP, FakeActivity, FakeBox, FakeGuide, FakePresentation, FakeSpeech


class Screen(QObject):
    availableGeometryChanged = Signal()

    def __init__(self, width=1280, height=720):
        super().__init__()
        self.bounds = QRect(0, 0, width, height)

    def availableGeometry(self):
        return self.bounds


class CourseHomeTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.progress_file = Path(directory.name) / "progress.json"
        file_patch = patch("dydact.course.progress.PROGRESS_FILE", self.progress_file)
        file_patch.start()
        self.addCleanup(file_patch.stop)
        speech_patch = patch("dydact.course.runner.CourseSpeech", FakeSpeech)
        speech_patch.start()
        self.addCleanup(speech_patch.stop)
        self.box, self.guide, self.stage = FakeBox(), FakeGuide(), FakePresentation()
        self.guide.ensure_app_available = Mock(return_value=True)
        self.runner = self.new_runner(self.box, self.guide, self.stage)
        self.runner._on_mode("course")

    def new_runner(self, box, guide, stage=None):
        runner = CourseRunner(box, guide, UIGraph.load(), presentation=stage, activity=FakeActivity())
        self.addCleanup(box.course_page.close)
        self.addCleanup(runner.stop)
        return runner

    def test_opening_and_selecting_lessons_never_start_narration_or_detection(self):
        r = self.runner
        self.assertTrue(r.page.on_home)
        self.assertFalse(r.active)
        self.assertEqual(r.speech.text, "")
        self.assertFalse(self.stage.visible)
        self.guide.ensure_app_available.assert_not_called()
        self.assertFalse(hasattr(r.activity, "rule"))
        r.page.home.lesson_buttons["arrange_tiles"].click()
        self.assertEqual(r.module_id, "arrange_tiles")
        self.assertFalse(r.active)
        self.assertEqual(r.speech.text, "")
        self.guide.ensure_app_available.assert_not_called()

    def test_start_plays_the_selected_lesson_only_after_click(self):
        r = self.runner
        r.page.home.lesson_buttons["arrange_tiles"].click()
        r.page.home.begin_btn.click()
        self.assertTrue(r.active)
        self.assertFalse(r.page.on_home)
        self.assertEqual(r.lesson.id, "arrange-tiles")
        self.assertEqual(r.speech.text, r.lesson.steps[0].say)

    def test_overview_clears_guidance_and_requires_explicit_resume(self):
        r = self.runner
        r.page.home.begin_btn.click()
        index = next(i for i, step in enumerate(r.lesson.steps) if step.type == "do")
        r._move(index)
        token = r._render_token
        r.page.overview_btn.click()
        self.assertTrue(r.page.on_home)
        self.assertFalse(r.active)
        self.assertIsNone(r.guide.target)
        self.assertTrue(r.activity.suspended)
        self.assertFalse(r.speech.busy)
        self.assertEqual(r.page.home.begin_btn.text(), "Resume lesson")
        r.activity.completed.emit(token)
        self.assertEqual(r.i, index)
        r.page.home.begin_btn.click()
        self.assertTrue(r.active)
        self.assertEqual(r.i, index)

    def test_saved_resume_survives_a_new_runner(self):
        r = self.runner
        r.page.home.begin_btn.click()
        r._move(3)
        r.show_overview()
        fresh = self.new_runner(FakeBox(), FakeGuide())
        fresh._on_mode("course")
        self.assertFalse(fresh.active)
        self.assertEqual(fresh.page.home.begin_btn.text(), "Resume lesson")
        fresh.page.home.begin_btn.click()
        self.assertEqual(fresh.i, 3)

    def test_completed_lesson_is_reviewable_and_next_lesson_is_recommended(self):
        progress.mark_done("illustrator/basics/getting_started")
        fresh = self.new_runner(FakeBox(), FakeGuide())
        fresh._on_mode("course")
        self.assertEqual(fresh.module_id, "arrange_tiles")
        self.assertEqual(fresh.page.home.progress_label.text(), "1/3 completed")
        fresh.page.home.lesson_buttons["getting_started"].click()
        self.assertEqual(fresh.page.home.begin_btn.text(), "Review lesson")
        self.assertFalse(fresh.active)
        fresh.page.home.begin_btn.click()
        self.assertEqual(fresh.i, 0)

    def test_changed_curriculum_does_not_resume_at_an_unrelated_step(self):
        r = self.runner
        preview = load_lesson(r.path)
        altered = replace(preview, steps=tuple(reversed(preview.steps)))
        progress.save_position(r._key(), 3, lesson_revision(altered))
        r.show_overview()
        self.assertEqual(r.page.home.begin_btn.text(), "Start lesson")

    def test_home_voice_preference_is_quiet_and_used_by_the_lesson(self):
        r = self.runner
        r.page.home.narration.setChecked(False)
        self.assertFalse(r.speech.enabled)
        self.assertFalse(r.speech.busy)
        r.page.home.begin_btn.click()
        self.assertFalse(r.speech.busy)
        self.assertFalse(r.page.next_btn.isHidden())

    def test_reset_course_clears_its_progress_without_starting_or_touching_other_courses(self):
        r = self.runner
        for module in ("getting_started", "arrange_tiles", "navigate_and_save"):
            progress.mark_done("illustrator/basics/" + module)
        progress.mark_done("illustrator/advanced/other")
        progress.save_position("illustrator/advanced/other", 2, "other-revision")
        r.show_overview()
        r.page.home.reset_btn.click()
        self.assertFalse(r.page.home.reset_panel.isHidden())
        self.assertFalse(r.page.home.begin_btn.isEnabled())
        r.page.home.reset_course_btn.click()
        self.assertEqual(r.page.home.progress_label.text(), "0/3 completed")
        self.assertEqual(r.page.home.begin_btn.text(), "Start lesson")
        self.assertFalse(r.active)
        self.assertFalse(r.speech.busy)
        data = progress.load()
        self.assertEqual(data["completed"], ["illustrator/advanced/other"])
        self.assertIn("illustrator/advanced/other", data["positions"])

    def test_reset_lesson_keeps_other_lessons_and_cancel_keeps_everything(self):
        r = self.runner
        for module in ("getting_started", "arrange_tiles", "navigate_and_save"):
            progress.mark_done("illustrator/basics/" + module)
        r.show_overview()
        before = progress.load()
        r.page.home.reset_btn.click()
        r.page.home.reset_cancel_btn.click()
        self.assertEqual(progress.load(), before)
        r.page.home.lesson_buttons["arrange_tiles"].click()
        r.page.home.reset_btn.click()
        r.page.home.reset_lesson_btn.click()
        self.assertEqual(r.page.home.progress_label.text(), "2/3 completed")
        self.assertNotIn("illustrator/basics/arrange_tiles", progress.load()["completed"])
        self.assertIn("illustrator/basics/getting_started", progress.load()["completed"])

    def test_reset_clears_in_memory_resume_and_does_not_restore_it_on_reopening(self):
        r = self.runner
        r.page.home.begin_btn.click()
        r._move(3)
        r.show_overview()
        r.page.home.reset_btn.click()
        r.page.home.reset_lesson_btn.click()
        r._on_mode("query")
        r._on_mode("course")
        self.assertEqual(r.page.home.begin_btn.text(), "Start lesson")
        self.assertEqual(progress.load()["positions"], {})

    def test_reset_failure_keeps_the_saved_progress(self):
        progress.mark_done("illustrator/basics/getting_started")
        self.runner.show_overview()
        with patch("dydact.course.progress._write", side_effect=OSError("Locked")), \
                self.assertLogs("dydact.course.runner", level="ERROR"):
            self.runner.reset_progress(True)
        self.assertIn("illustrator/basics/getting_started", progress.load()["completed"])
        self.assertIn("could not be reset", self.runner.page.home.reset_notice.text())

    def test_unavailable_app_is_checked_only_when_starting(self):
        r = self.runner
        self.guide.ensure_app_available.return_value = False
        self.box.status = QLabel("Open Illustrator to start.")
        r.show_overview()
        self.guide.ensure_app_available.assert_not_called()
        r.page.home.begin_btn.click()
        self.assertFalse(r.active)
        self.assertFalse(r.speech.busy)
        self.assertIn("Open Illustrator", r.page.text.text())

    def test_home_and_menu_fit_small_screen_with_accessible_scroll_and_actions(self):
        progress.mark_done("illustrator/basics/getting_started")
        for height in (600, 720, 800):
            screen = Screen(height=height)
            box = PromptBox(screen)
            r = self.new_runner(box, FakeGuide())
            box.show_mode("course")
            box.show()
            APP.processEvents()
            box.dock()
            self.assertTrue(box.course_page.on_home)
            self.assertLessEqual(box.height(), height)
            self.assertTrue(box.rect().contains(box.course_page.home.begin_btn.mapTo(box, box.course_page.home.begin_btn.rect().center())))
            box.toggle_menu()
            APP.processEvents()
            self.assertLessEqual(box.height(), height)
            box.toggle_menu()
            box.course_page.home.reset_btn.click()
            APP.processEvents()
            box.dock()
            self.assertFalse(box.course_page.home.reset_panel.isHidden())
            self.assertLessEqual(box.height(), height)
            action = box.course_page.home.reset_course_btn
            self.assertTrue(box.rect().contains(action.mapTo(box, action.rect().center())))
            box.close()


if __name__ == "__main__":
    unittest.main()
