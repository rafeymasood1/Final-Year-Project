"""Fresh UIA reads in a reusable worker, terminated on timeout so search cannot hang."""

import ctypes
import json
import logging
import os
import sys
from collections import deque
from ctypes import wintypes
from re import IGNORECASE, fullmatch

import uiautomation as auto
from comtypes.client import CreateObject

log = logging.getLogger(__name__)


def process_name(pid):
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buf))
        if kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        kernel.CloseHandle(handle)


def app_windows(processes):
    """Filter cheap native window handles BEFORE contacting any accessibility provider."""
    names = {p.casefold() for p in processes}
    user = ctypes.windll.user32
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.IsIconic.argtypes = [wintypes.HWND]
    user.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    handles, cache = [], {}

    @callback_type
    def visit(hwnd, _):
        if not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
            return True
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in cache:
            cache[pid.value] = process_name(pid.value)
        if cache[pid.value] in names:
            handles.append(hwnd)
        return True

    user.EnumWindows(visit, 0)
    return handles


def native_children(handles, monitor):
    """Inventory real child-window bounds; class selectors must be verified per app."""
    user = ctypes.windll.user32
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumChildWindows.argtypes = [wintypes.HWND, callback_type, wintypes.LPARAM]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    nodes = []

    @callback_type
    def visit(hwnd, _):
        if not user.IsWindowVisible(hwnd):
            return True
        rect = wintypes.RECT()
        if not user.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        if rect.right <= rect.left or rect.bottom <= rect.top:
            return True
        name = ctypes.create_unicode_buffer(512)
        user.GetClassNameW(hwnd, name, len(name))
        nodes.append(
            {
                "name": "",
                "control_type": "NativeWindow",
                "class_name": name.value,
                "automation_id": "",
                "source": "win32",
                "box": [
                    rect.left - monitor.get("left", 0),
                    rect.top - monitor.get("top", 0),
                    rect.right - rect.left,
                    rect.bottom - rect.top,
                ],
                "floating": False,
            }
        )
        return len(nodes) < 1000

    for hwnd in handles:
        user.EnumChildWindows(hwnd, visit, 0)
    return nodes


def _matches(node, selector):
    return all(
        fullmatch(value, node.get(key, ""), IGNORECASE)
        for key, value in selector.items()
    )


def _control_node(control, monitor, *, floating=False):
    if control.IsOffscreen:
        return None
    r = control.BoundingRectangle
    if r.right <= r.left or r.bottom <= r.top:
        return None
    return {
        "name": control.Name or "",
        "control_type": control.ControlTypeName,
        "class_name": control.ClassName or "",
        "automation_id": control.AutomationId or "",
        "box": [
            r.left - monitor.get("left", 0),
            r.top - monitor.get("top", 0),
            r.right - r.left,
            r.bottom - r.top,
        ],
        "floating": floating,
    }


def _scoped_probe(roots, monitor, selector, scope):
    # Find the panel by its exact provider name, then filter by control type
    # within that panel before reading names and bounds across the UIA boundary.
    from comtypes.gen.UIAutomationClient import CUIAutomation, IUIAutomation

    client = CreateObject(CUIAutomation, interface=IUIAutomation)
    descendants = 4  # TreeScope_Descendants
    pane_name = client.CreatePropertyCondition(
        auto.PropertyId.NameProperty, scope["name"]
    )
    kinds = [client.CreatePropertyCondition(auto.PropertyId.ControlTypeProperty, value)
             for value, name in auto.ControlTypeNames.items()
             if fullmatch(selector["control_type"], name, IGNORECASE)]
    if not kinds:
        return []
    kind = kinds[0]
    for other in kinds[1:]:
        kind = client.CreateOrCondition(kind, other)
    visible_scopes = []
    disabled = []
    for _, root in roots:
        panes = root.Element.FindAll(descendants, pane_name)
        for j in range(panes.Length):
            try:
                pane = auto.Control.CreateControlFromElement(panes.GetElement(j))
                scope_node = _control_node(pane, monitor) if pane else None
                if scope_node is None or not _matches(scope_node, scope):
                    continue
                visible_scopes.append(scope_node)
                candidates = pane.Element.FindAll(descendants, kind)
            except Exception:
                log.debug("Properties pane changed during lookup", exc_info=True)
                continue
            for i in range(candidates.Length):
                try:
                    control = auto.Control.CreateControlFromElement(candidates.GetElement(i))
                    if not fullmatch(selector["name"], control.Name or "", IGNORECASE):
                        continue
                    node = _control_node(control, monitor)
                    if node and _matches(node, selector):
                        if control.IsEnabled:
                            return [scope_node, node]
                        disabled.append({**node, "enabled": False})
                except Exception:
                    log.debug("Properties control changed during lookup", exc_info=True)
    # Hidden/stale duplicates must not prevent searching a later visible pane.
    return visible_scopes + disabled


