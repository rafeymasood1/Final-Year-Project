"""Fill lookup survives duplicate panes, provider redraws and custom-drawn controls."""
from types import SimpleNamespace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from dydact.guide.guide import ControlUnavailable, Guide
from dydact.uigraph.graph import UIGraph
from dydact.vision.layout import LayoutDetector
from dydact.vision.layout_uia import _scoped_probe
from dydact.vision.panel_text import find_properties_fill
from dydact.vision.ocr import TextFinder


class Elements:
    def __init__(self, values):
        self.values, self.Length = values, len(values)

    def GetElement(self, index):
        return self.values[index]


def control(name, kind, *, hidden=False, enabled=True, children=()):
    return SimpleNamespace(Name=name, ControlTypeName=kind, IsOffscreen=hidden, IsEnabled=enabled,
                           ClassName="", AutomationId="", BoundingRectangle=SimpleNamespace(left=150, top=20, right=370, bottom=350),
                           Element=SimpleNamespace(FindAll=Mock(return_value=Elements(children))))


class ScopedFillTests(unittest.TestCase):
    def probe(self, panes):
        graph = UIGraph.load()
        root = SimpleNamespace(Element=SimpleNamespace(FindAll=Mock(return_value=Elements(panes))))
        with patch("dydact.vision.layout_uia.CreateObject", return_value=Mock()), \
                patch("dydact.vision.layout_uia.auto.Control.CreateControlFromElement", side_effect=lambda value: value):
            return _scoped_probe([(1, root)], {}, graph.nodes["fill"].uia_selector, graph.control_scopes["fill"])

    def test_hidden_duplicate_properties_pane_cannot_hide_later_fill(self):
        nodes = self.probe([control("AdobePropertiesPanel", "PaneControl", hidden=True),
                            control("AdobePropertiesPanel", "PaneControl", children=[control("Fill", "ButtonControl")])])
        self.assertEqual(nodes[-1]["name"], "Fill")

    def test_empty_visible_pane_does_not_stop_searching_other_panes(self):
        nodes = self.probe([control("AdobePropertiesPanel", "PaneControl"),
                            control("AdobePropertiesPanel", "PaneControl", children=[control("Fill Color: RGB", "ComboBoxControl")])])
        self.assertEqual(nodes[-1]["name"], "Fill Color: RGB")

    def test_stale_control_during_redraw_does_not_abort_remaining_candidates(self):
        class Stale:
            @property
            def Name(self):
                raise RuntimeError("Recreated control")
        nodes = self.probe([control("AdobePropertiesPanel", "PaneControl", children=[Stale(), control("Fill", "ButtonControl")])])
        self.assertEqual(nodes[-1]["name"], "Fill")

    def test_disabled_fill_is_reported_but_not_returned_as_clickable(self):
        nodes = self.probe([control("AdobePropertiesPanel", "PaneControl", children=[control("Fill", "ButtonControl", enabled=False)])])
        graph = UIGraph.load()
        detector = LayoutDetector("illustrator", {}, profile={})
        with patch.object(detector, "_probe", return_value=nodes):
            hit, pane_visible = detector.visible_control(graph.nodes["fill"].uia_selector, np.ones((400, 400), dtype=bool),
                                                         refresh=True, scope=graph.control_scopes["fill"])
        self.assertIsNone(hit)
        self.assertTrue(pane_visible)
        self.assertTrue(detector.control_disabled)
        self.assertTrue(detector.control_scope_bounds)


