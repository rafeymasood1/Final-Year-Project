"""Panel targets must search beyond the bounded layout inventory."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from dydact.uigraph.graph import UIGraph
from dydact.vision.layout_uia import _targeted_probe


class PanelTargetTests(unittest.TestCase):
    def test_properties_uses_visible_tab_before_window_menu(self):
        graph = UIGraph.load()
        route = graph.route("properties", lambda name: name == "properties")
        self.assertEqual([step.node for step in route.steps], ["properties"])
        route = graph.route("properties", lambda name: False)
        self.assertEqual([step.node for step in route.steps], ["menu.window.properties"])

    def test_targeted_probe_finds_tab_without_walking_layout_inventory(self):
        graph = UIGraph.load()
        selector = graph.nodes["properties"].uia_selector
        controls = [
            SimpleNamespace(Name="Properties", ControlTypeName="ButtonControl",
                            IsOffscreen=True, IsEnabled=True),
            SimpleNamespace(Name="Properties", ControlTypeName="TabItemControl",
                            IsOffscreen=False, IsEnabled=True, ClassName="", AutomationId="",
                            BoundingRectangle=SimpleNamespace(left=1100, top=90, right=1190, bottom=120)),
        ]

        class Candidates:
            Length = len(controls)

            def GetElement(self, index):
                return controls[index]

        class Element:
            def FindAll(self, scope, condition):
                self.scope = scope
                return Candidates()

        element = Element()
        # Provider lookup returns descendants directly, even when an inventory
        # walk would spend all 600 nodes on other UI before reaching the dock.
        root = SimpleNamespace(Element=element)
        with patch("dydact.vision.layout_uia.auto.Control.CreateControlFromElement", side_effect=lambda value: value):
            nodes = _targeted_probe([(1, root)], {"left": 100, "top": 0}, selector)
        self.assertEqual(element.scope, 4)
        self.assertEqual(nodes[0]["box"], [1000, 90, 90, 30])
        self.assertEqual(nodes[0]["control_type"], "TabItemControl")


if __name__ == "__main__":
    unittest.main()
