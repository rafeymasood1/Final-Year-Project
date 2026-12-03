"""Speed paths must retain full-resolution scoring, scope and stale-work safety."""
from concurrent.futures import CancelledError
from unittest.mock import patch
import unittest

import cv2
import numpy as np

from dydact.vision.find_icon import IconFinder, iou


class IconSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.finder = IconFinder()

    @classmethod
    def tearDownClass(cls):
        cls.finder._pool.shutdown(wait=True, cancel_futures=True)

    def setUp(self):
        f = self.finder
        f.clear_result_cache()
        f.last.clear()
        f.last_scale.clear()
        f.search_regions = None
        f.theme = "dark"
        f.scale_hint = 1.0
        f.scale_confirmed = True
        f.optimized = True

    def frame(self, icon="pen", theme="dark", state="unselected", scale=1.0, x=70, y=90, shape=(480, 640)):
        f = self.finder
        index = next(i for i, (stem, _) in enumerate(f.refs[icon]) if stem == f"{icon}_{theme}_{state}")
        template = f._template(icon, index, scale)
        background = {"dark": 50, "medium-dark": 83, "medium-light": 184, "light": 255}[theme]
        frame = np.full(shape, background, dtype=np.uint8)
        h, w = template.shape
        frame[y:y+h, x:x+w] = template
        return frame, [x, y, w, h]

    def test_theme_state_and_scale_variants_keep_expected_location(self):
        for theme in ("dark", "medium-dark", "medium-light", "light"):
            for state in ("selected", "unselected"):
                for scale in (.75, 1.0, 1.25):
                    with self.subTest(theme=theme, state=state, scale=scale):
                        self.setUp()
                        self.finder.theme = theme
                        self.finder.scale_hint = scale
                        frame, truth = self.frame(theme=theme, state=state, scale=scale)
                        hit = self.finder.find(frame, "pen")
                        self.assertIsNotNone(hit)
                        self.assertGreater(iou(hit.box, truth), .65)

    def test_coarse_proposals_are_refined_with_original_scoring(self):
        frame, truth = self.frame()
        hit = self.finder.find(frame, "pen")
        self.finder.optimized = False
        self.finder.last.clear()
        self.finder.last_scale.clear()
        exact = self.finder.find(frame, "pen")
        self.assertEqual(hit.box, exact.box)
        self.assertEqual(hit.ref, exact.ref)
        self.assertAlmostEqual(hit.score, exact.score, delta=.001)
        self.assertGreater(iou(hit.box, truth), .65)

    def test_failed_coarse_proposals_fall_back_to_exact_search(self):
        frame, truth = self.frame()
        with patch("dydact.vision.find_icon.coarse_peaks", return_value=[]) as coarse:
            hit = self.finder.find(frame, "pen")
        self.assertTrue(coarse.called)
        self.assertIsNotNone(hit)
        self.assertGreater(iou(hit.box, truth), .65)

    def test_unchanged_positive_uses_cache_without_correlation_and_returns_a_copy(self):
        frame, _ = self.frame()
        first = self.finder.find(frame, "pen")
        original_box = list(first.box)
        first.box[0] = 9999
        with patch("dydact.vision.find_icon.cv2.matchTemplate", side_effect=AssertionError("cached result must not correlate")):
            second = self.finder.find(frame, "pen")
        self.assertEqual(second.box, original_box)

    def test_artwork_changes_far_from_positive_do_not_invalidate_local_hit(self):
        frame, _ = self.frame()
        first = self.finder.find(frame, "pen")
        frame[400:440, 500:600] = 255
        with patch("dydact.vision.find_icon.cv2.matchTemplate", side_effect=AssertionError("unchanged toolbar")):
            self.assertEqual(self.finder.find(frame, "pen"), first)

    def test_changed_icon_pixels_invalidate_positive(self):
        frame, _ = self.frame()
        self.assertIsNotNone(self.finder.find(frame, "pen"))
        frame[:] = 50
        self.assertIsNone(self.finder.find(frame, "pen"))

    def test_unchanged_absence_is_cached_but_new_icon_invalidates_miss(self):
        frame = np.full((240, 320), 50, dtype=np.uint8)
        self.assertIsNone(self.finder.find(frame, "pen"))
        with patch("dydact.vision.find_icon.cv2.matchTemplate", side_effect=AssertionError("cached miss")):
            self.assertIsNone(self.finder.find(frame, "pen"))
        changed, truth = self.frame(shape=frame.shape)
        hit = self.finder.find(changed, "pen")
        self.assertIsNotNone(hit)
        self.assertGreater(iou(hit.box, truth), .65)

    def test_mask_changes_reject_cached_location(self):
        frame, truth = self.frame()
        visible = np.ones(frame.shape, dtype=bool)
        self.assertIsNotNone(self.finder.find(frame, "pen", visible=visible))
        x, y, w, h = truth
        visible[y:y+h, x:x+w] = False
        self.assertIsNone(self.finder.find(frame, "pen", visible=visible))

    def test_layout_change_rejects_last_location_outside_new_scope(self):
        frame, _ = self.frame()
        self.assertIsNotNone(self.finder.find(frame, "pen"))
        self.finder.search_regions = [(400, 0, 120, 480)]
        self.assertIsNone(self.finder.find(frame, "pen"))

    def test_small_toolbar_movement_uses_wider_neighborhood_before_global_search(self):
        frame, _ = self.frame()
        self.finder.find(frame, "pen")
        moved, truth = self.frame(x=115)
        with patch.object(self.finder, "_match", side_effect=AssertionError("local neighborhood should suffice")):
            hit = self.finder.find(moved, "pen")
        self.assertIsNotNone(hit)
        self.assertGreater(iou(hit.box, truth), .65)

    def test_flyout_coordinates_and_cache_are_independent_of_full_frame(self):
        frame, truth = self.frame(shape=(160, 240))
        hit = self.finder.find(frame, "pen", flyout=True)
        self.assertIsNotNone(hit)
        self.assertGreater(iou(hit.box, truth), .65)
        with patch("dydact.vision.find_icon.cv2.matchTemplate", side_effect=AssertionError("cached flyout")):
            self.assertEqual(self.finder.find(frame, "pen", flyout=True), hit)

    def test_cancellation_prevents_work_and_even_cached_results(self):
        frame, _ = self.frame()
        self.finder.find(frame, "pen")
        with patch("dydact.vision.find_icon.cv2.matchTemplate", side_effect=AssertionError("cancelled")):
            with self.assertRaises(CancelledError):
                self.finder.find(frame, "pen", cancelled=lambda: True)

    def test_cached_unverified_hit_cannot_bypass_lookalike_verification(self):
        frame, _ = self.frame()
        self.assertIsNotNone(self.finder.find(frame, "pen", verify=False))
        with patch.object(self.finder, "_lookalike", return_value=True) as verify:
            self.assertIsNone(self.finder.find(frame, "pen", verify=True))
        self.assertTrue(verify.called)

    def test_confirmed_scale_change_invalidates_cached_absence(self):
        frame, _ = self.frame(scale=1.25, shape=(240, 320))
        with patch.object(self.finder, "_match", return_value=[]):
            self.assertIsNone(self.finder.find(frame, "pen"))
        # A different target may calibrate a scale between these requests.
        self.finder.scale_hint = 1.25
        hit = self.finder.find(frame, "pen")
        self.assertIsNotNone(hit)
        self.assertEqual(hit.scale, 1.25)

    def test_calibration_change_during_search_cannot_cache_an_old_scale_miss(self):
        frame, _ = self.frame()
        def sibling_calibrates(*args, **kwargs):
            self.finder.scale_hint = 1.25
            self.finder._calibration_revision += 1
            return []
        with patch.object(self.finder, "_match", side_effect=sibling_calibrates):
            self.assertIsNone(self.finder.find(frame, "pen"))
        self.assertFalse(self.finder._results)

    def test_coarse_search_keeps_icons_at_frame_edges(self):
        for x, y in ((0, 0), (1, 1), (590, 430)):
            with self.subTest(x=x, y=y):
                self.setUp()
                frame, truth = self.frame(x=x, y=y)
                hit = self.finder.find(frame, "pen")
                self.assertIsNotNone(hit)
                self.assertGreater(iou(hit.box, truth), .65)

    def test_cancellation_is_rechecked_between_search_stages(self):
        calls = []
        def cancelled():
            calls.append(None)
            return len(calls) >= 3
        with self.assertRaises(CancelledError):
            self.finder.find(np.full((240, 320), 50, dtype=np.uint8), "pen", cancelled=cancelled)
        self.assertGreaterEqual(len(calls), 3)

    def test_theme_change_discards_old_cache(self):
        frame, _ = self.frame()
        self.finder.find(frame, "pen")
        changed, truth = self.frame(theme="light")
        self.finder._theme_checked = 0
        self.finder.prepare_frame(changed)
        self.assertEqual(self.finder.theme, "light")
        hit = self.finder.find(changed, "pen")
        self.assertIsNotNone(hit)
        self.assertGreater(iou(hit.box, truth), .65)


if __name__ == "__main__":
    unittest.main()
