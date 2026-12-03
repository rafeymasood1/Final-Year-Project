"""Read-only snapshot of an already-running Illustrator, called in a bounded child process."""
import json
from pathlib import Path
from .ui_state import native_ui_state

SCRIPT = Path(__file__).with_name("snapshot.jsx")


class ObserverSession:
    def __init__(self):
        self.app = None
        self.script = SCRIPT.read_text(encoding="utf-8")
        self._finder = None

    @property
    def finder(self):
        if self._finder is None:
            from ..vision.ocr import TextFinder
            self._finder = TextFinder()
        return self._finder


def snapshot(*, screen_context=False, session=None, warm_screen=False):
    if warm_screen and session is not None:
        session.finder
    try:
        ui = native_ui_state()
    except OSError:
        ui = {"known": False}
    startup = None
    if screen_context:
        from .start_screen import inspect_start_screen
        try:
            startup = inspect_start_screen(ui, finder=session.finder) if session is not None else inspect_start_screen(ui)
        except Exception:
            startup = {"screen": "unknown"}
        # OCR runs asynchronously with Illustrator. Re-read native state after
        # recognition so a just-closed dialog cannot suppress document probing.
        try:
            ui = native_ui_state()
        except OSError:
            ui = {"known": False}
        if ui.get("modal_open") or startup.get("screen") in ("new_document", "web_preset", "save_dialog", "save_location", "illustrator_options"):
            # A modal New Document window can block Illustrator's scripting
            # server. Observe its visible controls without calling that server.
            return {"context_only": True, "startup": startup, "ui": ui}
    elif ui.get("modal_open"):
        return {"context_only": True, "ui": ui}
    from comtypes import COMError
    from comtypes.client import CreateObject, GetActiveObject

    try:
        app = session.app if session is not None and session.app is not None else GetActiveObject("Illustrator.Application", dynamic=True)
    except (OSError, COMError):
        # Some Illustrator builds expose the singleton automation server without
        # registering it in the Running Object Table. Only bind when the app
        # already has a visible native window; never launch it from the monitor.
        from ..vision.layout_uia import app_windows
        if not app_windows(["illustrator.exe"]):
            raise RuntimeError("Bring Illustrator into view to enable document detection")
        app = CreateObject("Illustrator.Application", dynamic=True)
    if session is not None:
        session.app = app
    try:
        result = app.DoJavaScript(session.script if session is not None else SCRIPT.read_text(encoding="utf-8"), (), 1)
    except Exception:
        if session is not None:
            session.app = None
        raise
    state = json.loads(str(result))
    if not isinstance(state, dict) or "document_count" not in state:
        raise ValueError("Illustrator returned an invalid document snapshot")
    state["ui"] = ui
    if startup is not None:
        state["startup"] = startup
    return state


def serve(source, destination):
    """One COM apartment and OCR engine per worker; stdout is only JSON lines."""
    import sys
    from contextlib import redirect_stdout
    session = ObserverSession()
    for line in source:
        request = {}
        try:
            payload = json.loads(line)
            if not isinstance(payload, dict):
                raise ValueError("Observer request must be an object")
            request = payload
            with redirect_stdout(sys.stderr):
                state = snapshot(screen_context=bool(request.get("screen_context")), session=session,
                                 warm_screen=bool(request.get("warm_screen")))
            response = {"request": request.get("request"), "state": state}
        except Exception as error:
            response = {"request": request.get("request"), "error": str(error)}
        destination.write(json.dumps(response)+"\n")
        destination.flush()


if __name__ == "__main__":
    import sys
    from contextlib import redirect_stdout
    if "--serve" in sys.argv:
        serve(sys.stdin, sys.stdout)
        raise SystemExit(0)
    try:
        with redirect_stdout(sys.stderr):
            state = snapshot(screen_context="--screen-context" in sys.argv)
        print(json.dumps({"state": state}))
    except Exception as ex:
        print(json.dumps({"error": str(ex)}))
