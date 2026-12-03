"""Control coverage, real native asset dimensions, and safe dynamic swatch lookup."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import cv2
import numpy as np

from dydact.paths import DATA, REFS, themed_pngs
from dydact.uigraph.graph import UIGraph
from dydact.vision.find_icon import IconFinder, Match, iou


class ControlSupportTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = UIGraph.load()
        cls.finder = IconFinder()

    @classmethod
    def tearDownClass(cls):
        cls.finder._pool.shutdown(wait=True, cancel_futures=True)

    def test_every_shipped_icon_has_a_detection_method(self):
        self.assertFalse(self.graph.problems(REFS))
        for name in self.graph.icon_names():
            self.assertTrue(self.graph.nodes[name].uia_selector or name in self.finder.refs
                            or name in self.finder.anchored, name)

    def test_native_square_assets_keep_their_dimensions(self):
        manifest = json.loads((DATA/'control_sources/manifest.json').read_text())
        for name in manifest['controls']:
            paths = list(themed_pngs(REFS/name))
            self.assertEqual(len(paths), 8, name)
            image = cv2.imread(str(paths[0][2]), cv2.IMREAD_GRAYSCALE)
            self.assertEqual(self.finder.refs[name][0][1].shape, image.shape, name)
        self.assertEqual(self.finder.refs['swap_fill_and_stroke'][0][1].shape, (26,26))

    def test_layers_controls_use_live_names_and_panel_scope(self):
        graph = self.graph
        for name in ('save_selection', 'apply_filter', 'toggles_lock', 'create_new_layer'):
            self.assertEqual(graph.control_scopes[name]['name'], 'AdobeLayerPalette')
            self.assertEqual(graph.nodes[name].uia_selector['control_type'], 'ButtonControl')
        for name in ('layers', 'libraries', 'comments'):
            route = graph.route(name, lambda _: False)
            self.assertEqual(route.steps[0].node, 'menu.window.'+name)

    def test_missing_anchor_images_are_reported(self):
        with TemporaryDirectory() as folder:
            errors = self.graph.problems(Path(folder))
        self.assertIn('invalid_anchor', {error.code for error in errors})
        self.assertIn('missing_refs', {error.code for error in errors})

    def anchored(self, *, second=True, moved=False, visible=None, pixels=184):
        # Measured toolbar geometry at 50% of the native @2x vector coordinates.
        first = Match('default_fill_and_stroke', .99, [43,193,14,14], .5, 'test')
        other = Match('swap_fill_and_stroke', .98, [87,153 if not moved else 133,14,14], .5, 'test')
        anchors = [[first], [other] if second else []]
        with patch.object(self.finder, 'find_all', side_effect=anchors):
            return self.finder._find_anchored(np.full((300,300), pixels, np.uint8),
                'fill_and_stroke_left', visible=visible, thr=.85, cancelled=None)

    def test_swatches_follow_two_anchors_without_reading_the_color(self):
        self.finder.search_regions = None
        for color in (0, 80, 255):
            hit = self.anchored(pixels=color)[0]
            self.assertEqual(hit.box, [44,152,36,36])
            self.assertEqual(hit.ref, 'anchored')

    def test_swatches_reject_missing_moved_or_covered_anchors(self):
        self.finder.search_regions = None
        self.assertFalse(self.anchored(second=False))
        self.assertFalse(self.anchored(moved=True))
        visible = np.ones((300,300), dtype=bool)
        visible[155:160,45:50] = False
        self.assertFalse(self.anchored(visible=visible))

    def test_swatches_respect_canvas_exclusions(self):
        self.finder.search_regions = [(0,0,30,300)]
        try:
            self.assertFalse(self.anchored())
        finally:
            self.finder.search_regions = None

    def test_native_controls_on_an_independent_illustrator_capture(self):
        fixtures = Path(__file__).parent / 'fixtures'
        scene = cv2.imread(str(fixtures/'controls_native_125_check.png'))
        truth = json.loads((fixtures/'controls_native_125.json').read_text())
        self.finder.clear_result_cache()
        self.finder.last.clear()
        self.finder.prepare_frame(cv2.cvtColor(scene, cv2.COLOR_BGR2GRAY))
        self.finder.theme = truth['theme']
        self.finder.scale_hint = truth['scale']
        self.finder.scale_confirmed = True
        expected = {**truth['boxes'], 'draw_inside': [130,656,25,24]}
        for name, box in expected.items():
            with self.subTest(control=name):
                hit = self.finder.find(scene, name)
                self.assertIsNotNone(hit)
                self.assertGreater(iou(hit.box, box), .65)
        # Change the learner's fill/stroke colors without changing toolbar chrome.
        scene[552:591,84:123] = (0,0,220)
        scene[578:593,109:146] = (220,0,0)
        for name, box in {'fill_and_stroke_left':[81,549,45,45],
                          'fill_and_stroke_right':[104,573,45,45],
                          'color_mode':[81,630,18,18], 'none_mode':[133,630,18,18]}.items():
            with self.subTest(dynamic_control=name):
                hit = self.finder.find(scene, name)
                self.assertIsNotNone(hit)
                self.assertGreater(iou(hit.box, box), .85)
