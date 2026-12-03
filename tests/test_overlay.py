"""Companion continuity, restrained motion, coordinate conversion and capture safety."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtWidgets import QApplication

from dydact.overlay.motion import CompanionMotion, CursorFollower, DOT_SIZE, BLINK_SECONDS, blink
from dydact.overlay.overlay import OverlayWindow
from dydact.vision.coords import Rect
from dydact.vision.find_icon import Match
from dydact.guide.guide import Entry, Guide
from dydact.uigraph.graph import Step

APP = QApplication.instance() or QApplication([])


class MotionTests(unittest.TestCase):
    def test_idle_follows_cursor_as_one_small_dot(self):
        motion = CompanionMotion()
        for cursor in ((100, 150), (300, 250), (-200, 50)):
            shape = motion.sample(0, cursor)
            self.assertEqual(shape.rect.center, cursor)
            self.assertEqual(shape.rect.w, DOT_SIZE)
            self.assertEqual(shape.emphasis, 0)

    def test_dot_travels_then_becomes_exact_target_without_overshoot(self):
        motion = CompanionMotion()
        target, cursor = Rect(400, 200, 60, 40), (100, 100)
        motion.highlight(target, 0, cursor)
        self.assertEqual(motion.sample(0, cursor).rect.center, cursor)
        for fraction in (.1, .3, .5, .8):
            shape = motion.sample(motion.duration*fraction, cursor)
            self.assertTrue(100 <= shape.rect.center[0] <= target.center[0])
            self.assertTrue(100 <= shape.rect.center[1] <= target.center[1])
            self.assertTrue(DOT_SIZE <= shape.rect.w <= target.w)
        self.assertEqual(motion.sample(1, cursor).rect, target)
        self.assertEqual(motion.mode, "highlight")

    def test_interrupting_motion_starts_at_the_current_shape(self):
        motion = CompanionMotion()
        motion.highlight(Rect(400, 200, 60, 40), 0, (100, 100))
        before = motion.sample(.15, (100, 100))
        motion.highlight(Rect(500, 100, 70, 30), .15, (100, 100))
        self.assertEqual(motion.sample(.15, (100, 100)), before)

    def test_clear_returns_to_the_current_cursor_and_keeps_following(self):
        motion = CompanionMotion()
        motion.highlight(Rect(400, 200, 60, 40), 0, (100, 100))
        motion.sample(1, (100, 100))
        motion.clear(1, (100, 100))
        self.assertEqual(motion.mode, "returning")
        shape = motion.sample(1.4, (300, 300))
        self.assertEqual(motion.mode, "cursor")
        self.assertEqual(shape.rect.center, (300, 300))
        self.assertEqual(motion.sample(2, (350, 400)).rect.center, (350, 400))

    def test_blink_has_distinct_slow_on_off_phases_with_eased_edges(self):
        self.assertEqual(BLINK_SECONDS, 2.)
        self.assertEqual(blink(0), 1.)
        self.assertEqual(blink(.5), 1.)
        self.assertEqual(blink(1.2), 0.)
        self.assertEqual(blink(1.5), 0.)
        self.assertTrue(0 < blink(.9) < 1)
        self.assertTrue(0 < blink(1.8) < 1)
        self.assertAlmostEqual(blink(0), blink(BLINK_SECONDS))

    def test_follower_is_monotonic_and_independent_of_frame_interval(self):
        fast, slow = CursorFollower(), CursorFollower()
        fast.sample((0., 0.), 0.)
        slow.sample((0., 0.), 0.)
        first = fast.sample((100., 0.), .008)
        second = fast.sample((100., 0.), .016)
        self.assertTrue(0 < first[0] < second[0] < 100)
        self.assertAlmostEqual(second[0], slow.sample((100., 0.), .016)[0])

    def test_follower_resets_after_teleports_instead_of_flying_across_screen(self):
        follower = CursorFollower()
        follower.sample((0., 0.), 0.)
        self.assertEqual(follower.sample((1000., 500.), .008), (1000., 500.))


class OverlayTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.
        self.cursor = QPoint(100, 100)
        self.overlay = OverlayWindow(APP.primaryScreen(), clock=lambda: self.now,
                                     cursor_provider=lambda: self.cursor)
        self.addCleanup(self.overlay.close)

    def test_clear_keeps_companion_and_small_render_surface(self):
        self.overlay.show_box(Rect(400, 200, 60, 40), "Pen")
        self.now = 1.
        self.overlay._tick()
        self.assertEqual(self.overlay._motion.mode, "highlight")
        self.overlay.clear()
        self.now = 2.
        self.overlay._tick()
        self.assertEqual(self.overlay._motion.mode, "cursor")
        self.assertEqual(self.overlay.width(), 40)
        self.assertEqual(self.overlay.height(), 40)

    def test_physical_target_coordinates_use_source_screen_origin_and_dpi(self):
        self.overlay._screen = SimpleNamespace(devicePixelRatio=lambda: 2., geometry=lambda: QRect(-500, 100, 500, 400))
        self.assertEqual(self.overlay._to_global(Rect(20, 40, 80, 60)), Rect(-490, 120, 40, 30))

    def test_overlay_never_accepts_input_or_focus(self):
        flags = self.overlay.windowFlags()
        self.assertTrue(flags & Qt.WindowTransparentForInput)
        self.assertTrue(flags & Qt.WindowDoesNotAcceptFocus)
        self.assertTrue(self.overlay.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertTrue(self.overlay.testAttribute(Qt.WA_ShowWithoutActivating))

    def test_capture_fallback_hides_surface_then_restores_companion(self):
        with patch("dydact.overlay.overlay._force_topmost"), patch("dydact.overlay.overlay.exclude_from_capture"):
            self.overlay.show()
            self.overlay.set_capture_hidden(True)
            self.assertFalse(self.overlay.isVisible())
            self.assertFalse(self.overlay._anim.isActive())
            self.overlay.set_capture_hidden(False)
            self.assertTrue(self.overlay.isVisible())
            self.assertTrue(self.overlay._anim.isActive())
            self.overlay.close()
            self.assertFalse(self.overlay._anim.isActive())

    def test_inactive_app_hides_all_surfaces_and_rejects_late_guidance(self):
        with patch("dydact.overlay.overlay._force_topmost"), patch("dydact.overlay.overlay.exclude_from_capture"):
            self.overlay.show()
            self.overlay.show_drawing(Rect(200, 200, 100, 100))
            self.assertTrue(self.overlay._drawing.isVisible())
            self.overlay.set_capture_hidden(True)
            self.overlay.set_app_active(False)
            self.overlay.set_capture_hidden(False)
            self.overlay.show_box(Rect(400, 200, 60, 40), "Late result")
            self.overlay.show_drawing(Rect(200, 200, 100, 100))
            self.assertFalse(self.overlay.isVisible())
            self.assertFalse(self.overlay._drawing.isVisible())
            self.assertFalse(self.overlay._anim.isActive())
            self.assertIsNone(self.overlay._box)
            self.overlay.set_app_active(True)
            self.assertTrue(self.overlay.isVisible())
            self.assertTrue(self.overlay._anim.isActive())

    def test_return_during_capture_waits_until_capture_finishes(self):
        with patch("dydact.overlay.overlay._force_topmost"), patch("dydact.overlay.overlay.exclude_from_capture"):
            self.overlay.show()
            self.overlay.set_app_active(False)
            self.overlay.set_capture_hidden(True)
            self.overlay.set_app_active(True)
            self.assertFalse(self.overlay.isVisible())
            self.overlay.set_capture_hidden(False)
            self.assertTrue(self.overlay.isVisible())

    def test_labels_stay_on_screen_when_target_is_at_top_edge(self):
        self.overlay.show_box(Rect(2, 0, 50, 30), "1. Selection")
        self.now = 1.
        self.overlay._tick()
        label = self.overlay._label_rect
        self.assertIsNotNone(label)
        self.assertGreaterEqual(label.top(), 0)
        self.assertGreater(label.top(), self.overlay._shape.rect.y)

    def test_highlight_corners_stay_purple_in_both_blink_phases(self):
        self.overlay.show_box(Rect(400, 200, 60, 40))
        colors = []
        for offset in (.2, 1.2):
            self.now = self.overlay._motion.duration+offset
            self.overlay._sync_surface(self.now)
            image = self.overlay.grab().toImage()
            dpr = image.devicePixelRatio()
            target = self.overlay._shape.rect
            length = min(12., target.w*.4, target.h*.4)
            x = round((target.x+length-1-self.overlay.x())*dpr)
            y = round((target.y-self.overlay.y())*dpr)
            colors.append(max((image.pixelColor(x+dx, y+dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)),
                              key=lambda color: (color.alpha(), color.blue())))
        red, green, blue, alpha = colors[0].getRgb()
        self.assertAlmostEqual(red, 124, delta=5)
        self.assertAlmostEqual(green, 92, delta=5)
        self.assertEqual(blue, 255)
        self.assertEqual(alpha, 255)
        self.assertGreater(colors[1].blue(), 235)
        self.assertLess(colors[1].alpha(), colors[0].alpha())

    def test_idle_cursor_moves_cached_sprite_without_resizing_or_repainting(self):
        self.overlay.grab()  # Populate the cached sprite.
        self.assertTrue(self.overlay._sprite_valid)
        with patch.object(self.overlay, "resize", wraps=self.overlay.resize) as resize, \
                patch.object(self.overlay, "update", wraps=self.overlay.update) as repaint:
            for index in range(1, 30):
                self.cursor = QPoint(100+index, 100+index)
                self.now = index*.008
                self.overlay._sync_surface(self.now)
            resize.assert_not_called()
            repaint.assert_not_called()
        self.overlay._tick()
        self.assertEqual(self.overlay._anim.interval(), 8)
        self.assertEqual(self.overlay._anim.timerType(), Qt.PreciseTimer)

    def test_edge_offset_has_hysteresis_instead_of_flipping_each_pixel(self):
        bounds = APP.primaryScreen().geometry()
        self.cursor = QPoint(bounds.right()-20, bounds.center().y())
        self.now = 1.
        self.overlay._cursor_anchor()
        self.assertTrue(self.overlay._anchor_left)
        for offset in (29, 31, 29, 32, 30):
            self.cursor = QPoint(bounds.right()-offset, bounds.center().y())
            self.now += .008
            self.overlay._cursor_anchor()
            self.assertTrue(self.overlay._anchor_left)
        self.cursor = QPoint(bounds.right()-75, bounds.center().y())
        self.overlay._cursor_anchor()
        self.assertFalse(self.overlay._anchor_left)


class GuidancePresentationTests(unittest.TestCase):
    def test_confidence_and_debug_coordinates_are_not_shown_to_learner(self):
        guide = SimpleNamespace(_stale=lambda entry: False, _idle=Mock(), box=Mock(),
                                _line=lambda entry: "Click Pen.", session_status=Mock(), session_target=Mock(),
                                clicks=Mock(), overlay=Mock(), cursor=0, _request_id=7,
                                _nav_hint=lambda: "")
        entry = Entry(Step("pen", "click", "", final=True))
        Guide._show_result(guide, entry, Match("pen", .9321, [50, 60, 44, 36], 1., "pen_dark_unselected"), .123)
        self.assertEqual(guide.overlay.show_box.call_args.args[1], "1. Pen")
        self.assertEqual(guide.box.set_status.call_args.args[0], "Click Pen.")


if __name__ == "__main__":
    unittest.main()
