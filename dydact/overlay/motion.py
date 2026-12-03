"""Clock-driven geometry for one cursor companion; independent of Qt and Windows."""
from dataclasses import dataclass
import math

from ..vision.coords import Rect

DOT_SIZE = 7.0
BLINK_SECONDS = 2.0


def smooth(value):
    value = max(0.0, min(1.0, value))
    return value * value * (3.0 - 2.0 * value)


def blink(elapsed):
    """One clear blink every two seconds, with short eased transitions."""
    phase = max(0., elapsed) % BLINK_SECONDS
    if phase < .75:
        return 1.
    if phase < 1.:
        return 1.-smooth((phase-.75)/.25)
    if phase < 1.65:
        return 0.
    return smooth((phase-1.65)/.35)


class CursorFollower:
    """Small time-based filter: responsive, frame-rate independent, no overshoot."""
    def __init__(self):
        self.position = None
        self.updated = None

    def sample(self, target, now):
        if (self.position is None or self.updated is None or now-self.updated > .1
                or math.dist(self.position, target) > 300):
            self.position, self.updated = target, now
            return target
        dt = max(0., now-self.updated)
        amount = 1.-math.exp(-dt/.009)
        self.position = tuple(a+(b-a)*amount for a, b in zip(self.position, target))
        if math.dist(self.position, target) < .05:
            self.position = target
        self.updated = now
        return self.position


@dataclass(frozen=True)
class Shape:
    rect: Rect
    radius: float
    emphasis: float = 0.0


def dot(cursor):
    x, y = cursor
    return Shape(Rect(x - DOT_SIZE/2, y - DOT_SIZE/2, DOT_SIZE, DOT_SIZE), DOT_SIZE/2)


class CompanionMotion:
    def __init__(self):
        self.mode = "cursor"
        self.start = None
        self.target = None
        self.started = 0.0
        self.duration = .4

    def highlight(self, rect, now, cursor):
        current = self.sample(now, cursor)
        self.start = current
        self.target = Shape(rect, min(9.0, rect.w/2, rect.h/2), 1.0)
        distance = math.dist(current.rect.center, rect.center)
        self.duration = min(.62, max(.32, distance / 2400))
        self.started, self.mode = now, "outbound"

    def clear(self, now, cursor):
        if self.mode in ("cursor", "returning"):
            return
        self.start = self.sample(now, cursor)
        self.started, self.duration, self.mode = now, .28, "returning"

    def sample(self, now, cursor):
        if self.mode == "cursor":
            return dot(cursor)
        if self.mode == "highlight":
            return self.target
        progress = max(0.0, min(1.0, (now-self.started) / self.duration))
        destination = self.target if self.mode == "outbound" else dot(cursor)
        if progress >= 1.0:
            self.mode = "highlight" if self.mode == "outbound" else "cursor"
            return destination
        travel = smooth(progress)
        # Stay compact for the first part of the journey, then unfold at the target.
        unfold = smooth((progress-.35)/.65) if self.mode == "outbound" else smooth(progress)
        ax, ay = self.start.rect.center
        bx, by = destination.rect.center
        width = self.start.rect.w + (destination.rect.w-self.start.rect.w)*unfold
        height = self.start.rect.h + (destination.rect.h-self.start.rect.h)*unfold
        return Shape(Rect(ax+(bx-ax)*travel-width/2, ay+(by-ay)*travel-height/2, width, height),
                     self.start.radius+(destination.radius-self.start.radius)*unfold,
                     self.start.emphasis+(destination.emphasis-self.start.emphasis)*unfold)
