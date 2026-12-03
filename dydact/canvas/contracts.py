"""App-independent, read-only contracts for observing and teaching canvas work."""
from dataclasses import dataclass
from enum import Enum
import math
from typing import Protocol

from ..vision.coords import Rect


class Status(str, Enum):
    WAITING = 'waiting'
    SATISFIED = 'satisfied'
    UNAVAILABLE = 'unavailable'
    UNSUPPORTED = 'unsupported'


@dataclass(frozen=True)
class Evidence:
    """Payloads belong to the selected app adapter; the engine assumes no shape model.

    The observation service/session owns freshness and generation admission.
    No pointer motion, animation, or keypress alone proves a canvas result.
    """
    before: dict | None
    after: dict | None
    shortcuts: frozenset[str] = frozenset()
    undo_target: dict | None = None
    app_id: str = ''


@dataclass(frozen=True)
class Result:
    status: Status
    message: str = ''

    @property
    def satisfied(self):
        return self.status == Status.SATISFIED


@dataclass(frozen=True)
class DemoPlan:
    """Display only. Bounds/points are physical pixels relative to the capture monitor.

    'rectangle' preserves the Illustrator drawing explainer. 'path' works for
    pan/orbit/stroke gestures. A plan never generates actual application input.
    """
    kind: str
    bounds: Rect
    points: tuple[tuple[float, float], ...] = ()
    caption: str = 'Watch the gesture'
    duration: float = 1.4

    def __post_init__(self):
        if not isinstance(self.caption,str) or not self.caption.strip() or len(self.caption) > 80:
            raise ValueError('A demonstration needs a short caption')
        values = (self.bounds.x, self.bounds.y, self.bounds.w, self.bounds.h, self.duration)
        if (self.kind not in ('rectangle', 'path') or not all(math.isfinite(v) for v in values)
                or self.bounds.w <= 0 or self.bounds.h <= 0 or not .1 <= self.duration <= 10):
            raise ValueError('Invalid canvas demonstration geometry')
        if self.kind == 'path' and (not 2 <= len(self.points) <= 128 or any(
                not math.isfinite(x) or not math.isfinite(y) or not self.bounds.contains(x, y)
                for x, y in self.points)):
            raise ValueError('A gesture needs finite points inside its verified surface')


@dataclass(frozen=True)
class CanvasLayout:
    """Active surface and artwork bounds in monitor-relative physical pixels."""
    surface: Rect | None = None
    obstacles: tuple[Rect, ...] = ()


class CanvasAdapter(Protocol):
    app_id: str
    outcomes: frozenset[str]
    demonstrations: frozenset[str]
    surfaces: frozenset[str]
    mutations: frozenset[str]

    def validate(self, rule: dict) -> list[str]: ...
    def evaluate(self, rule: dict, evidence: Evidence) -> Result: ...
    def plan(self, demonstration: dict, state: dict, monitor: dict, occlusions=()) -> DemoPlan | None: ...
    def advice(self, rule: dict, evidence: Evidence) -> str: ...
    def probe_advice(self, error: str) -> str: ...
    def make_observer(self): ...
    def layout(self, state: dict, monitor: dict) -> CanvasLayout: ...
