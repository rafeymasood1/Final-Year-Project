"""Cue placement, uncluttered narration, readable rendering and exact-crop OCR reuse."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtCore import Qt

from dydact.overlay.placement import cue_position
from dydact.ui.guidance_cue import GuidanceCue
from dydact.ui.frontend import PromptBox, LOGO
from dydact.vision.coords import Rect
from dydact.vision.ocr import TextFinder
import test_narration as fixtures


class PlacementTests(unittest.TestCase):
    def test_right_panel_cue_stays_on_screen_without_covering_the_target(self):
        target = Rect(760, 170, 20, 20)
        box = cue_position((250, 60), Rect(0, 0, 800, 500), target=target)
        self.assertGreaterEqual(box.x, 0)
        self.assertLessEqual(box.x+box.w, 800)
        self.assertTrue(box.x+box.w <= target.x or box.y+box.h <= target.y or box.y >= target.y+target.h)

    def test_canvas_corner_avoids_artwork(self):
        canvas, occupied = Rect(100, 80, 600, 350), Rect(100, 80, 300, 150)
        box = cue_position((250, 60), Rect(0, 0, 800, 500), canvas=canvas, obstacles=[occupied])
        self.assertGreaterEqual(box.x, occupied.x+occupied.w)

    def test_panel_caption_uses_canvas_edge_to_leave_other_controls_visible(self):
        canvas = Rect(100, 80, 430, 350)
        box = cue_position((250, 60), Rect(0, 0, 800, 500), target=Rect(600, 190, 20, 20), canvas=canvas)
        self.assertLessEqual(box.x+box.w, canvas.x+canvas.w)

    def test_cue_renders_a_dark_readable_background_and_does_not_accept_input(self):
        cue = GuidanceCue(fixtures.APP.primaryScreen())
        self.addCleanup(cue.close)
        cue.present("Click Fill.", target=Rect(400, 200, 20, 20))
        image = cue.grab().toImage()
        color = image.pixelColor(round(cue.width()/2*image.devicePixelRatio()), round(5*image.devicePixelRatio()))
        self.assertGreater(color.alpha(), 240)
        self.assertLess(color.lightness(), 70)
        self.assertTrue(cue.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.assertTrue(cue.testAttribute(Qt.WA_TransparentForMouseEvents))

    def test_full_details_remain_accessible_without_a_permanent_card(self):
        box = PromptBox(fixtures.APP.primaryScreen())
        self.addCleanup(box.close)
        box.show_mode("course")
        box.course_page.set_state("Course", "Step", "Click Fill.", (1, 4), True, "Skip")
        box.course_page.set_details("Fill", "Color controls", "Select a swatch.")
        box.set_course_compact(True)
        self.assertTrue(box.card.isHidden())
        self.assertEqual(box.size().width(), LOGO)
        box.toggle_menu()
        self.assertFalse(box.menu_details.isHidden())
        self.assertFalse(box.menu_replay.isHidden())
        box.menu_details.click()
        self.assertFalse(box.card.isHidden())
        self.assertTrue(box._course_details)


class OcrCacheTests(unittest.TestCase):
    def test_only_identical_pixels_and_geometry_reuse_ocr(self):
        finder = TextFinder.__new__(TextFinder)
        quad = [[1, 1], [15, 1], [15, 10], [1, 10]]
        finder._engine = Mock(return_value=([[quad, "Fill", .95]], 0.))
        frame = np.zeros((100, 120, 3), dtype=np.uint8)
        finder._recognize(frame, (10, 10, 80, 70))
        finder._recognize(frame.copy(), (10, 10, 80, 70))
        self.assertEqual(finder._engine.call_count, 1)
        frame[20, 20] = 255
        finder._recognize(frame, (10, 10, 80, 70))
        finder._recognize(frame, (11, 10, 80, 70))
        self.assertEqual(finder._engine.call_count, 3)


class AdaptiveRunnerTests(unittest.TestCase):
    make_runner = fixtures.NarrationTests.make_runner

    def test_voice_led_practice_is_clear_then_shows_a_short_corner_instruction(self):
        runner = self.make_runner()
        runner.cue = Mock()
        runner.box.set_course_compact = Mock()
        runner.box.reset_course_details = Mock()
        runner.box._screen = fixtures.APP.primaryScreen()
        size = runner.box._screen.geometry()
        runner.guide.cap = SimpleNamespace(monitor=dict(left=0, top=0, width=size.width(), height=size.height()))
        runner.activity.screen = None
        runner.next()
        self.assertTrue(runner.session.state.screen_pending)
        runner.cue.present.assert_not_called()
        runner.activity.screen_observed.emit(runner._render_token, dict(screen="workspace"))
        self.assertTrue(runner.speech.busy)
        runner.box.set_course_compact.assert_called_with(True)
        runner.cue.present.assert_not_called()
        runner.speech._clip_playing = False
        runner._sync_cues()
        runner.cue.present.assert_not_called()  # No pre-playback flash.
        runner.speech._clip_playing = True
        runner._sync_cues()
        runner.speech._clip_playing = False
        runner._sync_cues()
        runner.cue.present.assert_not_called()  # Buffering does not expose the text either.
        runner.speech.finish(True)
        runner.cue.present.assert_called()
        self.assertEqual(runner.cue.present.call_args.args[0], runner.session.state.step.instruction)
        runner.cue.present.reset_mock()
        runner.pause_for_app()
        runner.cue.present.assert_not_called()
        runner.cue.clear.assert_called()

    def test_failed_narration_restores_readable_practice_text(self):
        runner = self.make_runner()
        runner.cue = Mock()
        runner.box.set_course_compact = Mock()
        runner.box.reset_course_details = Mock()
        runner.box._screen = fixtures.APP.primaryScreen()
        size = runner.box._screen.geometry()
        runner.guide.cap = SimpleNamespace(monitor=dict(left=0, top=0, width=size.width(), height=size.height()))
        runner.next()
        runner.cue.present.assert_not_called()
        runner.speech.finish(False)
        runner.cue.present.assert_called()
        self.assertEqual(runner.cue.present.call_args.args[0], runner.session.state.step.instruction)

    def test_muting_narration_immediately_restores_practice_text(self):
        runner = self.make_runner()
        runner.cue = Mock()
        runner.box.set_course_compact = Mock()
        runner.box.reset_course_details = Mock()
        runner.box._screen = fixtures.APP.primaryScreen()
        size = runner.box._screen.geometry()
        runner.guide.cap = SimpleNamespace(monitor=dict(left=0, top=0, width=size.width(), height=size.height()))
        runner.next()
        runner.cue.present.assert_not_called()
        runner._toggle_narration(False)
        runner.cue.present.assert_called()

    def test_detected_target_label_stays_visible_through_audio_preparation_and_playback(self):
        runner = self.make_runner()
        runner.cue = Mock()
        runner.box.set_course_compact = Mock()
        runner.box.reset_course_details = Mock()
        runner.box._screen = fixtures.APP.primaryScreen()
        size = runner.box._screen.geometry()
        runner.guide.cap = SimpleNamespace(monitor=dict(left=0, top=0, width=size.width(), height=size.height()))
        runner._move(2)
        runner.guide.session_target.emit(runner._render_token, dict(rect=Rect(50, 60, 20, 20), text="Click Rectangle."))
        runner.cue.clear.reset_mock()
        for playing in (False, True, False):
            runner.speech._clip_playing = playing
            runner._sync_cues()
        runner.cue.clear.assert_not_called()
        self.assertEqual(runner.cue.present.call_args.args[0], "Click Rectangle.")

    def test_late_target_cannot_restore_a_cue_after_skip(self):
        runner = self.make_runner()
        runner._move(2)
        old = runner._render_token
        runner.next()
        runner.guide.session_target.emit(old, dict(rect=Rect(10, 10, 20, 20), text="Old control"))
        self.assertIsNone(runner._cue_anchor)
