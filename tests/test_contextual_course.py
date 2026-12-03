"""Course wording follows observed state and avoids hypothetical branching in narration."""
import copy
import json
import re
import unittest
from unittest.mock import patch

from dydact.course.model import load_lesson
from dydact.course.session import Event, SessionController, Snapshot
from dydact.course.start_screen import classify_start_screen
from dydact.paths import CURRICULUM
from test_course_checks import document
from test_course_ui_state import clear_ui
import test_narration as fixtures


ROOT = CURRICULUM / "illustrator/basics"


class ContextualSessionTests(unittest.TestCase):
    def start(self, filename, predicate):
        lesson = load_lesson(ROOT / filename)
        index = next(i for i, step in enumerate(lesson.steps) if predicate(step))
        c = SessionController()
        commands = c.dispatch(Event("start", data=(lesson, index)))
        return c, commands

    def sample(self, c, before, after):
        return c.dispatch(Event("snapshot", c.state.generation, Snapshot(before, after)))

    def test_properties_waits_for_detection_and_open_panel_skips_directly_to_fill(self):
        for filename in ("getting_started.json", "arrange_tiles.json"):
            c, commands = self.start(filename, lambda step: step.target == "properties")
            self.assertTrue(c.state.screen_pending)
            self.assertNotIn("play", [command.kind for command in commands])
            old = c.state.generation
            c.dispatch(Event("guidance_context", old, "already_open"))
            self.assertEqual(c.state.step.target, "fill")
            self.assertIn("already open", c.state.step.say)
            self.assertIn("Fill", c.state.step.instruction)
            self.assertEqual(c.dispatch(Event("action_verified", old, "properties")), ())

    def test_closed_properties_uses_open_instruction_only_after_route_is_ready(self):
        c, _ = self.start("getting_started.json", lambda step: step.target == "properties")
        commands = c.dispatch(Event("guidance_ready", c.state.generation))
        self.assertIn("open Properties", c.state.step.say)
        self.assertFalse(c.state.screen_pending)
        self.assertIn("play", [command.kind for command in commands])

    def test_selection_distinguishes_already_selected_and_unselected_rectangles(self):
        for selected in (False, True):
            c, _ = self.start("getting_started.json", lambda step: step.completion.get("kind") == "selected")
            state = document()
            state["paths"][0]["selected"] = selected
            self.sample(c, state, state)
            self.assertEqual("already selected" in c.state.step.say, selected)
            self.assertFalse(c.state.screen_pending)

    def test_prerequisites_distinguish_missing_file_missing_artwork_and_ready(self):
        for state, variant in ((dict(document=None, document_count=0, paths=[]), "missing_document"),
                               (document(0), "missing_artwork"), (document(3), "ready")):
            c, _ = self.start("navigate_and_save.json", lambda step: step.screen_context == "document_ready")
            self.sample(c, state, state)
            self.assertEqual(c.state.screen_variant, variant)
            self.assertFalse(c.state.screen_pending)

    def test_save_initial_instruction_uses_actual_file_state(self):
        for changes, variant in (({}, "save_new"),
                                  (dict(file_exists=True, saved=False, path="C:/color-study.ai"), "save_existing"),
                                  (dict(file_exists=True, saved=True, path="C:/color-study.ai"), "already_saved")):
            c, _ = self.start("navigate_and_save.json", lambda step: step.screen_context == "save")
            state = document(3)
            state.update(changes)
            self.sample(c, state, state)
            self.assertEqual(c.state.screen_variant, variant)
            self.assertNotRegex(c.state.step.say, r"\b[Ii]f\b")

    def test_save_dialog_narration_requires_visible_dialog_evidence(self):
        c, _ = self.start("navigate_and_save.json", lambda step: step.screen_context == "save")
        c.dispatch(Event("screen_context", c.state.generation, dict(screen="workspace")))
        self.assertTrue(c.state.screen_pending)
        for lines, expected in (([("Save on your computer", [10, 10, 100, 20])], "save_location"),
                                ([("Save As", [10, 10, 100, 20]), ("Save", [100, 100, 60, 20])], "save_dialog"),
                                ([("Illustrator Options", [10, 10, 100, 20]), ("OK", [100, 100, 60, 20])], "illustrator_options")):
            context = classify_start_screen(lines, dict(modal_open=True))
            self.assertEqual(context["screen"], expected)
            c.dispatch(Event("screen_context", c.state.generation, context))
            self.assertEqual(c.state.screen_variant, expected)
            self.assertFalse(c.state.screen_pending)

    def test_changed_fill_with_open_picker_gets_direct_closure_instruction(self):
        c, _ = self.start("getting_started.json", lambda step: step.screen_context == "fill")
        before = document()
        before["ui"] = clear_ui()
        opened = copy.deepcopy(before)
        opened["ui"]["popups"] = ["swatches"]
        self.sample(c, before, opened)
        self.assertNotIn("has changed", c.state.step.instruction)
        after = copy.deepcopy(opened)
        after["paths"][0]["fill"] = "rgb:20,80,160"
        self.sample(c, before, after)
        self.assertEqual(c.state.screen_variant, "close_picker")
        self.assertIn("Click outside", c.state.step.instruction)
        self.assertFalse(c.state.accepted)
        closed = copy.deepcopy(after)
        closed["ui"] = clear_ui()
        self.sample(c, before, closed)
        self.sample(c, before, closed)
        self.assertTrue(c.state.accepted)

    def test_shipped_normal_instructions_and_narration_do_not_delegate_if_branches(self):
        def unique(pairs):
            result = {}
            for key, value in pairs:
                self.assertNotIn(key, result, f"duplicate JSON key: {key}")
                result[key] = value
            return result
        for path in ROOT.glob("*.json"):
            data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
            for step in data["steps"]:
                for version in [step, *step.get("screen_variants", {}).values()]:
                    for key in ("say", "instruction"):
                        self.assertIsNone(re.search(r"\bif\b", version.get(key, ""), re.I), (path.name, key))


class ContextualAdapterTests(unittest.TestCase):
    make_runner = fixtures.NarrationTests.make_runner

    def test_already_open_properties_never_plays_the_open_panel_prompt(self):
        runner = self.make_runner()
        original = runner.guide.search
        def detect(target, *, request_id=0):
            if target == "properties":
                runner.guide.session_context.emit(request_id, "already_open")
            else:
                original(target, request_id=request_id)
        index = next(i for i, step in enumerate(runner.lesson.steps) if step.target == "properties")
        with patch.object(runner.guide, "search", side_effect=detect), patch.object(runner.speech, "say", wraps=runner.speech.say) as say:
            runner._move(index)
        self.assertEqual(runner.session.state.step.target, "fill")
        self.assertIn("already open", runner.speech.text)
        self.assertEqual(say.call_count, 1)
        self.assertIn("Fill", runner.page.text.text())
