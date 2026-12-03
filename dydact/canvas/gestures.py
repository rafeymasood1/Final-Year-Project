"""Small reusable, vector-only demonstrations in a verified screen-space surface."""
import math

from .contracts import DemoPlan


def gesture(kind, surface, caption='Watch the gesture'):
    if surface.w <= 0 or surface.h <= 0 or not all(math.isfinite(v) for v in (surface.x, surface.y, surface.w, surface.h)):
        return None
    if kind == 'drag':
        points = ((surface.x+surface.w*.25, surface.y+surface.h*.5),
                  (surface.x+surface.w*.75, surface.y+surface.h*.5))
    elif kind == 'orbit':
        points = tuple((surface.x+surface.w*(.5+.3*math.cos(i*math.pi/16)),
                        surface.y+surface.h*(.5+.23*math.sin(i*math.pi/16))) for i in range(33))
    else:
        return None
    return DemoPlan('path', surface, points, caption)
