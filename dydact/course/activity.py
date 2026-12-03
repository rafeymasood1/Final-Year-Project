"""Nonblocking lesson observation: shortcuts plus bounded, read-only document probes."""
import json
import subprocess
import sys
import time
import logging
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QTimer, Signal, Qt

from ..paths import DATA, ROOT
from .checks import evaluate
from .input import ShortcutWatcher, foreground_matches
from .session import Snapshot, verify_sample
from .probe_client import ProbeClient
from ..canvas.contracts import Evidence
from ..canvas.engine import adapter_for, demonstration_for, is_mutation

log = logging.getLogger(__name__)


def probe_document(*, screen_context=False):
    result = subprocess.run(
        [sys.executable, "-m", "dydact.course.document_probe", *(["--screen-context"] if screen_context else [])],
        capture_output=True, text=True, timeout=8 if screen_context else 3, cwd=str(ROOT),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise RuntimeError("Illustrator document probe failed")
    response = json.loads(result.stdout)
    if response.get("error"):
        raise RuntimeError(response["error"])
    return response["state"]


class ActivityMonitor(QObject):
    completed = Signal(int)
    status_changed = Signal(int, str)
    observed = Signal(int, object)
    unavailable = Signal(int, str)
    invalidated = Signal(int)
    document_observed = Signal(int, object)
    interaction_started = Signal(int)
    view_changed = Signal(int)
    screen_observed = Signal(int, object)
    startup_clicked = Signal(int, object)
    _ready = Signal(int, object, str)

    def __init__(self, app_id, parent=None):
        super().__init__(parent)
        path = DATA / "layouts" / f"{app_id}.json"
        profile = json.loads(path.read_text()) if path.exists() else {}
        self.processes = profile.get("processes", [])
        self.app_id = app_id
        self.canvas = adapter_for(app_id)
        self.supported = self.canvas is not None
        self._demonstration = {}
        self.managed = False  # Course sessions own verification; diagnostics may run standalone.
        self.input = ShortcutWatcher(self.processes)
        self.input.matched.connect(self._shortcut)
        self.input.pointer_pressed.connect(self._interaction_started)
        self.input.pointer_pressed_at.connect(self._startup_clicked)
        self.input.view_changed.connect(self._view_changed)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="course-observer")
        self._client = self.canvas.make_observer() if self.canvas else None
        self._timer = QTimer(self, interval=100)
        self._timer.timeout.connect(self._poll)
        self._settled = QTimer(self, singleShot=True, interval=125)
        self._settled.setTimerType(Qt.PreciseTimer)
        self._settled.timeout.connect(self._poll)
        self.input.activity_changed.connect(self._input_changed)
        self._confirmation = QTimer(self, singleShot=True, interval=45)
        self._confirmation.setTimerType(Qt.PreciseTimer)
        self._confirmation.timeout.connect(self._poll)
        self._ready.connect(self._received)
        self._token = 0
        self._rule = {}
        self._baseline = None
        self._latest = None
        self._latest_at = 0
        self._latest_input = -1
        self._undo_target = None
        self._shortcuts = set()
        self._candidate = None
        self._pending = False
        self._closed = False
        self._last_error = ""
        self._seen_input = 0
        self._request_input = 0
        self._samples_remaining = 0
        self._watch_until = 0
        self._retry_at = 0
        self._app_paused = False
        self._screen_serial = -1
        self._dialog_seen = False

    def arm(self, rule, token, *, repeat=False, demonstration=None):
        self._settled.stop()
        self._confirmation.stop()
        self._app_paused = False
        self._screen_serial = -1
        self._dialog_seen = False
        previous_baseline = self._baseline
        self._token, self._rule = token, rule
        self._demonstration = demonstration_for(self.app_id, rule, demonstration)
        self._shortcuts = set()
        self._candidate = None
        cached_is_current = time.monotonic()-self._latest_at < 2 or self.input.serial == self._latest_input
        self._baseline = self._latest if cached_is_current else None
        if rule.get("kind") == "document_new" and self._latest is not None:
            self._baseline = self._latest
        if previous_baseline is not None and (repeat or rule.get("baseline_previous")):
            self._baseline = previous_baseline
        self.input.start()
        self.input.arm(token, rule.get("keys", ""))
        self._seen_input = self.input.serial
        self._samples_remaining = 2
        self._watch_until = time.monotonic() + 2
        self._retry_at = 0
        self._timer.start()
        if rule:
            self.status_changed.emit(token, "Watching for your action…")
        self._poll()

    def suspend(self):
        self._settled.stop()
        self._confirmation.stop()
        self._app_paused = False
        self._token += 1
        self._rule = {}
        self._timer.stop()
        self.input.close()
        self._latest = self._baseline = None
        self._candidate = None

    def pause(self):
        """Stop observing while retaining the current action's evidence/baseline."""
        self._app_paused = True
        self._settled.stop()
        self._confirmation.stop()
        self._token += 1
        self._timer.stop()
        self.input.close()
        self._candidate = None

    def resume(self, token):
        if not self._app_paused or self._closed:
            return
        self._app_paused = False
        self._token = token
        self.input.start()
        self.input.arm(token, self._rule.get("keys", ""))
        self._seen_input = self.input.serial
        self._samples_remaining = 2
        self._watch_until = time.monotonic()+8
        self._retry_at = 0
        self._timer.start()
        self._poll()

    def cancel(self):
        self._settled.stop()
        self._confirmation.stop()
        self._rule = {}
        self._demonstration = {}
        self.input.suspend()

    def refresh(self):
        if self._timer.isActive():
            self._samples_remaining = 2
            self._watch_until = time.monotonic()+2
            self._retry_at = 0
            self._poll()

    def recheck(self, token):
        """Retry with fresh replies while preserving the step's original baseline."""
        if self._closed or not self._timer.isActive() or self._app_paused:
            return
        self._token = token
        self._candidate = None
        self._screen_serial = -1
        self._last_error = ''
        self.input.arm(token, self._rule.get('keys', ''))
        self.refresh()

    def _interaction_started(self):
        if self._timer.isActive() and self._demonstration:
            self.interaction_started.emit(self._token)

    def _input_changed(self):
        # Hook threads emit a signal only. Qt coalesces the burst and checks
        # immediately after the existing input-settle gate, without a polling tick.
        if self._timer.isActive():
            self._confirmation.stop()
            self._settled.start()

    def _startup_clicked(self, token, x, y):
        if (token == self._token and self._timer.isActive() and self._rule.get("screen_context")
                and foreground_matches(self.processes)):
            self.startup_clicked.emit(self._token, (x, y))

    def _view_changed(self):
        if self._timer.isActive() and self._demonstration:
            self.view_changed.emit(self._token)

    def close(self):
        self._closed = True
        self.suspend()
        self.input.close()
        if self._client:
            self._client.close()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _poll(self):
        if self._closed or self._pending or not self._timer.isActive() or self.input.mouse_down:
            return
        now = time.monotonic()
        if self.input.serial != self._seen_input:
            self._seen_input = self.input.serial
            self._candidate = None
            self.invalidated.emit(self._token)
            self._samples_remaining = 2
            self._watch_until = now + (30 if self._rule.get("kind") == "saved" else 8)
            self._retry_at = 0
        if now - self.input.last_activity < .12 or now < self._retry_at:
            return
        # Illustrator scripts can interrupt native drags. Sample on step entry
        # and after input settles; never continuously execute scripts while idle.
        if self._samples_remaining <= 0 and now > self._watch_until:
            return
        if not foreground_matches(self.processes):
            self._candidate = None
            if self._rule:
                self.status_changed.emit(self._token, "Continue in Illustrator; detection is waiting.")
            # Warm the read-only baseline while Dydact has focus, before the
            # learner returns to Illustrator and immediately performs an action.
        if not self.supported:
            self.status_changed.emit(self._token, "Document detection is unavailable for this app.")
            return
        token = self._token
        self._request_input = self.input.serial
        self._pending = True
        inspect = bool(self._rule.get("screen_context") and self._screen_serial != self._request_input)
        self._pool.submit(self._probe, token, inspect, not self._rule)

    def _probe(self, token, inspect=False, warm=False):
        try:
            state, error = self._client.request(screen_context=inspect, warm_screen=warm), ""
        except Exception as ex:
            state, error = None, str(ex)
        if not self._closed:
            self._ready.emit(token, state, error)

    def _received(self, token, state, error):
        self._pending = False
        if token != self._token or self._closed or not self._timer.isActive():
            return
        if self.input.serial != self._request_input:
            self._candidate = None
            self.invalidated.emit(token)
            return  # input happened after the snapshot was requested
        self._samples_remaining = max(0, self._samples_remaining-1)
        if error:
            if error != self._last_error:
                log.warning("Course document detection unavailable: %s", error)
                self._last_error = error
            self._candidate = None
            self._samples_remaining = 1
            self._retry_at = time.monotonic()+2
            advice = self.canvas.probe_advice(error) if self.canvas else 'Automatic checking is unavailable for this application.'
            self.unavailable.emit(token, advice)
            self.status_changed.emit(token, advice)
            return
        self._last_error = ""
        state = dict(state)
        startup = state.pop("startup", None)
        if state.pop("context_only", False):
            if not foreground_matches(self.processes):
                self.invalidated.emit(token)
                return
            advice = self.canvas.advice(self._rule, Evidence(self._baseline, state, app_id=self.app_id))
            if advice:
                self.status_changed.emit(token, advice)
            if startup and startup.get("screen") != "unknown":
                self._screen_serial = self._request_input
                self.screen_observed.emit(token, startup)
            elif startup is None and not self._dialog_seen and self._rule.get("screen_context"):
                self._screen_serial = -1
            elif startup:
                self.status_changed.emit(token, "Bring Illustrator into view so I can guide this step.")
            # Dialogs can close/create a document after mouse delivery without
            # another input event. Continue cheap native checks until that happens.
            self._samples_remaining = 1
            self._dialog_seen = True
            self._retry_at = time.monotonic()+.25
            return  # UI-only evidence never replaces a document baseline or verifies an action.
        self._dialog_seen = False
        self._latest, self._latest_at = state, time.monotonic()
        self._latest_input = self._request_input
        if self._baseline is None:
            self._baseline = state
        if state.get("ui") or self._demonstration:
            # Geometry may be read while Dydact's own Replay control has focus;
            # it never authorizes action completion without the foreground guard.
            self.document_observed.emit(token, state)
        if not foreground_matches(self.processes):
            self._candidate = None
            self.invalidated.emit(token)
            return
        if state.get("truncated"):
            self.invalidated.emit(token)
            self.status_changed.emit(token, self.canvas.advice(self._rule, Evidence(self._baseline, state, app_id=self.app_id)))
            return
        if startup is not None and self._rule.get("screen_context"):
            if startup.get("screen") != "unknown":
                self._screen_serial = self._request_input
                # Creating the document must not trigger fresh Ctrl+N narration.
                if not evaluate(self._rule, self._baseline, state, self._shortcuts, app=self.app_id):
                    self.screen_observed.emit(token, startup)
            else:
                self._samples_remaining = max(1, self._samples_remaining)
                self._retry_at = time.monotonic()+2
                self.status_changed.emit(token, "Bring Illustrator into view so I can guide this step.")
        if not self._rule:
            self._samples_remaining = 0
            self._watch_until = 0
            return
        if startup is not None and startup.get("screen") == "unknown":
            pass  # Keep the contextual retry message rather than overwriting it.
        else:
            advice = self.canvas.advice(self._rule, Evidence(self._baseline, state, frozenset(self._shortcuts), self._undo_target, self.app_id))
            self.status_changed.emit(token, advice or "Watching for your action…")
        if self.input.mouse_down:
            self._candidate = None
            self.invalidated.emit(token)
            return
        sample = Snapshot(self._baseline, state, frozenset(self._shortcuts), self._undo_target, self.app_id)
        plausible = evaluate(self._rule, self._baseline, state, self._shortcuts, self._undo_target, app=self.app_id)
        now = time.monotonic()
        self._retry_at = now+(.04 if plausible else .30 if now-self.input.last_activity < 1.5 else .60)
        if plausible and self._rule.get('kind') != 'shortcut':
            self._confirmation.start()
        if self._rule.get("kind") == "shortcut":
            self._samples_remaining = 0
            self._watch_until = 0
        if self.managed:
            self.observed.emit(token, sample)
            return
        self._candidate, verified = verify_sample(self._rule, self._candidate, sample, app=self.app_id)
        if verified:
            self._accept()

    def _shortcut(self, token, chord):
        if (token != self._token or not self._rule or not self._timer.isActive()
                or chord != self._rule.get("keys")):
            return
        self._shortcuts.add(chord)
        if self._rule.get("kind") == "shortcut":
            if self.managed:
                self.observed.emit(token, Snapshot(self._baseline, self._latest, frozenset(self._shortcuts), self._undo_target, self.app_id))
            else:
                self._accept()
        else:
            self._poll()

    def _accept(self):
        if is_mutation(self.app_id,self._rule,Evidence(self._baseline,self._latest,frozenset(self._shortcuts),self._undo_target,self.app_id)):
            self._undo_target = self._baseline
        token = self._token
        self._rule = {}
        self.input.suspend()
        self.completed.emit(token)

    def accept_result(self):
        """Commit observation history after the session accepted the result."""
        if is_mutation(self.app_id,self._rule,Evidence(self._baseline,self._latest,frozenset(self._shortcuts),self._undo_target,self.app_id)):
            self._undo_target = self._baseline
        self.cancel()
