"""Native focus handoff never activates a minimized app or interrupts another app."""
import os
import unittest
from unittest.mock import MagicMock, patch

from dydact.vision.app_state import application_state


class FocusTests(unittest.TestCase):
    def setUp(self):
        self.user, self.kernel = MagicMock(), MagicMock()
        self.target_pid = os.getpid() + 10000
        self.user.EnumWindows.side_effect = lambda callback, _: callback(101, 0)
        self.user.IsWindowVisible.return_value = True
        self.user.IsIconic.return_value = False
        self.user.GetWindow.return_value = 0
        self.user.GetWindowLongPtrW.return_value = 0
        self.user.GetForegroundWindow.return_value = 1
        self.user.GetLastActivePopup.return_value = 101
        self.user.GetWindowThreadProcessId.side_effect = self.pid
        self.kernel.OpenProcess.side_effect = lambda _, __, pid: pid
        self.kernel.QueryFullProcessImageNameW.side_effect = self.image_name
        self.patch = patch("dydact.vision.app_state.ctypes.WinDLL",
                           side_effect=lambda name, **_: self.user if name == "user32" else self.kernel)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def pid(self, hwnd, output):
        output._obj.value = self.target_pid if hwnd == 101 else os.getpid()
        return 1

    def image_name(self, handle, _, output, size):
        output.value = "illustrator.exe" if handle == self.target_pid else "dydact.exe"
        return True

    def test_explicit_handoff_from_companion_preserves_active_dialog(self):
        self.user.GetLastActivePopup.return_value = 102
        application_state(["illustrator.exe"], focus_from_companion=True)
        self.user.SetForegroundWindow.assert_called_once_with(102)

    def test_minimized_app_is_not_restored_by_lesson_control(self):
        self.user.IsIconic.return_value = True
        application_state(["illustrator.exe"], focus_from_companion=True)
        self.user.SetForegroundWindow.assert_not_called()

    def test_focus_change_during_probe_cancels_handoff(self):
        self.user.GetForegroundWindow.side_effect = [1, 2]
        application_state(["illustrator.exe"], focus_from_companion=True)
        self.user.SetForegroundWindow.assert_not_called()

    def test_passive_lifecycle_probe_never_changes_focus(self):
        application_state(["illustrator.exe"])
        self.user.SetForegroundWindow.assert_not_called()

    def test_another_foreground_process_is_left_alone(self):
        self.user.GetWindowThreadProcessId.side_effect = lambda hwnd, output: setattr(output._obj, "value", self.target_pid)
        application_state(["illustrator.exe"], focus_from_companion=True)
        self.user.SetForegroundWindow.assert_not_called()