def _targeted_probe(roots, monitor, selector):
    """Ask the provider for matching control types across the whole app tree.

    The layout inventory's 600-node/depth limit can miss tabs in the right
    dock. Target lookup must not interpret that truncated inventory as absence.
    """
    from comtypes.gen.UIAutomationClient import CUIAutomation, IUIAutomation

    client = CreateObject(CUIAutomation, interface=IUIAutomation)
    kinds = [client.CreatePropertyCondition(auto.PropertyId.ControlTypeProperty, value)
             for value, name in auto.ControlTypeNames.items()
             if fullmatch(selector["control_type"], name, IGNORECASE)]
    if not kinds:
        return []
    condition = kinds[0]
    for kind in kinds[1:]:
        condition = client.CreateOrCondition(condition, kind)
    for _, root in roots:
        candidates = root.Element.FindAll(4, condition)  # TreeScope_Descendants
        for i in range(candidates.Length):
            control = auto.Control.CreateControlFromElement(candidates.GetElement(i))
            if not fullmatch(selector.get("name", ".*"), control.Name or "", IGNORECASE):
                continue
            node = _control_node(control, monitor)
            if node and _matches(node, selector) and control.IsEnabled:
                return [node]
    return []


def probe(processes, monitor, selector=None, scope=None):
    handles = app_windows(processes)
    native = [] if selector else native_children(handles, monitor)
    nodes, roots = [], []
    with auto.UIAutomationInitializerInThread():
        for hwnd in handles:
            control = auto.ControlFromHandle(hwnd)
            if control is not None and not control.IsOffscreen:
                r = control.BoundingRectangle
                roots.append(
                    (max(0, r.right - r.left) * max(0, r.bottom - r.top), control)
                )
        roots.sort(key=lambda pair: pair[0], reverse=True)
        if selector and scope:
            return _scoped_probe(roots, monitor, selector, scope)
        if selector and selector.get("control_type"):
            return _targeted_probe(roots, monitor, selector)
        pending = deque((control, 0, i > 0) for i, (_, control) in enumerate(roots))
        while pending and len(nodes) < 600:
            control, depth, floating = pending.popleft()
            try:
                node = _control_node(control, monitor, floating=floating and depth == 0)
                if node is None:
                    continue
                if selector and _matches(node, selector) and control.IsEnabled:
                    return [node]
                nodes.append(node)
                if depth < 12:
                    pending.extend(
                        (child, depth + 1, False) for child in control.GetChildren()
                    )
            except Exception:
                log.debug("probe failed; using existing fallback", exc_info=True)
                continue
    return [] if selector else nodes + native


def serve(source, destination):
    """Keep imports warm, but reacquire windows and controls for every request."""
    from contextlib import redirect_stdout
    for line in source:
        args = {}
        try:
            payload = json.loads(line)
            if not isinstance(payload, dict):
                raise ValueError('Accessibility request must be an object')
            args = payload
            with redirect_stdout(sys.stderr):
                state = [] if args.get('warm') else probe(args['processes'], args['monitor'],
                                                         args.get('selector'), args.get('scope'))
            result = {'request': args['request'], 'state': state}
        except Exception as error:
            result = {'request': args.get('request'), 'error': str(error)}
        destination.write(json.dumps(result)+'\n')
        destination.flush()


if __name__ == "__main__" and '--serve' in sys.argv:
    # Keep one apartment alive for uiautomation's thread-local client. Each
    # probe still reacquires windows/controls, but its nested initializer cannot
    # tear down the reusable client's COM apartment between requests.
    with auto.UIAutomationInitializerInThread():
        serve(sys.stdin, sys.stdout)
elif __name__ == "__main__":
    args = json.load(sys.stdin)
    print(
        json.dumps(
            probe(
                args["processes"],
                args["monitor"],
                args.get("selector"),
                args.get("scope"),
            )
        )
    )
