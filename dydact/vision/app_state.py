"""Native main-window and foreground-app state; no screenshots or accessibility."""
import ctypes
import os
from ctypes import wintypes


def classify_windows(windows, processes, foreground_process=None, companion_foreground=False):
    names = {name.casefold() for name in processes}
    main = [window for window in windows
            if window["process"].casefold() in names and window.get("visible", True)
            and not window.get("owner") and not window.get("tool_window")]
    if any(not window.get("minimized") for window in main):
        if (foreground_process is not None and not companion_foreground
                and foreground_process.casefold() not in names):
            return "background"
        return "restored"
    return "minimized" if main else "closed"


def application_state(processes, *, focus_from_companion=False):
    """Read app availability; explicit lesson clicks may hand off companion focus.

    Passive lifecycle checks never activate a window. Handoff only works while
    this process owns the foreground, and never restores a minimized app.
    """
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user.EnumWindows.restype = wintypes.BOOL
    user.IsWindowVisible.argtypes = user.IsIconic.argtypes = [wintypes.HWND]
    user.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user.GetWindow.restype = wintypes.HWND
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetForegroundWindow.restype = wintypes.HWND
    get_style = getattr(user, "GetWindowLongPtrW", user.GetWindowLongW)
    get_style.argtypes = [wintypes.HWND, ctypes.c_int]
    get_style.restype = ctypes.c_ssize_t
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                                 wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    names, windows = {}, []
    targets = {name.casefold() for name in processes}

    def process_name(pid):
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return ""
        try:
            path = ctypes.create_unicode_buffer(32768)
            length = wintypes.DWORD(len(path))
            if kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(length)):
                return os.path.basename(path.value).casefold()
            return ""
        finally:
            kernel.CloseHandle(handle)

    @callback_type
    def visit(hwnd, _):
        if not user.IsWindowVisible(hwnd) or user.GetWindow(hwnd, 4):  # GW_OWNER
            return True
        if get_style(hwnd, -20) & 0x80:  # GWL_EXSTYLE / WS_EX_TOOLWINDOW
            return True
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == os.getpid():
            return True
        if pid.value not in names:
            names[pid.value] = process_name(pid.value)
        if names[pid.value] in targets:
            windows.append(dict(hwnd=hwnd, process=names[pid.value], minimized=bool(user.IsIconic(hwnd))))
        return True

    if not user.EnumWindows(visit, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    foreground = user.GetForegroundWindow()
    if not foreground:
        return classify_windows(windows, processes)
    pid = wintypes.DWORD()
    user.GetWindowThreadProcessId(foreground, ctypes.byref(pid))
    name = names.get(pid.value)
    if name is None:
        name = process_name(pid.value)
    if focus_from_companion and pid.value == os.getpid():
        target = next((window["hwnd"] for window in windows if not window["minimized"]), None)
        if target:
            user.GetLastActivePopup.argtypes = [wintypes.HWND]
            user.GetLastActivePopup.restype = wintypes.HWND
            user.SetForegroundWindow.argtypes = [wintypes.HWND]
            user.SetForegroundWindow.restype = wintypes.BOOL
            popup = user.GetLastActivePopup(target)
            if popup and user.IsWindowVisible(popup) and not user.IsIconic(popup):
                target = popup
            # Never steal focus back if the user switched apps during enumeration.
            if user.GetForegroundWindow() == foreground:
                user.SetForegroundWindow(target)
    return classify_windows(windows, processes, name, companion_foreground=pid.value == os.getpid())
