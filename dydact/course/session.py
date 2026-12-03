"""Pure lesson session: events in, immutable state and commands out.

No clocks, Qt, workers, filesystem or application APIs belong here. Request IDs
are allocated here and must travel with asynchronous replies, never be inferred
from whichever step happens to be displayed when a reply arrives.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
import json

from .checks import evaluate
from .model import Lesson
from ..canvas.contracts import Evidence, Status
from ..canvas.engine import verify as verify_canvas, demonstration_for


class Phase(str, Enum):
    IDLE = "idle"
    NARRATING = "narrating"
    AWAITING_ACTION = "awaiting_action"
    VERIFYING = "verifying"
    STEP_COMPLETE = "step_complete"
    PAUSED = "paused"
    REPLANNING = "replanning"
    RECOVERING = "recovering"
    LESSON_COMPLETE = "lesson_complete"


@dataclass(frozen=True)
class Snapshot:
    baseline: dict | None
    current: dict | None
    shortcuts: frozenset[str] = frozenset()
    undo_target: dict | None = None
    app_id: str = ''


def verify_sample(rule: dict, candidate: str | None, sample: Snapshot, *, app='illustrator'):
    """Require two identical successful samples; a tool shortcut is immediate."""
    if sample.app_id and sample.app_id != app:
        return None, False
    if rule.get("kind") == "shortcut":
        return None, evaluate(rule, sample.baseline, sample.current, sample.shortcuts, sample.undo_target, app=app)
    result = verify_canvas(app, rule, candidate, Evidence(sample.baseline, sample.current,
                           sample.shortcuts, sample.undo_target, sample.app_id))
    return result.candidate, result.complete


@dataclass(frozen=True)
class Event:
    kind: str
    request: int | None = None
    data: object = None


@dataclass(frozen=True)
class Command:
    kind: str
    request: int = 0
    data: object = None


@dataclass(frozen=True)
class SessionState:
    phase: Phase = Phase.IDLE
    lesson: Lesson | None = None
    index: int = 0
    generation: int = 0
    speech_request: int = 0
    timer_request: int = 0
    voice_enabled: bool = True
    speaking: bool = False
    auto_info: bool = False
    accepted: bool = False
    candidate: str | None = None
    paused_from: Phase | None = None
    pause_reasons: frozenset[str] = frozenset()
    demo_suppressed: bool = False
    screen_pending: bool = False
    screen_variant: str = ""
    screen_target: tuple = ()
    screen_controls: tuple = ()
    screen_stage: str = ""
    properties_open: bool = False
    app_id: str = 'illustrator'

    @property
    def demonstration(self):
        step = self.step
        return demonstration_for(self.app_id, step.completion, step.demonstration) if step else {}

    @property
    def active(self):
        return self.phase not in (Phase.IDLE, Phase.PAUSED)

    @property
    def step(self):
        if self.lesson and self.index < len(self.lesson.steps):
            step = self.lesson.steps[self.index]
            variant = step.screen_variants.get(self.screen_variant, {})
            return replace(step, **variant) if variant else step
        return None


def _phase(state):
    if state.step is None:
        return Phase.LESSON_COMPLETE
    if state.screen_pending and not state.accepted:
        return Phase.REPLANNING
    if state.speaking:
        return Phase.NARRATING
    if state.accepted:
        return Phase.STEP_COMPLETE
    if state.candidate:
        return Phase.VERIFYING
    return Phase.AWAITING_ACTION


def _ready(state):
    """Schedule once from domain evidence; never poll the audio player's busy flag."""
    if (state.accepted and not state.speaking and state.step is not None
            and (state.step.type != "info" or state.auto_info)):
        return (Command("delay_advance", state.timer_request, state.generation),)
    return ()


def _enter(state, index, *, repeat=False):
    index = max(0, min(index, len(state.lesson.steps)))
    step = state.lesson.steps[index] if index < len(state.lesson.steps) else None
    state = replace(state, index=index, generation=state.generation + 1,
                    speech_request=state.speech_request + 1, timer_request=state.timer_request + 1,
                    speaking=state.voice_enabled and not bool(step and step.screen_context),
                    screen_pending=bool(step and step.screen_context),
                    screen_variant="properties_open" if step and step.target == "fill" and state.properties_open else "",
                    properties_open=bool(step and step.target == "fill" and state.properties_open), screen_target=(),
                    screen_controls=(), screen_stage=state.screen_stage if repeat else "",
                    auto_info=bool(step and step.type == "info" and state.voice_enabled),
                    accepted=False, candidate=None, paused_from=None, pause_reasons=frozenset(), demo_suppressed=False)
    state = replace(state, phase=_phase(state))
    commands = [Command("stop_effects", data="step" if step else None), Command("render"),
                Command("checkpoint" if step or repeat else "complete")]
    if not state.screen_pending:
        commands.append(Command("play", state.speech_request))
    if step:
        commands.extend((Command("prepare"), Command("observe", state.generation, repeat)))
        if step.type == "do":
            commands.append(Command("highlight", state.generation, step.target))
    return state, tuple(commands)


