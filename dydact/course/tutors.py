"""Tutor identities and the learner's saved selection; no GUI dependency."""
from dataclasses import dataclass
import json
from pathlib import Path
from uuid import uuid4

from ..paths import DATA, ROOT

PREFERENCE = DATA / "tutor.json"
SAMPLES = ROOT / "assets/audio/tutors"


@dataclass(frozen=True)
class Tutor:
    id: str
    name: str
    description: str
    character: str
    color: str
    voice: str
    sample: str

    @property
    def sample_path(self):
        return SAMPLES / f"{self.id}.mp3"


TUTORS = (
    Tutor("nova", "Nova", "Bright & curious", "star", "#AC92FF", "en-US-AvaMultilingualNeural",
          "Hello. I am Nova. Let's turn your next idea into something real."),
    Tutor("milo", "Milo", "Calm & encouraging", "fox", "#F4B17C", "en-US-AndrewNeural",
          "Hi, I am Milo. Let us make something together."),
    Tutor("pip", "Pip", "Warm & playful", "sprout", "#89D5B3", "en-US-EmmaMultilingualNeural",
          "Hello. I am Pip. Small steps, bright ideas. Let's make something!"),
    Tutor("atlas", "Atlas", "Clear & grounded", "robot", "#84C9EE", "en-US-BrianMultilingualNeural",
          "I'm Atlas. Bring your ideas. I'll help you find your way."),
)


def tutor_by_id(tutor_id):
    return next((tutor for tutor in TUTORS if tutor.id == tutor_id), None)


def load_selection(path=None):
    try:
        data = json.loads(Path(path or PREFERENCE).read_text(encoding="utf-8"))
        return tutor_by_id(data.get("id")) if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def save_selection(tutor_id, path=None):
    tutor = tutor_by_id(tutor_id)
    if tutor is None:
        raise ValueError("Unknown tutor")
    destination = Path(path or PREFERENCE)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f"{destination.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(dict(id=tutor.id, version=1))+"\n", encoding="utf-8")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
