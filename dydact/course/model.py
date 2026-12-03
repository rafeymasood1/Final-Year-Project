"""Course data: load a lesson JSON and check it. No Qt here, so it is easy to test.

A lesson is a list of steps. A step has a type and some text to say:
    info   narration advances automatically; muted learners press Next
    do     `target` is a node id (or name) from contexts.json; Dydact highlights it on screen and the
           lesson moves on when the user has clicked through to it
    try    observe an action/result using its structured completion rule
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from pathlib import Path

from .checks import rule_problems
from ..canvas.engine import demonstration_problems

STEP_TYPES = ("info", "do", "try")


class CourseError(Exception):
    pass


@dataclass(frozen=True)
class CourseStep:
    type: str
    say: str
    target: str = ""
    presentation: str = ""
    phrases: tuple[str, ...] = ()
    title: str = ""
    instruction: str = ""
    success: str = ""
    help: str = ""
    visual: str = ""
    completion: dict = field(default_factory=dict)
    screen_context: str = ""
    screen_variants: dict = field(default_factory=dict)
    demonstration: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Lesson:
    id: str
    title: str
    goal: str
    steps: tuple[CourseStep, ...]
    summary: str = ""
    app: str = ""


def lesson_revision(lesson: Lesson) -> str:
    """Resume only against the same sequence of authored steps."""
    steps = [asdict(step) for step in lesson.steps]
    for step in steps:
        step.pop('demonstration', None)  # Display-only additions preserve existing checkpoints.
    return sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()


def load_lesson(path: Path) -> Lesson:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CourseError(f"{path} not found") from None
    except json.JSONDecodeError as e:
        raise CourseError(f"{path} is not valid JSON: {e}") from None
    try:
        steps = tuple(CourseStep(s["type"], s["say"], s.get("target", ""),
                                 s.get("presentation", ""), tuple(s.get("phrases", ())),
                                 s.get("title", ""), s.get("instruction", ""),
                                 s.get("success", ""), s.get("help", ""), s.get("visual", ""),
                                 s.get("completion", {}), s.get("screen_context", ""), s.get("screen_variants", {}),
                                 s.get('demonstration', {}))
                      for s in data["steps"])
        return Lesson(data.get("id", Path(path).stem), data["title"], data.get("goal", ""),
                      steps, data.get("summary", ""), data.get("app", ""))
    except (KeyError, TypeError) as e:
        raise CourseError(f"{path}: missing or malformed field {e}") from None


def problems(lesson: Lesson, known: Callable[[str], bool], *, app=None) -> list[str]:
    """Human-readable problems; empty list = fine. `known(name)` says whether a target exists."""
    out = []
    if not lesson.steps:
        out.append("lesson has no steps")
    for i, s in enumerate(lesson.steps, 1):
        app_id = app or lesson.app or 'illustrator'  # Compatibility for older lesson files.
        out.extend(f"step {i}: {message}" for message in rule_problems(s.completion, app=app_id))
        out.extend(f"step {i}: {message}" for message in demonstration_problems(app_id, s.demonstration))
        if s.demonstration and s.type != 'try':
            out.append(f'step {i}: canvas demonstrations belong on practice steps')
        if s.screen_context not in ("", "new_document", "guidance", "selection", "document_ready", "save", "fill"):
            out.append(f"step {i}: unknown screen context")
        if s.screen_context == "new_document" and s.completion.get("kind") != "document_new":
            out.append(f"step {i}: new-document context requires document_new completion")
        expected = {"selection": "selected", "document_ready": "document_ready", "save": "saved", "fill": "fill_changed"}
        if s.screen_context in expected and s.completion.get("kind") != expected[s.screen_context]:
            out.append(f"step {i}: screen context does not match completion rule")
        if s.screen_context == "guidance" and s.type != "do":
            out.append(f"step {i}: guidance context requires a do step")
        if not isinstance(s.screen_variants, dict):
            out.append(f"step {i}: screen_variants must be an object")
        else:
            for name, variant in s.screen_variants.items():
                if name not in ("home", "home_web", "new_document", "web_preset", "create_document", "properties_open",
                                "already_selected", "ready", "missing_document", "missing_artwork", "save_new", "save_existing",
                                "already_saved", "save_dialog", "save_location", "illustrator_options", "close_picker") or not isinstance(variant, dict):
                    out.append(f"step {i}: invalid screen variant {name!r}")
                elif (set(variant) - {"say", "instruction", "title", "help"}
                      or any(not isinstance(text, str) or not text.strip() for text in variant.values())
                      or not variant.get("say") or not variant.get("instruction")):
                    out.append(f"step {i}: screen variant {name!r} needs narration and instructions")
        if s.completion and s.type == "info":
            out.append(f"step {i}: completion rules belong on action/practice steps")
        if s.type not in STEP_TYPES:
            out.append(f"step {i}: unknown type {s.type!r} (use {', '.join(STEP_TYPES)})")
        if not s.say.strip():
            out.append(f"step {i}: empty text")
        for field in ("title", "instruction", "success", "help", "visual"):
            if not isinstance(getattr(s, field), str):
                out.append(f"step {i}: {field} must be text")
        if s.visual not in ("", "color_study", "selection"):
            out.append(f"step {i}: unknown visual {s.visual!r}")
        if s.visual and s.type != "info":
            out.append(f"step {i}: visual requires an info step")
        if s.presentation not in ("", "kinetic"):
            out.append(f"step {i}: unknown presentation {s.presentation!r}")
        if s.presentation == "kinetic":
            if s.type != "info":
                out.append(f"step {i}: kinetic presentation requires an info step")
            if not s.phrases or any(not isinstance(p, str) or not p.strip() for p in s.phrases):
                out.append(f"step {i}: kinetic presentation requires nonempty text phrases")
        if s.type == "do":
            if not s.target:
                out.append(f"step {i}: 'do' step has no target")
            elif not known(s.target):
                out.append(f"step {i}: target {s.target!r} is not in contexts.json")
    return out
