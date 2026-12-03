import copy
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from pynput.keyboard import Key, KeyCode

from dydact.course.activity import ActivityMonitor
from dydact.course.input import ShortcutWatcher
from test_course_checks import document

APP = QApplication.instance() or QApplication([])


class FakeInput:
    mouse_down = False
    serial = 0
    last_activity = 0.0

    def start(self):
        pass

    def arm(self, token, shortcut):
        self.armed = (token, shortcut)

    def suspend(self):
        self.armed = None

    def close(self):
        self.suspend()


class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.monitor = ActivityMonitor("illustrator")
        self.monitor.input = FakeInput()
        self.addCleanup(self.monitor.close)
        polling = patch.object(self.monitor, "_poll")
        polling.start()
        self.addCleanup(polling.stop)
        foreground = patch("dydact.course.activity.foreground_matches", return_value=True)
        self.foreground = foreground.start()
        self.addCleanup(foreground.stop)
        self.completed = []
        self.monitor.completed.connect(self.completed.append)
        self.monitor._latest, self.monitor._latest_at = document(), time.monotonic()

    def sample(self, state, token=10, error=""):
        self.monitor._received(token, copy.deepcopy(state), error)

    def test_requires_stable_result_after_mouse_release_and_emits_once(self):
        self.monitor.arm(dict(kind="rectangle_created"), 10)
        after = document(2)
        self.monitor.input.mouse_down = True
        self.sample(after)
        self.sample(after)
        self.assertEqual(self.completed, [])
        self.monitor.input.mouse_down = False
        self.sample(after)
        self.assertEqual(self.completed, [])
        self.sample(after)
        self.sample(after)
        self.assertEqual(self.completed, [10])

    def test_first_document_from_home_advances_after_creation_without_shortcut(self):
        home = dict(document=None, document_count=0, paths=[])
        self.monitor._latest = home
        self.monitor.arm(dict(kind="document_new", keys="ctrl+n"), 10)
        self.sample(home)
        self.sample(dict(home, ui=dict(modal_open=True)))
        self.assertEqual(self.completed, [])
        self.sample(document(0))
        self.assertEqual(self.completed, [])
        self.sample(document(0))
        self.assertEqual(self.completed, [10])
        self.assertEqual(self.monitor._shortcuts, set())

    def test_ctrl_n_does_not_discard_the_pre_dialog_document_baseline(self):
        self.monitor._latest = dict(document=None, document_count=0, paths=[])
        self.monitor._latest_at = time.monotonic()-20
        self.monitor._latest_input = self.monitor.input.serial
        self.monitor.input.serial += 4  # Ctrl+N was pressed after the cached baseline.
        self.monitor._request_input = self.monitor.input.serial
        self.monitor.arm(dict(kind="document_new", screen_context="new_document"), 10)
        self.assertEqual(self.monitor._baseline["document_count"], 0)
        self.sample(dict(context_only=True, startup=dict(screen="new_document")))
        with patch.object(self.monitor._pool, "submit") as submit, \
                patch("dydact.course.activity.time.monotonic", return_value=self.monitor._retry_at+.1):
            ActivityMonitor._poll(self.monitor)
            submit.assert_called_once()
        self.sample(document(0))
        self.sample(document(0))
        self.assertEqual(self.completed, [10])

    def test_startup_context_is_emitted_once_per_sample_without_polluting_verification(self):
        self.monitor._latest = dict(document=None, document_count=0, paths=[])
        self.monitor.managed = True
        screens, samples = [], []
        self.monitor.screen_observed.connect(lambda token, screen: screens.append(screen))
        self.monitor.observed.connect(lambda token, sample: samples.append(sample))
        self.monitor.arm(dict(kind="document_new", screen_context="new_document"), 10)
        home = dict(document=None, document_count=0, paths=[], startup=dict(screen="home_web", target=[10, 10, 20, 20]))
        self.sample(home)
        self.assertEqual(screens, [home["startup"]])
        self.assertNotIn("startup", samples[0].current)
        self.assertNotIn("startup", self.monitor._baseline)
        self.assertEqual(self.monitor._screen_serial, self.monitor.input.serial)
        after = document(0)
        after["startup"] = dict(screen="workspace")
        self.sample(after)
        self.assertEqual(len(screens), 1)  # No Ctrl+N prompt after successful creation.

    def test_context_from_another_app_or_old_step_is_not_admitted(self):
        self.monitor.managed = True
        screens = []
        self.monitor.screen_observed.connect(lambda token, screen: screens.append(screen))
        self.monitor.arm(dict(kind="document_new", screen_context="new_document"), 10)
        state = dict(document(), startup=dict(screen="home_web"))
        self.sample(state, token=9)
        self.foreground.return_value = False
        self.sample(state)
        self.assertEqual(screens, [])

    def test_preset_click_retains_its_original_generation_and_ignores_other_apps(self):
        clicks = []
        self.monitor.startup_clicked.connect(lambda token, point: clicks.append((token, point)))
        self.monitor.arm(dict(kind="document_new", screen_context="new_document"), 10)
        self.monitor._startup_clicked(9, 100, 100)
        self.foreground.return_value = False
        self.monitor._startup_clicked(10, 100, 100)
        self.assertEqual(clicks, [])
        self.foreground.return_value = True
        self.monitor._startup_clicked(10, 100, 100)
        self.assertEqual(clicks, [(10, (100, 100))])

    def test_dialog_observation_preserves_baseline_and_waits_for_input_before_probing_again(self):
        home = dict(document=None, document_count=0, paths=[])
        self.monitor._latest = home
        screens = []
        self.monitor.screen_observed.connect(lambda token, screen: screens.append(screen))
        self.monitor.arm(dict(kind="document_new", screen_context="new_document"), 10)
        self.sample(dict(context_only=True, startup=dict(screen="new_document")))
        self.assertEqual(screens, [dict(screen="new_document")])
        self.assertEqual(self.monitor._baseline, home)
        self.assertEqual(self.monitor._latest, home)
        self.assertEqual(self.completed, [])
        with patch.object(self.monitor._pool, "submit") as submit:
            ActivityMonitor._poll(self.monitor)
            submit.assert_not_called()
        self.sample(document(0))
        self.sample(document(0))
        self.assertEqual(self.completed, [10])

    def test_stale_probe_shortcuts_and_suspended_monitor_cannot_complete(self):
        self.monitor.arm(dict(kind="shortcut", keys="v"), 10)
        self.monitor._shortcut(9, "v")
        self.monitor._shortcut(10, "m")
        self.assertEqual(self.completed, [])
        self.monitor.suspend()
        self.monitor._shortcut(10, "v")
        self.sample(document(2))
        self.assertEqual(self.completed, [])

    def test_failure_retries_without_accepting_then_recovers(self):
        self.monitor.arm(dict(kind="rectangle_created"), 10)
        with self.assertLogs("dydact.course.activity", level="WARNING"):
            self.sample(None, error="Provider unavailable")
        self.assertEqual(self.completed, [])
        self.sample(document(2))
        self.sample(document(2))
        self.assertEqual(self.completed, [10])

    def test_background_state_never_advances(self):
        self.monitor.arm(dict(kind="rectangle_created"), 10)
        self.foreground.return_value = False
        self.sample(document(2))
        self.sample(document(2))
        self.assertEqual(self.completed, [])

    def test_app_pause_preserves_fill_baseline_and_shortcut_evidence(self):
        self.monitor.arm(dict(kind="fill_changed", keys="esc", require_keys=True), 10)
        self.monitor._shortcut(10, "esc")
        baseline = self.monitor._baseline
        self.monitor.pause()
        self.assertIs(self.monitor._baseline, baseline)
        self.assertFalse(self.monitor._timer.isActive())
        after = document()
        after["paths"][0]["fill"] = "new-color"
        self.sample(after)
        self.assertEqual(self.completed, [])
        self.monitor.resume(11)
        self.sample(after, token=11)
        self.sample(after, token=11)
        self.assertEqual(self.completed, [11])

    def test_manual_stop_during_app_pause_cancels_automatic_resume(self):
        self.monitor.arm(dict(kind="rectangle_created"), 10)
        self.monitor.pause()
        self.monitor.suspend()
        self.monitor.resume(11)
        self.assertFalse(self.monitor._timer.isActive())
        self.assertIsNone(self.monitor._baseline)

    def test_repeat_keeps_original_action_baseline_but_discards_shortcut_and_stability(self):
        self.monitor.arm(dict(kind="fill_changed", keys="esc", baseline_previous=True), 10)
        baseline = self.monitor._baseline
        self.monitor._shortcuts.add("esc")
        self.monitor._candidate = "old-sample"
        self.monitor.pause()
        self.monitor.arm(dict(kind="fill_changed", keys="esc", baseline_previous=True), 11, repeat=True)
        self.assertIs(self.monitor._baseline, baseline)
        self.assertEqual(self.monitor._shortcuts, set())
        self.assertIsNone(self.monitor._candidate)

    def test_preserves_pre_tool_baseline_for_a_quick_draw(self):
        self.monitor.arm(dict(kind="shortcut", keys="m"), 9)
        self.sample(document(2), token=9)
        self.monitor.arm(dict(kind="rectangle_created", baseline_previous=True), 10)
        self.sample(document(2))
        self.sample(document(2))
        self.assertEqual(self.completed, [10])

    def test_undo_uses_the_snapshot_before_the_accepted_move(self):
        self.monitor.arm(dict(kind="moved"), 10)
        moved = document()
        moved["paths"][0]["bounds"] = [40, 400, 120, 300]
        self.sample(moved)
        self.sample(moved)
        self.monitor.arm(dict(kind="undo", keys="ctrl+z"), 11)
        self.sample(document(), token=11)
        self.sample(document(), token=11)
        self.assertEqual(self.completed, [10, 11])

    def test_idle_observer_does_not_keep_running_scripts_and_drag_defers_probes(self):
        self.monitor.arm(dict(kind="pan"), 10)
        self.monitor._samples_remaining = 0
        self.monitor._watch_until = 0
        with patch.object(self.monitor._pool, "submit") as submit:
            ActivityMonitor._poll(self.monitor)
            submit.assert_not_called()
            self.monitor.input.serial += 1
            self.monitor.input.mouse_down = True
            ActivityMonitor._poll(self.monitor)
            submit.assert_not_called()
            self.monitor.input.mouse_down = False
            self.monitor.input.last_activity = time.monotonic()
            ActivityMonitor._poll(self.monitor)
            submit.assert_not_called()

    def test_input_during_inflight_snapshot_invalidates_that_result(self):
        self.monitor.arm(dict(kind="rectangle_created"), 10)
        self.monitor.input.serial += 1
        self.sample(document(2))
        self.sample(document(2))
        self.assertEqual(self.completed, [])

    def test_narration_delay_preserves_unchanged_cached_baseline_for_the_next_action(self):
        self.monitor._latest_at = time.monotonic()-10
        self.monitor._latest_input = self.monitor.input.serial
        self.monitor.arm(dict(kind="moved"), 10)
        moved = document()
        moved["paths"][0]["bounds"] = [40, 400, 120, 300]
        self.sample(moved)
        self.sample(moved)
        self.assertEqual(self.completed, [10])

    def test_managed_observer_emits_raw_samples_and_waits_for_session_acceptance(self):
        samples = []
        self.monitor.managed = True
        self.monitor.observed.connect(lambda token, sample: samples.append((token, sample)))
        self.monitor.arm(dict(kind="rectangle_created"), 10)
        self.sample(document(2))
        self.sample(document(2))
        self.assertEqual(len(samples), 2)
        self.assertEqual(self.completed, [])
        self.assertTrue(self.monitor._rule)
        self.monitor.accept_result()
        self.assertEqual(self.monitor._rule, {})
        self.assertIsNotNone(self.monitor._undo_target)

    def test_geometry_can_update_with_companion_focus_without_verifying_an_action(self):
        observed = []
        self.monitor.document_observed.connect(lambda token, state: observed.append((token, state)))
        self.monitor.arm(dict(kind="rectangle_created"), 10)
        self.foreground.return_value = False
        self.sample(document(2))
        self.assertEqual(len(observed), 1)
        self.assertEqual(self.completed, [])

    def test_pointer_press_stops_only_the_active_rectangle_demonstration(self):
        events = []
        self.monitor.interaction_started.connect(events.append)
        self.monitor.arm(dict(kind="rectangle_created"), 10)
        self.monitor._interaction_started()
        self.assertEqual(events, [10])
        self.monitor.pause()
        self.monitor._interaction_started()
        self.assertEqual(events, [10])

    def test_managed_observer_breaks_stability_when_input_changes_during_probe(self):
        invalidations = []
        self.monitor.managed = True
        self.monitor.invalidated.connect(invalidations.append)
        self.monitor.arm(dict(kind="rectangle_created"), 10)
        self.monitor.input.serial += 1
        self.sample(document(2))
        self.assertEqual(invalidations, [10])


