import copy
import json
import unittest
from pathlib import Path

from dydact.course.checks import evaluate, rule_problems
from dydact.course.model import load_lesson, problems
from dydact.paths import CURRICULUM
from dydact.uigraph.graph import UIGraph


def document(count=1):
    return dict(document="Untitled-1", document_count=1, saved=False, file_exists=False, path="",
                artboard=[0, 500, 600, 0], view=dict(zoom=1, center=[300, 250], bounds=[-30, 530, 630, -30]),
                paths=[dict(id=str(i), rectangle=True, bounds=[20+i*120, 400, 100+i*120, 300],
                            selected=i==0, fill=f"rgb:{i*50},0,0") for i in range(count)])


class CompletionRuleTests(unittest.TestCase):
    def changed(self, kind, change, *, baseline=None, expected=True, **rule):
        before = baseline or document()
        after = copy.deepcopy(before)
        change(after)
        self.assertEqual(evaluate(dict(kind=kind, **rule), before, after), expected)

    def test_new_document_requires_creation_not_merely_switching_documents(self):
        before, after = document(), document()
        after["document"] = "Untitled-2"
        self.assertFalse(evaluate(dict(kind="document_new"), before, after))
        after["document_count"] = 2
        self.assertTrue(evaluate(dict(kind="document_new"), before, after))

    def test_new_document_inventory_handles_replaced_file_but_rejects_existing_tab_switch(self):
        before, after = document(), document()
        before.update(documents=["Untitled-1", "Existing.ai"], document_count=2)
        after.update(document="Existing.ai", documents=["Untitled-1", "Existing.ai"], document_count=2)
        self.assertFalse(evaluate(dict(kind="document_new"), before, after))
        after.update(document="Untitled-2", documents=["Existing.ai", "Untitled-2"])
        self.assertTrue(evaluate(dict(kind="document_new"), before, after))

    def test_home_screen_new_file_route_requires_document_but_no_shortcut(self):
        home = dict(document=None, document_count=0, paths=[])
        rule = dict(kind="document_new", keys="ctrl+n")
        self.assertFalse(evaluate(rule, home, home, {"ctrl+n"}))
        dialog = dict(home, ui=dict(modal_open=True))
        self.assertFalse(evaluate(rule, home, dialog))
        self.assertTrue(evaluate(rule, home, document(0)))

    def test_drawing_requires_a_new_rectangle_not_a_click_or_view_change(self):
        before, after = document(), document(2)
        self.assertTrue(evaluate(dict(kind="rectangle_created"), before, after))
        after["paths"][1]["rectangle"] = False
        self.assertFalse(evaluate(dict(kind="rectangle_created"), before, after))
        self.assertFalse(evaluate(dict(kind="rectangle_created"), None, document(2)))

    def test_move_rejects_resize_and_pan(self):
        self.changed("moved", lambda s: s["paths"][0].update(bounds=[40, 400, 120, 300]))
        self.changed("moved", lambda s: s["paths"][0].update(bounds=[20, 400, 120, 300]), expected=False)
        self.changed("moved", lambda s: s["view"].update(center=[100, 100]), expected=False)

    def test_duplicate_keeps_original_in_place(self):
        before, after = document(), document(2)
        self.assertTrue(evaluate(dict(kind="duplicated"), before, after))
        after["paths"][0]["bounds"][0] += 10
        self.assertFalse(evaluate(dict(kind="duplicated"), before, after))

    def test_fill_ignores_stroke_and_default_color_changes(self):
        self.changed("fill_changed", lambda s: s["paths"][0].update(fill="rgb:20,40,60"))
        self.changed("fill_changed", lambda s: s.update(defaultFill="red"), expected=False)
        self.changed("fill_changed", lambda s: s["paths"][0].update(stroke="red"), expected=False)
        self.changed("fill_changed", lambda s: s["paths"][0].update(fill=""), expected=False)

    def test_fill_and_escape_can_be_completed_in_either_observation_order(self):
        before, after = document(), document()
        after["paths"][0]["fill"] = "blue"
        rule = dict(kind="fill_changed", keys="esc", require_keys=True)
        self.assertFalse(evaluate(rule, before, after))
        self.assertFalse(evaluate(rule, before, before, {"esc"}))
        self.assertTrue(evaluate(rule, before, after, {"esc"}))

    def test_undo_requires_restored_geometry_not_just_ctrl_z(self):
        original, moved = document(), document()
        moved["paths"][0]["bounds"] = [40, 400, 120, 300]
        self.assertFalse(evaluate(dict(kind="undo"), moved, moved, {"ctrl+z"}, original))
        self.assertTrue(evaluate(dict(kind="undo"), moved, original, set(), original))

    def test_resumed_undo_without_history_requires_shortcut_and_real_translation(self):
        moved, original = document(), document()
        moved["paths"][0]["bounds"] = [40, 400, 120, 300]
        rule = dict(kind="undo")
        self.assertFalse(evaluate(rule, moved, moved, {"ctrl+z"}))
        self.assertFalse(evaluate(rule, moved, original))
        self.assertTrue(evaluate(rule, moved, original, {"ctrl+z"}))

    def test_three_tile_checkpoint_checks_color_spacing_and_artboard(self):
        state = document(3)
        rule = dict(kind="composition", min_rectangles=3, min_colors=3, separate=True)
        self.assertTrue(evaluate(rule, None, state))
        state["paths"][1]["bounds"] = state["paths"][0]["bounds"]
        self.assertFalse(evaluate(rule, None, state))
        state = document(3)
        state["paths"][1]["fill"] = state["paths"][0]["fill"]
        self.assertFalse(evaluate(rule, None, state))
        state = document(3)
        state["paths"][1]["bounds"] = [-200, 400, -100, 300]
        self.assertFalse(evaluate(rule, None, state))

    def test_zoom_and_pan_are_document_view_checks(self):
        self.changed("zoom_in", lambda s: s["view"].update(zoom=2))
        self.changed("zoom_out", lambda s: s["view"].update(zoom=.5))
        self.changed("pan", lambda s: s["view"].update(center=[100, 100]))
        self.changed("pan", lambda s: s["paths"][0].update(bounds=[40, 400, 120, 300]), expected=False)

    def test_extra_tiny_path_does_not_invalidate_three_correct_tiles(self):
        state = document(3)
        state["paths"].append(dict(id="tiny", rectangle=True, bounds=[25, 390, 28, 387],
                                   selected=False, fill="rgb:1,2,3"))
        self.assertTrue(evaluate(dict(kind="composition", min_rectangles=3, min_colors=3, separate=True), None, state))

    def test_window_resize_is_not_a_hand_pan(self):
        before, after = document(), document()
        after["view"].update(center=[350, 250], bounds=[-30, 530, 730, -30])
        self.assertFalse(evaluate(dict(kind="pan"), before, after))

    def test_fit_checks_page_visibility_as_well_as_the_shortcut(self):
        state = document()
        self.assertTrue(evaluate(dict(kind="fit_artboard"), state, state, {"ctrl+0"}))
        state["view"]["bounds"] = [0, 100, 200, 0]
        self.assertFalse(evaluate(dict(kind="fit_artboard"), document(), state, {"ctrl+0"}))

    def test_save_requires_actual_saved_editable_file_not_ctrl_s_or_untitled(self):
        before, after = document(), document()
        self.assertFalse(evaluate(dict(kind="saved"), before, after, {"ctrl+s"}))
        after.update(saved=True)
        self.assertFalse(evaluate(dict(kind="saved"), before, after))
        after.update(path="C:/example/color-study.ai", file_exists=True, document="color-study.ai")
        self.assertTrue(evaluate(dict(kind="saved"), before, after))
        after["saved"] = False
        self.assertFalse(evaluate(dict(kind="saved"), before, after))

    def test_unrelated_document_and_truncated_snapshot_never_pass_relative_checks(self):
        before, after = document(), document(2)
        after["document"] = "Other"
        for p in after["paths"]:
            p["id"] = "other" + p["id"]
        self.assertFalse(evaluate(dict(kind="rectangle_created"), before, after))
        after = document(2)
        after["truncated"] = True
        self.assertFalse(evaluate(dict(kind="rectangle_created"), before, after))

    def test_every_shipped_practice_has_a_valid_check(self):
        graph = UIGraph.load()
        catalog = json.loads((CURRICULUM / "catalog.json").read_text())
        for module in catalog["apps"]["illustrator"]["courses"]["basics"]["modules"]:
            lesson = load_lesson(CURRICULUM / "illustrator" / module["lesson"])
            self.assertEqual(problems(lesson, graph.resolve), [])
            for step in lesson.steps:
                if step.type == "try":
                    self.assertTrue(step.completion, (module["id"], step.title))
                    self.assertEqual(rule_problems(step.completion), [])


if __name__ == "__main__":
    unittest.main()
