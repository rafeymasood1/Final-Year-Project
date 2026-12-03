"""Small instruction placement, independent of Qt and application processes."""
from ..vision.coords import Rect


def cue_position(size, screen, *, target=None, canvas=None, obstacles=()):
    w, h = size
    margin = 16
    w, h = min(w, screen.w-2*margin), min(h, screen.h-2*margin)
    if target:
        x, y, tw, th = target.x, target.y, target.w, target.h
        candidates = [(x+tw+14, y+(th-h)/2), (x-w-14, y+(th-h)/2),
                      (x+(tw-w)/2, y+th+14), (x+(tw-w)/2, y-h-14)]
        # Keep a panel/tool cue out of neighboring controls. Use the nearest
        # clear canvas edge when the target itself sits outside the canvas.
        if (canvas and canvas.w >= w+2*margin and canvas.h >= h+2*margin
                and not (canvas.x <= x+tw/2 <= canvas.x+canvas.w
                         and canvas.y <= y+th/2 <= canvas.y+canvas.h)):
            cx = max(canvas.x+margin, min(x+(tw-w)/2, canvas.x+canvas.w-w-margin))
            cy = max(canvas.y+margin, min(y+(th-h)/2, canvas.y+canvas.h-h-margin))
            candidates = [(cx, cy), (cx, canvas.y+margin), (cx, canvas.y+canvas.h-h-margin)]
    else:
        area = canvas or screen
        candidates = [(area.x+margin, area.y+margin), (area.x+area.w-w-margin, area.y+margin),
                      (area.x+margin, area.y+area.h-h-margin), (area.x+area.w-w-margin, area.y+area.h-h-margin)]

    def overlap(a, b):
        return max(0, min(a.x+a.w, b.x+b.w)-max(a.x, b.x))*max(0, min(a.y+a.h, b.y+b.h)-max(a.y, b.y))

    boxes = [Rect(max(screen.x+margin, min(x, screen.x+screen.w-w-margin)),
                  max(screen.y+margin, min(y, screen.y+screen.h-h-margin)), w, h) for x, y in candidates]
    def score(item):
        i, box = item
        return (overlap(box, target) if target else 0,
                sum(overlap(box, obstacle) for obstacle in obstacles), i)
    return min(enumerate(boxes), key=score)[1]
