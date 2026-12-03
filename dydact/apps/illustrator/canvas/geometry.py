"""Pure placement of a drawing demonstration on the visible active artboard."""
import math

from ....vision.coords import Rect
from ....canvas.contracts import CanvasLayout


def canvas_layout(state, monitor):
    ui = state.get('ui', {})
    viewport = ui.get('active_viewport')
    bounds = state.get('view', {}).get('bounds')
    if not ui.get('known') or not viewport or not bounds or len(viewport) != 4 or len(bounds) != 4:
        return CanvasLayout()
    if not all(type(v) in (int, float) and math.isfinite(v) for v in (*viewport, *bounds)):
        return CanvasLayout()
    x, y, w, h = viewport
    left, top, right, bottom = bounds
    if w <= 0 or h <= 0 or right <= left or top <= bottom:
        return CanvasLayout()
    x, y = x-monitor['left'], y-monitor['top']
    surface = Rect(x, y, w, h)
    sx, sy = w/(right-left), h/(top-bottom)
    obstacles = []
    for item in state.get('paths', []):
        box = item.get('bounds', [])
        if len(box) != 4 or not all(type(v) in (int,float) and math.isfinite(v) for v in box):
            continue
        l, t, r, b = box
        obstacles.append(Rect(x+(l-left)*sx, y+(top-t)*sy, (r-l)*sx, (t-b)*sy))
    return CanvasLayout(surface, tuple(obstacles))


def overlap(a, b):
    return a.x < b.x+b.w and b.x < a.x+a.w and a.y < b.y+b.h and b.y < a.y+a.h


def rectangle_demo(state, monitor, occlusions=()):
    """Return monitor-relative physical pixels, or None when mapping is unverified.

    Illustrator view/artboard coordinates use Y upwards; native screen pixels use
    Y downwards. Only a verified live viewport can connect these coordinate spaces.
    """
    ui = state.get("ui", {})
    if (not ui.get("known") or ui.get("menu_active") or ui.get("modal_open")
            or ui.get("focused_popup")):
        return None
    viewport = ui.get("active_viewport")
    if viewport is None:
        candidates = ui.get("viewports", [])
        viewport = candidates[0] if len(candidates) == 1 else None
    board, bounds = state.get("artboard"), state.get("view", {}).get("bounds")
    if not viewport or not board or not bounds or any(len(value) != 4 for value in (viewport, board, bounds)):
        return None
    if not all(isinstance(value, (int, float)) and math.isfinite(value) for sequence in (viewport, board, bounds) for value in sequence):
        return None
    vx, vy, vw, vh = viewport
    left, top, right, bottom = bounds
    if vw <= 0 or vh <= 0 or right <= left or top <= bottom or board[2] <= board[0] or board[1] <= board[3]:
        return None
    sx, sy = vw/(right-left), vh/(top-bottom)
    if abs(sx-sy)/max(sx, sy) > .08:
        return None  # Wrong document viewport or incompatible provider geometry.
    ox, oy = monitor["left"], monitor["top"]
    def project(box):
        return Rect(vx+(box[0]-left)*sx-ox, vy+(top-box[1])*sy-oy,
                    (box[2]-box[0])*sx, (box[1]-box[3])*sy)
    artboard = project(board)
    l, t = max(artboard.x, vx-ox, 0), max(artboard.y, vy-oy, 0)
    r = min(artboard.x+artboard.w, vx+vw-ox, monitor["width"])
    b = min(artboard.y+artboard.h, vy+vh-oy, monitor["height"])
    width, height = r-l, b-t
    dpr = monitor.get("dpr", 1.)
    if not isinstance(dpr, (int, float)) or not math.isfinite(dpr) or dpr <= 0:
        return None
    if width < 160*dpr or height < 140*dpr:
        return None
    occupied = [project(item["bounds"]) for item in state.get("paths", [])
                if isinstance(item.get("bounds"), (list, tuple)) and len(item["bounds"]) == 4
                and all(isinstance(value, (int, float)) and math.isfinite(value) for value in item["bounds"])]
    occupied.extend(occlusions)
    w, h = min(width*.24, 220*sx), min(height*.24, 170*sy)
    if w < 35*dpr or h < 30*dpr:
        return None
    for fx, fy in ((.20, .28), (.55, .28), (.20, .58), (.55, .58), (.33, .40)):
        rect = Rect(l+width*fx, t+height*fy, w, h)
        # Reserve space for the ghost cursor and caption as well as the outline.
        padded = Rect(rect.x-18*dpr, rect.y-42*dpr, max(rect.w+45*dpr, 170*dpr), rect.h+65*dpr)
        if (padded.x >= l+8*dpr and padded.y >= t+8*dpr and padded.x+padded.w <= r-8*dpr
                and padded.y+padded.h <= b-8*dpr and not any(overlap(padded, other) for other in occupied)):
            return rect
    return None
