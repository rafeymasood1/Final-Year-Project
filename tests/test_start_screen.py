"""Context-specific startup narration, visible targets, and stale-result handling."""
import unittest
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dydact.course.model import load_lesson
from dydact.course.session import Event, Phase, SessionController
from dydact.course.start_screen import classify_start_screen
from dydact.paths import CURRICULUM
from dydact.course.document_probe import snapshot
import test_narration as fixtures


HOME = [("Welcome to Illustrator", [957, 202, 326, 43]),
        ("New file", [37, 171, 78, 29]),
        ("Common", [1076, 539, 78, 26]),
        ("1366 x 768 px", [1063, 564, 105, 25])]
UI = dict(known=True, modal_open=False, active_viewport=[0, 100, 1600, 800])
LESSON = load_lesson(CURRICULUM / "illustrator/basics/getting_started.json")


class ClassificationTests(unittest.TestCase):
    def test_dialog_closing_during_ocr_still_reads_created_document(self):
        app = Mock()
        app.DoJavaScript.return_value = json.dumps(dict(document="Untitled-1", document_count=1, paths=[]))
        with patch("dydact.course.document_probe.native_ui_state", side_effect=[dict(modal_open=True), dict(modal_open=False)]), \
                patch("dydact.course.start_screen.inspect_start_screen", return_value=dict(screen="workspace")), \
                patch("comtypes.client.GetActiveObject", return_value=app):
            state = snapshot(screen_context=True)
        self.assertEqual(state["document_count"], 1)
        self.assertNotIn("context_only", state)
        app.DoJavaScript.assert_called_once()

    def test_idle_dialog_checks_do_not_call_scripting_or_repeat_ocr(self):
        with patch("dydact.course.document_probe.native_ui_state", return_value=dict(modal_open=True)), \
                patch("dydact.course.start_screen.inspect_start_screen") as ocr, \
                patch("comtypes.client.GetActiveObject") as bind:
            state = snapshot()
        self.assertTrue(state["context_only"])
        ocr.assert_not_called()
        bind.assert_not_called()

    def test_dialog_guidance_does_not_contact_a_blocked_scripting_server(self):
        with patch("dydact.course.document_probe.native_ui_state", return_value=dict(known=True, modal_open=True)), \
                patch("dydact.course.start_screen.inspect_start_screen", return_value=dict(screen="new_document")), \
                patch("comtypes.client.GetActiveObject") as bind:
            state = snapshot(screen_context=True)
        bind.assert_not_called()
        self.assertTrue(state["context_only"])
        self.assertNotIn("document_count", state)

    def test_attached_home_layout_selects_actual_web_preset_even_with_open_documents(self):
        result = classify_start_screen(HOME, UI)
        self.assertEqual(result["screen"], "home_web")
        x, y, w, h = result["target"]
        self.assertTrue(x <= 1076 < x+w and y <= 539 < y+h)

    def test_multiplication_symbol_and_compact_dimensions_are_recognized(self):
        for size in ("1366 × 768 px", "1366x768px"):
            lines = HOME[:-1] + [(size, HOME[-1][1])]
            self.assertEqual(classify_start_screen(lines, UI)["screen"], "home_web")

    def test_wrong_or_unrelated_dimensions_never_label_preset_as_web_document(self):
        for size, bounds in (("1920 x 1080 px", HOME[-1][1]), ("1366 x 768 px", [1500, 564, 100, 25])):
            self.assertEqual(classify_start_screen(HOME[:-1]+[(size, bounds)], UI)["screen"], "home")

    def test_new_document_dialog_and_web_preset_have_distinct_actions(self):
        dialog = [("New Document", [10, 10, 100, 20]), ("Web", [300, 100, 50, 20]),
                  ("Create", [900, 700, 60, 20])]
        self.assertEqual(classify_start_screen(dialog, UI)["screen"], "new_document")
        result = classify_start_screen(dialog+HOME[-2:], UI)
        self.assertEqual(result["screen"], "new_document")
        self.assertEqual(result["target"], result["controls"]["web"])
        self.assertIsNotNone(result["controls"]["common"])

    def test_workspace_requires_native_evidence_and_no_obstructing_dialog(self):
        self.assertEqual(classify_start_screen([], UI)["screen"], "workspace")
        self.assertEqual(classify_start_screen([], {})["screen"], "unknown")
        self.assertEqual(classify_start_screen([], dict(UI, modal_open=True))["screen"], "unknown")
        self.assertEqual(classify_start_screen(HOME[:1], UI)["screen"], "unknown")


