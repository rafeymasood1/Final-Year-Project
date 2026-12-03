"""The learner's icon-only dock must open Properties without the Window menu."""
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

import cv2
import numpy as np

from dydact.guide.guide import Guide
from dydact.uigraph.graph import UIGraph
from dydact.vision.find_icon import IconFinder, iou
from dydact.vision.panel_text import find_collapsed_properties


class IconDockTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.finder = IconFinder()
        cls.frame = cv2.imread(str(Path(__file__).parent/'fixtures/properties-icon-dock.png'))

    @classmethod
    def tearDownClass(cls):
        cls.finder._pool.shutdown(wait=True, cancel_futures=True)

    def test_exact_icon_only_screenshot_resolves_direct_properties_route(self):
        future = Future()
        future.set_result(self.finder)
        visible = np.ones(self.frame.shape[:2], bool)
        guide = SimpleNamespace(graph=UIGraph.load(), _finder=future,
            layout_detector=SimpleNamespace(visible_control=Mock(return_value=(None,False))),
            _uia_control=Mock(side_effect=AssertionError('icon dock must avoid another accessibility query')),
            _expanded=Mock())
        guide._screen_control = lambda *args: Guide._screen_control(guide, *args)
        Guide._route_worker(guide, self.frame, visible, 0, 'properties', False, 1)
        _, _, route, seen, _ = guide._expanded.emit.call_args.args
        self.assertEqual([step.node for step in route.steps], ['properties'])
        self.assertEqual(seen['properties'].ref, 'dock_icon')
        self.assertGreater(iou(seen['properties'].box, [80,32,30,30]), .85)

    def test_hidden_icon_or_missing_siblings_cannot_become_a_dock_opener(self):
        visible = np.ones(self.frame.shape[:2], bool)
        visible[32:62,80:110] = False
        self.assertIsNone(find_collapsed_properties(self.frame, visible, self.finder))
        isolated = self.frame.copy()
        isolated[65:170,78:114] = 184
        self.assertIsNone(find_collapsed_properties(isolated, np.ones_like(visible), self.finder))

    def test_moved_and_scaled_dock_keeps_image_relative_bounds(self):
        small = cv2.resize(self.frame, None, fx=.8, fy=.8, interpolation=cv2.INTER_AREA)
        scene = np.full((400,600,3), 184, np.uint8)
        scene[50:50+small.shape[0],500:500+small.shape[1]] = small
        hit = find_collapsed_properties(scene, np.ones(scene.shape[:2],bool), self.finder)
        self.assertIsNotNone(hit)
        self.assertGreater(iou(hit.box, [564,76,24,24]), .7)