class ShortcutTests(unittest.TestCase):
    def setUp(self):
        self.watcher = ShortcutWatcher(["illustrator.exe"])
        self.addCleanup(self.watcher.close)
        self.events = []
        self.watcher.matched.connect(lambda *event: self.events.append(event))

    def test_ctrl_letter_control_codes_are_normalized_and_repeat_is_ignored(self):
        self.watcher.arm(5, "ctrl+z")
        with patch("dydact.course.input.foreground_matches", return_value=True):
            self.watcher._press(Key.ctrl_l)
            self.watcher._press(KeyCode.from_char("\x1a"))
            self.watcher._press(KeyCode.from_char("\x1a"))
        self.assertEqual(self.events, [(5, "ctrl+z")])

    def test_other_apps_and_native_text_fields_do_not_match_tool_keys(self):
        self.watcher.arm(5, "v")
        with patch("dydact.course.input.foreground_matches", return_value=False) as foreground:
            self.watcher._press(KeyCode.from_char("v"))
            foreground.assert_any_call(["illustrator.exe"], tool_key=True)
        self.assertEqual(self.events, [])

    def test_held_key_does_not_complete_the_next_step_and_suspending_disarms(self):
        with patch("dydact.course.input.foreground_matches", return_value=True):
            self.watcher.arm(5, "v")
            self.watcher._press(KeyCode.from_char("v"))
            self.watcher.arm(6, "v")
            self.watcher._press(KeyCode.from_char("v"))
            self.watcher._release(KeyCode.from_char("v"))
            self.watcher.suspend()
            self.watcher._press(KeyCode.from_char("v"))
        self.assertEqual(self.events, [(5, "v")])


if __name__ == "__main__":
    unittest.main()