class StartupSessionTests(unittest.TestCase):
    def test_web_preset_and_create_follow_clicked_targets_with_matching_narration(self):
        c, _ = self.start()
        controls = dict(web=[300, 100, 50, 20], common=[500, 250, 120, 160], create=[900, 700, 60, 20])
        dialog = dict(screen="new_document", target=controls["web"], controls=controls)
        c.dispatch(Event("screen_context", c.state.generation, dialog))
        self.assertIn("Choose Web", c.state.step.say)
        self.assertEqual(c.state.screen_target, tuple(controls["web"]))
        commands = c.dispatch(Event("startup_clicked", c.state.generation, (320, 110)))
        self.assertEqual(c.state.screen_target, ())
        self.assertIn("screen_highlight", [cmd.kind for cmd in commands])
        c.dispatch(Event("screen_context", c.state.generation, dialog))
        self.assertIn("Select Common", c.state.step.say)
        self.assertEqual(c.state.screen_target, tuple(controls["common"]))
        c.dispatch(Event("startup_clicked", c.state.generation, (550, 290)))
        self.assertEqual(c.state.screen_variant, "create_document")
        self.assertIn("Click Create", c.state.step.say)
        self.assertEqual(c.state.screen_target, tuple(controls["create"]))
        self.assertFalse(c.state.accepted)
        c.dispatch(Event("startup_clicked", c.state.generation, (930, 710)))
        self.assertEqual(c.state.screen_target, ())
        self.assertFalse(c.state.accepted)
        c.dispatch(Event("screen_context", c.state.generation, dict(screen="workspace")))
        self.assertTrue(c.state.screen_pending)

    def test_home_preset_highlight_clears_on_preview_click_and_is_not_restored_by_old_screen(self):
        c, _ = self.start()
        home = classify_start_screen(HOME, UI)
        c.dispatch(Event("screen_context", c.state.generation, home))
        c.dispatch(Event("startup_clicked", c.state.generation, (1100, 480)))
        self.assertEqual(c.state.screen_target, ())
        self.assertFalse(c.state.speaking)
        self.assertEqual(c.dispatch(Event("screen_context", c.state.generation, home)), ())
        self.assertEqual(c.state.screen_target, ())
        self.assertFalse(c.state.accepted)

    def start(self, voice=True):
        c = SessionController()
        c.dispatch(Event("voice", data=voice))
        commands = c.dispatch(Event("start", data=(LESSON, 1)))
        return c, commands

    def screen(self, c, name):
        return c.dispatch(Event("screen_context", c.state.generation, {"screen": name}))

    def test_no_instruction_or_audio_before_screen_is_known(self):
        c, commands = self.start()
        self.assertTrue(c.state.screen_pending)
        self.assertFalse(c.state.speaking)
        self.assertNotIn("play", [command.kind for command in commands])
        self.assertEqual(self.screen(c, "unknown"), ())
        self.assertNotIn("play", [command.kind for command in c.dispatch(Event("replay"))])

    def test_home_and_workspace_select_only_their_relevant_narration(self):
        for screen in ("home_web", "home", "workspace", "new_document", "web_preset"):
            c, _ = self.start()
            commands = self.screen(c, screen)
            self.assertIn("play", [command.kind for command in commands])
            self.assertFalse(c.state.screen_pending)
            if screen == "workspace":
                self.assertIn("Control plus N", c.state.step.say)
            else:
                self.assertNotIn("Control plus N", c.state.step.say)
            self.assertNotIn("some versions", c.state.step.say)
            self.assertEqual(self.screen(c, screen), ())

    def test_dialog_change_invalidates_old_narration_without_changing_action_baseline(self):
        c, _ = self.start()
        self.screen(c, "home")
        before = c.state
        self.screen(c, "new_document")
        self.assertEqual(c.state.generation, before.generation)
        self.assertGreater(c.state.speech_request, before.speech_request)
        self.assertEqual(c.dispatch(Event("speech_ended", before.speech_request, True)), ())
        self.assertFalse(c.state.accepted)

    def test_pause_skip_and_resume_reject_stale_screen_results(self):
        c, _ = self.start()
        old = c.state.generation
        c.dispatch(Event("pause", data="app"))
        self.assertEqual(c.dispatch(Event("screen_context", old, {"screen": "home_web"})), ())
        c.dispatch(Event("resume", data="app"))
        self.assertTrue(c.state.screen_pending)
        self.assertEqual(c.dispatch(Event("screen_context", old, {"screen": "home_web"})), ())
        old = c.state.generation
        c.dispatch(Event("next"))
        self.assertEqual(c.dispatch(Event("screen_context", old, {"screen": "home_web"})), ())

    def test_muted_learner_gets_same_contextual_instruction(self):
        c, _ = self.start(False)
        self.screen(c, "home_web")
        self.assertIn("Common", c.state.step.instruction)
        self.assertFalse(c.state.speaking)
        self.assertEqual(c.state.phase, Phase.AWAITING_ACTION)


class StartupAdapterTests(unittest.TestCase):
    make_runner = fixtures.NarrationTests.make_runner

    def test_context_controls_visible_copy_audio_and_target_and_clears_on_pause(self):
        runner = self.make_runner()
        runner.activity.screen = None
        runner.guide.overlay = Mock()
        runner.guide.cap = SimpleNamespace(monitor=dict(left=0, top=0, width=1920, height=1080))
        runner.next()
        self.assertIn("Looking at Illustrator", runner.page.text.text())
        self.assertFalse(runner.speech.busy)
        token = runner._render_token
        result = classify_start_screen(HOME, UI)
        runner.activity.screen_observed.emit(token, result)
        self.assertIn("Common", runner.page.text.text())
        self.assertIn("Welcome screen", runner.speech.text)
        self.assertNotIn("Control plus N", runner.speech.text)
        runner.guide.overlay.show_box.assert_called_once()
        runner.pause_for_app()
        runner.guide.overlay.clear.assert_called()
        self.assertFalse(runner.speech.busy)
