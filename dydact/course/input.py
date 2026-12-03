"""Observe only the armed lesson shortcut; never record a stream of typed text."""
import ctypes
import time
from ctypes import wintypes

from PySide6.QtCore import QObject, Signal
from pynput import keyboard, mouse


def foreground_matches(processes, *, tool_key=False):
    from ..vision.layout_uia import process_name

    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetAncestor.restype = wintypes.HWND
    handle = user.GetForegroundWindow()
    pid = wintypes.DWORD()
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
    if process_name(pid.value) not in {p.casefold() for p in processes}:
        return False
    if tool_key:
        # Don't treat letters typed into native property/save inputs as tool choices.
        class GUIInfo(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                        *[(name, wintypes.HWND) for name in
                          ("active", "focus", "capture", "menu", "move", "caret")],
                        ("rcCaret", wintypes.RECT)]
        info = GUIInfo()
        info.cbSize = ctypes.sizeof(info)
        if not user.GetGUIThreadInfo(0, ctypes.byref(info)):
            return False
        user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        for hwnd in (handle, info.focus):
            name = ctypes.create_unicode_buffer(256)
            user.GetClassNameW(hwnd, name, 256)
            if any(word in name.value.casefold() for word in ("edit", "richedit", "#32770")):
                return False
    return True


def key_name(key):
    value = getattr(key, "name", "") or ""
    if value.startswith("ctrl"):
        return "ctrl"
    if value.startswith("alt"):
        return "alt"
    if value.startswith("shift"):
        return "shift"
    if value in ("cmd", "cmd_l", "cmd_r"):
        return "cmd"
    if value:
        return value
    char = getattr(key, "char", None)
    if char:
        # Windows reports Ctrl+letter as an ASCII control character.
        return chr(ord(char)+96) if len(char) == 1 and 1 <= ord(char) <= 26 else char.lower()
    vk = getattr(key, "vk", 0) or 0
    return chr(vk).lower() if 48 <= vk <= 90 else str(vk)


class ShortcutWatcher(QObject):
    matched = Signal(int, str)
    pointer_pressed = Signal()
    pointer_pressed_at = Signal(int, float, float)
    view_changed = Signal()
    activity_changed = Signal()

    def __init__(self, processes):
        super().__init__()
        self.processes = processes
        self._armed = (0, "")
        self._down = set()
        self._buttons_down = set()
        self.mouse_down = False
        self.serial = 0
        self.last_activity = 0.0
        self._keyboard = None
        self._mouse = None

    def start(self):
        if self._keyboard is None:
            self._buttons_down = {button for button, code in (
                (mouse.Button.left, 1), (mouse.Button.right, 2), (mouse.Button.middle, 4)
            ) if ctypes.windll.user32.GetAsyncKeyState(code) & 0x8000}
            self.mouse_down = bool(self._buttons_down)
            self._keyboard = keyboard.Listener(on_press=self._press, on_release=self._release)
            self._mouse = mouse.Listener(on_click=self._click, on_scroll=self._scroll)
            self._keyboard.start()
            self._mouse.start()

    def arm(self, token, shortcut):
        self._armed = (token, shortcut)

    def _press(self, key):
        self._touch()
        name = key_name(key)
        if name in self._down:
            return  # auto-repeat / a key held across a step boundary
        self._down.add(name)
        token, expected = self._armed
        modifiers = [m for m in ("ctrl", "alt", "shift", "cmd") if m in self._down]
        chord = "+".join([*modifiers, name])
        if "ctrl" in modifiers and name in ("0", "+", "-", "=", "add", "subtract"):
            self.view_changed.emit()
        if expected and chord == expected and foreground_matches(self.processes, tool_key=len(expected) == 1):
            self.matched.emit(token, chord)

    def _release(self, key):
        self._down.discard(key_name(key))
        self._touch()

    def _click(self, x, y, button, pressed):
        if pressed:
            self._buttons_down.add(button)
        else:
            self._buttons_down.discard(button)
        self.mouse_down = bool(self._buttons_down)
        # Hook callbacks must return immediately. Cross-process lookups here
        # can delay native mouse-down delivery and break fast canvas drags.
        self._touch()
        if pressed:
            self.pointer_pressed.emit()
            if button == mouse.Button.left:
                self.pointer_pressed_at.emit(self._armed[0], x, y)

    def _scroll(self, x, y, dx, dy):
        self._touch()
        self.view_changed.emit()

    def _touch(self):
        self.serial += 1
        self.last_activity = time.monotonic()
        self.activity_changed.emit()

    def suspend(self):
        self._armed = (0, "")

    def close(self):
        self.suspend()
        for listener in (self._keyboard, self._mouse):
            if listener:
                listener.stop()
        self._keyboard = self._mouse = None
        self._down.clear()
        self._buttons_down.clear()
        self.mouse_down = False