def transition(state: SessionState, event: Event) -> tuple[SessionState, tuple[Command, ...]]:
    """The only authority for session transitions and asynchronous reply admission."""
    kind = event.kind
    if kind == "start":
        lesson, index = event.data
        return _enter(replace(state, lesson=lesson), index)
    if kind == "stop":
        return replace(state, phase=Phase.IDLE, generation=state.generation + 1,
                       speech_request=state.speech_request + 1, timer_request=state.timer_request + 1,
                       speaking=False, auto_info=False, paused_from=None, candidate=None,
                       pause_reasons=frozenset()), (Command("stop_effects"),)
    if kind == "voice":
        enabled = bool(event.data)
        state = replace(state, voice_enabled=enabled)
        if not state.active:
            # Muting a paused session must also invalidate an outstanding audio reply.
            if not enabled:
                state = replace(state, speech_request=state.speech_request + 1, speaking=False, auto_info=False)
            return state, (Command("voice", data=enabled),)
        if enabled:
            state, commands = transition(state, Event("replay"))
            return state, (Command("voice", data=True),) + commands
        state = replace(state, speaking=False, auto_info=False, speech_request=state.speech_request + 1,
                        timer_request=state.timer_request + 1,
                        accepted=state.accepted and bool(state.step and state.step.type != "info"))
        state = replace(state, phase=_phase(state))
        return state, (Command("voice", data=False), Command("static"), Command("controls")) + _ready(state)
    if kind == "pause":
        reason = event.data or "manual"
        if state.phase == Phase.PAUSED:
            return replace(state, pause_reasons=state.pause_reasons | {reason}), ()
        if not state.active:
            return state, ()
        return replace(state, phase=Phase.PAUSED, paused_from=state.phase,
                       candidate=None, generation=state.generation + 1,
                       speech_request=state.speech_request + 1,
                       speaking=False, accepted=False, auto_info=False,
                       pause_reasons=frozenset({reason}),
                       timer_request=state.timer_request + 1), (Command("checkpoint"), Command("pause"))
    if kind == "resume":
        if state.phase != Phase.PAUSED:
            return state, ()
        reason = event.data or "manual"
        if reason not in state.pause_reasons:
            return state, ()
        remaining = state.pause_reasons - {reason}
        if remaining:
            return replace(state, pause_reasons=remaining), ()
        return _enter(state, state.index, repeat=True)

    # All asynchronous sources are admitted here. Pause invalidates every source;
    # resume creates fresh work for the same step rather than continuing old audio.
    speech_events = {"speech_ended", "sentence", "position"}
    observation_events = {"guidance_target", "layout_snapshot", "guidance_context", "startup_clicked", "screen_context", "action_verified", "snapshot", "demo_snapshot", "action_started", "view_changed", "detection_status", "detection_reset", "detection_failed", "guidance_ready", "guidance_failed", "guidance_replanning"}
    if kind in speech_events:
        if state.phase == Phase.IDLE or event.request != state.speech_request or not state.speaking:
            return state, ()
    elif kind in observation_events:
        if not state.active or event.request != state.generation or state.accepted or not state.step:
            return state, ()
    elif kind == "advance_elapsed":
        if not state.active or event.request != state.timer_request or event.data != state.generation:
            return state, ()
    elif not state.active:
        return state, ()

    if kind == "navigate":
        return _enter(state, event.data)
    if kind == "next" and state.step:
        return _enter(state, state.index + 1)
    if kind == "back" and state.index:
        return _enter(state, state.index - 1)
    if kind == 'check_again':
        if not state.step or state.step.type == 'info' or state.accepted:
            return state, ()
        state = replace(state, generation=state.generation+1, candidate=None)
        return replace(state, phase=_phase(state)), (Command('recheck', state.generation),)
    if kind == "replay":
        if state.screen_pending:
            return state, (Command("refresh_demo"),)
        state = replace(state, speaking=state.voice_enabled, speech_request=state.speech_request + 1,
                        timer_request=state.timer_request + 1,
                        auto_info=bool(state.step and state.step.type == "info" and state.voice_enabled))
        if state.auto_info:
            state = replace(state, accepted=False)
        state = replace(state, phase=_phase(state))
        commands = (Command("present"), Command("controls"), Command("play", state.speech_request))
        if state.demonstration:
            state = replace(state, demo_suppressed=False)
            commands += (Command("stop_demo"), Command("refresh_demo"))
        return state, commands + _ready(state)
    if kind in ("guidance_target", "layout_snapshot"):
        return state, (Command(kind, event.request, event.data),)
    if kind == "startup_clicked":
        if not state.step.screen_context or len(state.screen_target) != 4:
            return state, ()
        x, y, w, h = state.screen_target
        px, py = event.data
        if not (x <= px <= x+w and y <= py <= y+h):
            return state, ()
        stage = {"home": "opening", "new_document": "web", "web_preset": "preset", "home_web": "preset",
                 "create_document": "creating"}.get(state.screen_variant)
        if not stage:
            return replace(state, screen_target=()), (Command("screen_highlight"),)
        state = replace(state, screen_stage=stage, screen_pending=True, screen_target=(),
                        speaking=False, speech_request=state.speech_request+1)
        state = replace(state, phase=_phase(state))
        commands = (Command("stop_speech"), Command("screen_highlight"), Command("render"))
        if stage == "preset" and dict(state.screen_controls).get("create"):
            state, following = transition(state, Event("screen_context", state.generation,
                                         {"screen": "new_document", "controls": dict(state.screen_controls)}))
            return state, commands + following
        return state, commands
    if kind == "screen_context":
        if not state.step.screen_context or state.candidate:
            return state, ()
        screen = event.data.get("screen", "unknown")
        if state.step.screen_context == "save" and screen not in ("save_location", "save_dialog", "illustrator_options"):
            return state, ()
        controls = tuple((key, tuple(value)) for key, value in event.data.get("controls", {}).items() if value)
        if controls:
            state = replace(state, screen_controls=controls)
        target = tuple(event.data.get("target") or ())
        if screen == "new_document" and controls:
            choices = dict(controls)
            if state.screen_stage == "creating":
                return state, ()
            if state.screen_stage == "preset":
                screen, target = "create_document", choices.get("create", ())
            elif state.screen_stage == "web":
                if not choices.get("common"):
                    return state, ()
                screen, target = "web_preset", choices["common"]
            else:
                target = choices.get("web", target)
        if screen == "home_web" and state.screen_stage in ("preset", "creating"):
            return state, ()
        if screen == "home" and state.screen_stage == "opening":
            return state, ()
        if screen == "workspace" and state.screen_stage in ("preset", "creating"):
            return state, ()  # Wait for document verification; never ask for a second Ctrl+N.
        if screen not in {"workspace", *state.step.screen_variants}:
            return state, ()
        if not state.screen_pending and screen == state.screen_variant:
            if target == state.screen_target:
                return state, ()
            return replace(state, screen_target=target), (Command("screen_highlight", data=target),)
        state = replace(state, screen_pending=False, screen_variant=screen, screen_target=target,
                        speaking=state.voice_enabled, speech_request=state.speech_request+1,
                        timer_request=state.timer_request+1)
        state = replace(state, phase=_phase(state))
        return state, (Command("stop_speech"), Command("render"), Command("screen_highlight", data=target),
                       Command("play", state.speech_request))
    if kind in ("demo_snapshot", "action_started", "view_changed"):
        if not state.demonstration:
            return state, ()
        if kind == "action_started":
            return replace(state, demo_suppressed=True), (Command("stop_demo"),)
        if kind == "view_changed":
            return state, (Command("stop_demo"),)
        if not state.demo_suppressed:
            return state, (Command("demo_document", state.generation, event.data),)
        return state, ()
    if kind in ("sentence", "position"):
        if state.phase == Phase.PAUSED:
            return state, ()
        return state, (Command(kind, event.request, event.data),)
    if kind == "speech_ended":
        success = bool(event.data)
        state = replace(state, speaking=False,
                        accepted=state.accepted or bool(state.auto_info and success),
                        auto_info=state.auto_info and success)
        if state.phase == Phase.PAUSED:
            return state, ()
        state = replace(state, phase=_phase(state))
        return state, (Command("speech_result", data=success), Command("controls")) + _ready(state)
    if kind in ("detection_failed", "guidance_failed"):
        state = replace(state, phase=Phase.RECOVERING, candidate=None)
        advice = event.data or "I couldn't find the control on screen. Bring Illustrator into view, then choose Check again. The step help describes another way to reach it."
        return state, (Command("stop_demo"), Command("recovery", data=advice))
    if kind == "guidance_ready":
        if state.screen_pending and state.step.screen_context == "guidance":
            state = replace(state, screen_pending=False, speaking=state.voice_enabled,
                            speech_request=state.speech_request+1)
            return replace(state, phase=_phase(state)), (Command("render"), Command("play", state.speech_request))
        return replace(state, phase=_phase(state)), ()
    if kind == "guidance_context":
        if event.data == "already_open" and state.step.screen_context == "guidance":
            return _enter(replace(state, properties_open=state.step.target == "properties"), state.index+1)
        return state, ()
    if kind == "guidance_replanning":
        return replace(state, phase=Phase.REPLANNING), ()
    if kind == "detection_reset":
        state = replace(state, candidate=None)
        return replace(state, phase=_phase(state)), (Command("stop_demo"),)
    if kind == "detection_status":
        return state, (Command("detection_status", data=event.data),)
    if kind == "snapshot":
        if not state.step.completion:
            return state, ()
        if event.data.app_id and event.data.app_id != state.app_id:
            return state, ()
        current = event.data.current
        context = state.step.screen_context
        variant = state.screen_variant
        if current and not current.get("truncated"):
            rule = state.step.completion
            if context == "selection" and state.screen_pending:
                variant = "already_selected" if evaluate(rule, event.data.baseline, current, app=state.app_id) else ""
            elif context == "document_ready":
                variant = ("ready" if evaluate(rule, event.data.baseline, current, app=state.app_id) else
                           "missing_document" if not current.get("document") else "missing_artwork")
            elif context == "save" and (state.screen_pending or state.screen_variant == "missing_document"):
                variant = ("missing_document" if not current.get("document") else
                           "already_saved" if evaluate(rule, event.data.baseline, current, app=state.app_id) else
                           "save_existing" if current.get("file_exists") else "save_new")
            elif context == "fill":
                changed = evaluate({**rule, "require_popup_closed": False}, event.data.baseline,
                                   current, event.data.shortcuts, app=state.app_id)
                if changed and not evaluate(rule, event.data.baseline, current, event.data.shortcuts, app=state.app_id):
                    variant = "close_picker"
                elif state.screen_pending or not changed:
                    variant = ""
            if context in ("selection", "document_ready", "save", "fill") and (state.screen_pending or variant != state.screen_variant):
                state = replace(state, screen_pending=False, screen_variant=variant,
                                speaking=state.voice_enabled, speech_request=state.speech_request+1)
                state = replace(state, phase=_phase(state))
                # Commit the detected wording before verification. The recursive
                # sample sees the resolved variant and cannot replay it twice.
                state, following = transition(state, event)
                return state, (Command("stop_speech"), Command("render"), Command("play", state.speech_request)) + following
        if state.step.completion.get('kind') == 'shortcut':
            candidate, verified = verify_sample(state.step.completion, state.candidate, event.data, app=state.app_id)
        else:
            checked = verify_canvas(state.app_id, state.step.completion, state.candidate,
                Evidence(event.data.baseline, current, event.data.shortcuts, event.data.undo_target, event.data.app_id))
            if checked.result.status in (Status.UNAVAILABLE, Status.UNSUPPORTED):
                return replace(state, phase=Phase.RECOVERING, candidate=None), (
                    Command('stop_demo'), Command('recovery', data=checked.result.message))
            candidate, verified = checked.candidate, checked.complete
        state = replace(state, candidate=candidate)
        if not verified:
            phase = Phase.VERIFYING if candidate else _phase(state)
            commands = (Command("stop_demo"),) if candidate else ()
            suppress = state.demo_suppressed or bool(candidate and state.demonstration)
            return replace(state, phase=phase, demo_suppressed=suppress), commands
        return transition(state, Event("action_verified", state.generation))
    if kind == "action_verified":
        if state.step.type == "info":
            return state, ()
        state = replace(state, accepted=True, candidate=None)
        state = replace(state, phase=_phase(state))
        return state, (Command("stop_demo"), Command("screen_highlight"), Command("accept_action"), Command("checkpoint")) + _ready(state)
    if (kind == "advance_elapsed" and state.accepted and not state.speaking and state.step
            and (state.step.type != "info" or state.auto_info)):
        return _enter(state, state.index + 1)
    return state, ()


class SessionController:
    """Small synchronous owner; adapters serialize their events through dispatch."""
    def __init__(self, app_id='illustrator'):
        self.state = SessionState(app_id=app_id)

    def dispatch(self, event: Event) -> tuple[Command, ...]:
        self.state, commands = transition(self.state, event)
        return commands
