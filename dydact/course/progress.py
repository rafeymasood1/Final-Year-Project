"""Remembers which lessons the learner finished (data/progress.json)."""

from __future__ import annotations

import json
from uuid import uuid4

from ..paths import PROGRESS_FILE


def load() -> dict:
    try:
        data = json.loads(PROGRESS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"completed": []}
    if not isinstance(data, dict):
        return {"completed": []}
    completed = data.get("completed")
    if not isinstance(completed, list):
        data["completed"] = []
    if not isinstance(data.get("positions"), dict):
        data["positions"] = {}
    return data


def _write(data):
    PROGRESS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = PROGRESS_FILE.with_name(PROGRESS_FILE.name + "." + uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
        temporary.replace(PROGRESS_FILE)
    finally:
        temporary.unlink(missing_ok=True)


def save_position(lesson_key: str, step: int, revision: str):
    data = load()
    data.setdefault("positions", {})[lesson_key] = {"step": step, "revision": revision}
    data["last_lesson"] = lesson_key
    _write(data)


def mark_done(lesson_id: str) -> None:
    d = load()
    if lesson_id not in d["completed"]:
        d["completed"].append(lesson_id)
    d.setdefault("positions", {}).pop(lesson_id, None)
    d["last_lesson"] = lesson_id
    _write(d)


def reset(lesson_key: str, *, whole_course=False):
    """Clear exactly one lesson, or the app/course prefix supplied by the caller."""
    data = load()
    def matches(key):
        return isinstance(key, str) and (key.startswith(lesson_key.rstrip("/") + "/")
                                        if whole_course else key == lesson_key)
    data["completed"] = [key for key in data["completed"] if not matches(key)]
    data["positions"] = {key: value for key, value in data.get("positions", {}).items() if not matches(key)}
    if matches(data.get("last_lesson")):
        data.pop("last_lesson", None)
    _write(data)