class VisualFillTests(unittest.TestCase):
    def test_captured_light_properties_panel_with_no_fill_swatch(self):
        frame = cv2.imread(str(Path(__file__).parent / "fixtures/properties-open-fill-none.png"))
        self.assertIsNotNone(frame)
        visible = np.ones(frame.shape[:2], dtype=bool)
        guide = SimpleNamespace(graph=UIGraph.load(), layout_detector=SimpleNamespace(control_disabled=False),
                                _text_finder=TextFinder(), _uia_control=Mock(side_effect=AssertionError("unexpected UIA fallback")))
        panel, _ = Guide._screen_control(guide, "properties", frame, visible)
        hit, _ = Guide._screen_control(guide, "fill", frame, visible)
        self.assertEqual(panel.ref, "ocr_open")
        self.assertEqual(hit.ref, "ocr_swatch")
        self.assertTrue(0 <= hit.box[0] <= 30 and 210 <= hit.box[1] <= 250, hit.box)
        guide._uia_control.assert_not_called()

    def setUp(self):
        self.frame = np.full((400, 400, 3), 50, dtype=np.uint8)
        self.visible = np.ones((400, 400), dtype=bool)
        self.layout = SimpleNamespace(mask=self.visible.copy())
        self.rows = [("Properties", [160, 60, 85, 18]), ("Appearance", [162, 95, 80, 18]),
                     ("Fill", [228, 121, 26, 17]), ("Stroke", [228, 164, 45, 17])]
        cv2.rectangle(self.frame, (192, 118), (214, 140), (240, 240, 240), 1)
        cv2.rectangle(self.frame, (194, 120), (212, 138), (80, 130, 230), -1)

    def find(self, pane=None):
        return find_properties_fill(self.frame, self.visible, self.layout,
                                    SimpleNamespace(_recognize=lambda *args: self.rows), pane=pane)

    def test_finds_actual_swatch_beside_fill_instead_of_guessing_offset(self):
        hit = self.find()
        self.assertIsNotNone(hit)
        self.assertEqual(hit.ref, "ocr_swatch")
        self.assertTrue(190 <= hit.box[0] <= 194)
        self.assertTrue(116 <= hit.box[1] <= 120)

    def test_known_properties_pane_allows_fill_without_a_repeated_header(self):
        self.rows = [self.rows[2]]
        self.layout.mask[:] = False  # A verified pane overrides a bad canvas exclusion.
        self.assertIsNotNone(self.find([150, 20, 220, 330]))

    def test_low_contrast_border_is_detected(self):
        self.frame[:] = 50
        cv2.rectangle(self.frame, (192, 118), (214, 140), (65, 65, 65), 1)
        self.assertIsNotNone(self.find())

    def test_equal_luminance_colored_swatch_uses_color_edges(self):
        self.frame[:] = 50
        cv2.rectangle(self.frame, (192, 118), (214, 140), (200, 45, 0), -1)
        self.assertIsNotNone(self.find())

    def test_ocr_fast_path_does_not_wait_for_accessibility_or_layout(self):
        detector = SimpleNamespace(control_disabled=False, detect=Mock(side_effect=AssertionError("slow layout probe")))
        guide = SimpleNamespace(graph=UIGraph.load(), layout_detector=detector,
                                _uia_control=Mock(side_effect=AssertionError("slow UIA probe")),
                                _text_finder=SimpleNamespace(_recognize=lambda *args: self.rows))
        hit, opened = Guide._screen_control(guide, "fill", self.frame, self.visible)
        self.assertTrue(opened)
        self.assertEqual(hit.ref, "ocr_swatch")
        guide._uia_control.assert_not_called()
        detector.detect.assert_not_called()

    def test_properties_ocr_is_reused_for_fill_on_the_same_visible_panel(self):
        finder = TextFinder.__new__(TextFinder)
        rows = []
        for text, (x, y, w, h) in self.rows:
            rows.append(([[x-40, y], [x-40+w, y], [x-40+w, y+h], [x-40, y+h]], text, .95))
        finder._engine = Mock(return_value=(rows, 0.))
        guide = SimpleNamespace(graph=UIGraph.load(), layout_detector=SimpleNamespace(control_disabled=False),
                                _uia_control=Mock(side_effect=AssertionError("unexpected UIA fallback")), _text_finder=finder)
        pane, _ = Guide._screen_control(guide, "properties", self.frame, self.visible)
        hit, _ = Guide._screen_control(guide, "fill", self.frame, self.visible)
        self.assertEqual(pane.ref, "ocr_open")
        self.assertEqual(hit.ref, "ocr_swatch")
        self.assertEqual(finder._engine.call_count, 1)

    def test_isolated_fill_text_in_artwork_is_not_accepted(self):
        self.rows = [self.rows[2]]
        self.assertIsNone(self.find())

    def test_covered_swatch_is_not_accepted_even_if_its_label_is_visible(self):
        self.visible[115:144, 189:218] = False
        self.assertIsNone(self.find())

    def test_label_alone_without_a_visible_square_is_not_a_click_target(self):
        self.frame[:] = 50
        self.assertIsNone(self.find())

    def test_alternate_layout_can_place_the_swatch_to_the_right_of_fill(self):
        self.frame[:] = 50
        cv2.rectangle(self.frame, (270, 118), (292, 140), (240, 240, 240), 1)
        hit = self.find()
        self.assertIsNotNone(hit)
        self.assertTrue(268 <= hit.box[0] <= 272)

    def test_two_fill_rows_are_ambiguous(self):
        self.rows.append(("Fill", [228, 221, 26, 17]))
        cv2.rectangle(self.frame, (192, 218), (214, 240), (240, 240, 240), 1)
        self.assertIsNone(self.find())

    def test_guide_uses_visual_fallback_when_provider_omits_fill(self):
        detector = SimpleNamespace(control_disabled=False, control_scope_bounds=[[150, 20, 220, 330]],
                                   detect=Mock(return_value=self.layout))
        guide = SimpleNamespace(graph=UIGraph.load(), layout_detector=detector,
                                _uia_control=Mock(return_value=(None, True)),
                                _text_finder=SimpleNamespace(_recognize=lambda *args: self.rows))
        hit, visible = Guide._screen_control(guide, "fill", self.frame, self.visible)
        self.assertTrue(visible)
        self.assertEqual(hit.ref, "ocr_swatch")

    def test_explicitly_disabled_fill_does_not_use_visual_fallback(self):
        guide = SimpleNamespace(graph=UIGraph.load(), layout_detector=SimpleNamespace(control_disabled=True),
                                _uia_control=Mock(return_value=(None, True)))
        self.assertEqual(Guide._screen_control(guide, "fill", self.frame, self.visible), (None, True))


class FillRetryTests(unittest.TestCase):
    def test_retry_is_bounded_and_cancelled_when_the_request_changes(self):
        guide = SimpleNamespace(gen=1, target="fill", _idle=Mock(), _control_retries=0,
                                box=Mock(), _expand=Mock(), session_status=Mock(), _request_id=7)
        callbacks = []
        error = ControlUnavailable("fill", "Not ready")
        with patch("dydact.guide.guide.QTimer.singleShot", side_effect=lambda delay, callback: callbacks.append(callback)):
            Guide._on_expanded(guide, 1, 0, error, {}, 0.)
            self.assertEqual(len(callbacks), 1)
            self.assertEqual(guide._control_retries, 1)
            guide.gen = 2
            callbacks[0]()
            guide._expand.assert_not_called()
            Guide._on_expanded(guide, 2, 0, error, {}, 0.)
            self.assertEqual(len(callbacks), 1)
            guide.session_status.emit.assert_called_once_with(7, "failed")


if __name__ == "__main__":
    unittest.main()
