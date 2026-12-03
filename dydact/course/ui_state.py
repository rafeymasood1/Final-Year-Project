"""Read-only native popup inventory for the bounded document-probe process.

No keyboard injection or artwork access. The before/after inventories distinguish
an existing floating panel from a picker opened during the current action.
"""
import ctypes
import os
from ctypes import wintypes


def native_ui_state(process="illustrator.exe"):
    user = ctypes.WinDLL("user32", use_last_error=True)
    context = getattr(user, "SetThreadDpiAwarenessContext", None)
    previous = None
    if context is not None:
        context.argtypes, context.restype = [ctypes.c_void_p], ctypes.c_void_p
        previous = context(ctypes.c_void_p(-4))  # Per-monitor V2, restored before returning.
    try:
        return _read_native_ui_state(process, user, physical=bool(previous))
    finally:
        if previous:
            context(previous)


def viewport_candidates(nodes):
    """Use the same verified Illustrator container/viewport relation as layout detection."""
    result = []
    for container in nodes:
        if container["class_name"] != "OWL.Document":
            continue
        x, y, w, h = container["box"]
        children = [node for node in nodes if node["class_name"] == "DroverLord - Window Class"
                    and abs(node["box"][0]-x) <= 2 and abs(node["box"][1]-y) <= 2
                    and 200 <= node["box"][2] < w and 150 <= node["box"][3] < h
                    and node["box"][2]*node["box"][3] >= .5*w*h]
        if children:
            viewport = min(children, key=lambda node: node["box"][2]*node["box"][3])
            result.append({"container": container["handle"], "box": viewport["box"]})
    return result


def _read_native_ui_state(process, user, *, physical):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user.EnumChildWindows.argtypes = [wintypes.HWND, callback_type, wintypes.LPARAM]
    user.IsWindowVisible.argtypes = user.IsWindowEnabled.argtypes = user.IsIconic.argtypes = [wintypes.HWND]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId.restype = wintypes.DWORD
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.GetForegroundWindow.restype = wintypes.HWND
    user.IsChild.argtypes = [wintypes.HWND, wintypes.HWND]
    user.IsChild.restype = wintypes.BOOL
    get_style = getattr(user, "GetWindowLongPtrW", user.GetWindowLongW)
    get_style.argtypes = [wintypes.HWND, ctypes.c_int]
    get_style.restype = ctypes.c_ssize_t
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    roots, names, threads = [], {}, set()
    popups, surfaces = set(), set()
    geometry = {}
    modal, focused = False, False
    foreground_bounds = None
    foreground = user.GetForegroundWindow()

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

    def inventory(hwnd):
        nonlocal modal, focused, foreground_bounds
        if not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
            return
        style = get_style(hwnd, -16)
        name = ctypes.create_unicode_buffer(256)
        user.GetClassNameW(hwnd, name, len(name))
        rect = wintypes.RECT()
        if not user.GetWindowRect(hwnd, ctypes.byref(rect)):
            raise ctypes.WinError(ctypes.get_last_error())
        if rect.right <= rect.left or rect.bottom <= rect.top:
            return
        if physical and hwnd == foreground:
            foreground_bounds = [rect.left, rect.top, rect.right-rect.left, rect.bottom-rect.top]
        token = f"{int(hwnd)}:{name.value}"
        if physical and name.value in ("OWL.Document", "DroverLord - Window Class"):
            geometry[int(hwnd)] = dict(handle=int(hwnd), class_name=name.value,
                                       box=[rect.left, rect.top, rect.right-rect.left, rect.bottom-rect.top])
        is_popup = bool(style & 0x80000000 and not style & 0x00C00000) or name.value in ("#32768", "#32770")
        if is_popup:
            popups.add(token)
            focused |= hwnd == foreground
        # Illustrator also hosts some custom popovers in child Drover surfaces.
        if (name.value == "DroverLord - Window Class" and rect.right-rect.left >= 40
                and rect.bottom-rect.top >= 40):
            surfaces.add(token)
        if style & 0x00C00000 and not user.IsWindowEnabled(hwnd):
            modal = True

    @callback_type
    def root(hwnd, _):
        if not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
            return True
        pid = wintypes.DWORD()
        thread = user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in names:
            names[pid.value] = process_name(pid.value)
        if names[pid.value] == process.casefold():
            roots.append(hwnd)
            threads.add(thread)
        return True

    ctypes.set_last_error(0)
    if not user.EnumWindows(root, 0):
        error = ctypes.get_last_error()
        if error:
            raise ctypes.WinError(error)
        # Headless/noninteractive desktops can expose no windows without an
        # OS error. Report unknown state instead of raising "WinError 0".
    errors = []
    @callback_type
    def child(hwnd, _):
        try:
            inventory(hwnd)
        except OSError as error:
            errors.append(str(error))
        return True

    for hwnd in roots:
        inventory(hwnd)
        user.EnumChildWindows(hwnd, child, 0)
    if errors:
        raise OSError(errors[0])

    class GUIInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                    *[(name, wintypes.HWND) for name in ("active", "focus", "capture", "menu", "move", "caret")],
                    ("rcCaret", wintypes.RECT)]
    user.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUIInfo)]
    menu_active = False
    focus = set()
    for thread in threads:
        info = GUIInfo()
        info.cbSize = ctypes.sizeof(info)
        if not user.GetGUIThreadInfo(thread, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        menu_active |= bool(info.flags & 0x1C)  # menu, system-menu or popup-menu mode
        if info.focus:
            focus.add(info.focus)
    viewports = viewport_candidates(list(geometry.values()))
    focused_views = [view for view in viewports if any(hwnd == view["container"] or user.IsChild(view["container"], hwnd) for hwnd in focus)]
    active = focused_views[0]["box"] if len(focused_views) == 1 else viewports[0]["box"] if len(viewports) == 1 else None
    return dict(known=bool(roots), popups=sorted(popups), surfaces=sorted(surfaces),
                menu_active=menu_active, focused_popup=focused, modal_open=modal,
                viewports=[view["box"] for view in viewports], active_viewport=active,
                foreground_bounds=foreground_bounds)
