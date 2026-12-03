"""Regression for the custom-drawn collapsed dock in the learner's screenshot."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import unittest

import cv2
import numpy as np

from dydact.guide.guide import Guide
from dydact.uigraph.graph import UIGraph
from dydact.vision.ocr import TextFinder
from dydact.vision.panel_text import find_panel_label


class PanelTextTests(unittest.TestCase):
    def test_screenshot_routes_to_properties_button_when_accessibility_finds_nothing(self):
        frame = cv2.imread(str(Path(__file__).parent / "fixtures" / "properties-collapsed.png"))
        self.assertIsNotNone(frame)
        visible = np.ones(frame.shape[:2], dtype=bool)
        layout = SimpleNamespace(mask=visible, canvases=[])
        detector = SimpleNamespace(detect=Mock(return_value=layout), visible_control=Mock(return_value=(None, False)))
        guide = SimpleNamespace(
            graph=UIGraph.load(), layout_detector=detector,
            _uia_control=Mock(return_value=(None, False)), _text_finder=TextFinder(),
            _finder=SimpleNamespace(result=lambda: SimpleNamespace(refs={})),
            _expanded=Mock(),
        )
        guide._screen_control = lambda *args: Guide._screen_control(guide, *args)
        Guide._route_worker(guide, frame, visible, 0, "properties", False, 1)
        _, _, route, seen, _ = guide._expanded.emit.call_args.args
        self.assertEqual([step.node for step in route.steps], ["properties"])
        hit = seen["properties"]
        self.assertEqual(hit.ref, "ocr")
        x, y, w, h = hit.box
        self.assertTrue(195 <= x <= 215 and 50 <= y <= 70, hit.box)
        self.assertTrue(w > 40 and h > 10, hit.box)

    def find_rows(self, rows, visible=None):
        visible = visible if visible is not None else np.ones((200, 300), dtype=bool)
        return find_panel_label(np.zeros((200, 300, 3), dtype=np.uint8), visible,
                                SimpleNamespace(mask=visible, canvases=[]),
                                SimpleNamespace(_recognize=lambda *args: rows),
                                "Properties", ("Properties", "Layers"))

    def test_isolated_artwork_word_is_not_a_panel(self):
        self.assertIsNone(self.find_rows([("Properties", [150, 50, 70, 20])]))

    def test_duplicate_labels_are_ambiguous(self):
        self.assertIsNone(self.find_rows([("Properties", [150, 50, 70, 20]),
                                          ("Properties", [150, 90, 70, 20]),
                                          ("Layers", [150, 130, 50, 20])]))

    def test_covered_label_is_rejected(self):
        visible = np.ones((200, 300), dtype=bool)
        visible[50:70, 150:220] = False
        self.assertIsNone(self.find_rows([("Properties", [150, 50, 70, 20]),
                                          ("Layers", [150, 100, 50, 20])], visible))

    def test_expanded_properties_header_with_controls_is_not_an_opener(self):
        match = self.find_rows([("Properties", [150, 15, 70, 20]),
                                ("Appearance", [150, 65, 80, 20]),
                                ("Fill", [150, 100, 30, 20])])
        self.assertIsNotNone(match)
        self.assertEqual(match.ref, "ocr_open")

    def test_hidden_properties_controls_do_not_prove_expansion(self):
        visible = np.ones((200, 300), dtype=bool)
        visible[60:140] = False
        match = self.find_rows([("Properties", [150, 15, 70, 20]),
                                ("Appearance", [150, 65, 80, 20]), ("Fill", [150, 100, 30, 20])], visible)
        self.assertIsNone(match)

    def test_accessible_open_pane_finishes_route_without_clicking_header(self):
        from dydact.vision.find_icon import Match
        guide = SimpleNamespace(graph=UIGraph.load(),
                                _finder=SimpleNamespace(result=lambda: SimpleNamespace(refs={})),
                                _screen_control=Mock(return_value=(Match("properties", 1., [100, 50, 250, 500], 1., "uia_open"), True)),
                                _expanded=Mock())
        frame = np.zeros((600, 500, 3), dtype=np.uint8)
        Guide._route_worker(guide, frame, np.ones(frame.shape[:2], dtype=bool), 0, "properties", False, 2)
        route = guide._expanded.emit.call_args.args[2]
        self.assertEqual(route.steps, [])

    def test_satisfied_route_never_arms_a_click(self):
        from dydact.uigraph.graph import Route
        guide = SimpleNamespace(gen=2, _idle=Mock(), target="properties", clicks=Mock(), overlay=Mock(),
                                box=Mock(), _request_id=8, session_context=Mock(), session_route_finished=Mock(), route_finished=Mock())
        Guide._on_expanded(guide, 2, 0, Route("properties", []), {}, 0.)
        guide.clicks.arm.assert_not_called()
        guide.session_context.emit.assert_called_once_with(8, "already_open")
        guide.session_route_finished.emit.assert_called_once_with(8, "properties")

    def test_expanded_accessible_pane_is_checked_before_its_toggle(self):
        guide = SimpleNamespace(graph=UIGraph.load(),
                                layout_detector=SimpleNamespace(visible_control=Mock(return_value=([100, 30, 250, 450], False))),
                                _uia_control=Mock(side_effect=AssertionError("open pane needs no toggle lookup")))
        visible = np.ones((600, 500), dtype=bool)
        hit, opened = Guide._screen_control(guide, "properties", np.zeros((600, 500, 3), dtype=np.uint8), visible)
        self.assertTrue(opened)
        self.assertEqual(hit.ref, "uia_open")


if __name__ == "__main__":
    unittest.main()
