"""Picker dismissal is a UI outcome, independent of receiving an Escape chord."""
import copy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from dydact.course.checks import evaluate, popup_closed
from dydact.course.ui_state import native_ui_state
from test_course_checks import document


def clear_ui():
    return dict(known=True, popups=[], surfaces=["document", "properties"],
                menu_active=False, focused_popup=False, modal_open=False)


class PopupTests(unittest.TestCase):
    def setUp(self):
        self.before = document()
        self.before["ui"] = clear_ui()
        self.after = copy.deepcopy(self.before)
        self.after["paths"][0]["fill"] = "blue"
        self.rule = dict(kind="fill_changed", keys="esc", require_popup_closed=True)

    def test_escape_and_fill_change_do_not_pass_while_picker_remains_open(self):
        self.after["ui"]["popups"] = ["picker"]
        self.assertFalse(evaluate(self.rule, self.before, self.after, {"esc"}))
        self.after["ui"] = clear_ui()
        self.assertTrue(evaluate(self.rule, self.before, self.after, {"esc"}))

    def test_custom_child_picker_also_prevents_completion(self):
        self.after["ui"]["surfaces"].append("child-picker")
        self.assertFalse(evaluate(self.rule, self.before, self.after, {"esc"}))

    def test_clicking_outside_can_satisfy_actual_closure_without_a_shortcut(self):
        self.assertTrue(evaluate(self.rule, self.before, self.after))

    def test_unknown_ui_state_cannot_prove_dismissal(self):
        for unknown in ({}, dict(known=False), dict(known=True)):
            self.after["ui"] = unknown
            self.assertFalse(evaluate(self.rule, self.before, self.after, {"esc"}))

    def test_existing_floating_panel_is_allowed_but_active_popup_is_not(self):
        self.before["ui"]["popups"] = ["floating-panel"]
        self.after["ui"]["popups"] = ["floating-panel"]
        self.assertTrue(popup_closed(self.before, self.after))
        for flag in ("menu_active", "focused_popup", "modal_open"):
            with self.subTest(flag=flag):
                self.after["ui"][flag] = True
                self.assertFalse(popup_closed(self.before, self.after))
                self.after["ui"][flag] = False

    def test_native_inventory_includes_owned_popup_and_custom_child_surfaces(self):
        user, kernel = Mock(), Mock()
        user.IsWindowVisible.return_value = True
        user.IsWindowEnabled.return_value = True
        user.IsIconic.return_value = False
        user.GetForegroundWindow.return_value = 200
        user.EnumWindows.side_effect = lambda visit, _: all(visit(hwnd, 0) for hwnd in (100, 200))
        user.EnumChildWindows.side_effect = lambda hwnd, visit, _: visit(110, 0)
        def process(hwnd, pid):
            pid._obj.value = 42
            return 77
        user.GetWindowThreadProcessId.side_effect = process
        kernel.OpenProcess.return_value = 1
        def path(handle, flags, buffer, length):
            buffer.value = "C:/Adobe/Illustrator.exe"
            return True
        kernel.QueryFullProcessImageNameW.side_effect = path
        user.GetWindowLongPtrW.side_effect = lambda hwnd, index: 0x90000000 if hwnd == 200 else 0x50C00000
        def name(hwnd, buffer, length):
            buffer.value = "DroverLord - Window Class" if hwnd == 110 else "Picker" if hwnd == 200 else "Main"
            return len(buffer.value)
        user.GetClassNameW.side_effect = name
        def bounds(hwnd, rect):
            rect._obj.left, rect._obj.top, rect._obj.right, rect._obj.bottom = 0, 0, 200, 200
            return True
        user.GetWindowRect.side_effect = bounds
        user.GetGUIThreadInfo.side_effect = lambda thread, info: True
        with patch("dydact.course.ui_state.ctypes.WinDLL", side_effect=[user, kernel]):
            state = native_ui_state()
        self.assertTrue(state["known"])
        self.assertIn("200:Picker", state["popups"])
        self.assertIn("110:DroverLord - Window Class", state["surfaces"])
        self.assertTrue(state["focused_popup"])

    def test_noninteractive_desktop_reports_unknown_instead_of_winerror_zero(self):
        user, kernel = Mock(), Mock()
        user.EnumWindows.return_value = False
        user.GetForegroundWindow.return_value = 0
        with patch("dydact.course.ui_state.ctypes.WinDLL", side_effect=[user, kernel]), \
                patch("dydact.course.ui_state.ctypes.get_last_error", return_value=0):
            state = native_ui_state()
        self.assertFalse(state["known"])
        self.assertEqual(state["viewports"], [])
        self.assertIsNone(state["active_viewport"])


if __name__ == "__main__":
    unittest.main()
