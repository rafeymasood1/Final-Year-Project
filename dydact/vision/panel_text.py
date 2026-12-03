"""Find custom-drawn panel labels when the app exposes no accessible tab."""
from difflib import SequenceMatcher
import cv2
import numpy as np

from ..common import norm_label
from .find_icon import Match
from .layout import mask_regions


def find_collapsed_properties(frame, visible, finder):
    """Recognize the icon-only side dock using three independently matched icons.

    No label, fixed screen coordinate or cached location can identify this dock.
    Require Properties plus two sibling icons in one column at an app edge.
    """
    needed = ('properties', 'comments', 'layers', 'libraries')
    if not all(name in finder.refs for name in needed):
        return None
    ys, xs = visible.nonzero()
    if not len(xs):
        return None
    left, right, top, bottom = int(xs.min()), int(xs.max())+1, int(ys.min()), int(ys.max())+1
    band = min(right-left, max(70, round((right-left)*.15)))
    old_regions = finder.search_regions
    finder.search_regions = None
    hits = []
    try:
        finder.prepare_frame(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), visible=visible)
        for x in dict.fromkeys((left, max(left, right-band))):
            crop, mask = frame[top:bottom, x:x+band], visible[top:bottom, x:x+band]
            for target in finder.find_all(crop, 'properties', topk=3, visible=mask, extended_scales=True):
                tx, ty = target.center
                corroborated = 0
                for sibling in needed[1:]:
                    matches = finder.find_all(crop, sibling, topk=3, visible=mask, extended_scales=True)
                    if any(abs(m.center[0]-tx) <= 16*target.scale
                           and 26*target.scale <= abs(m.center[1]-ty) <= 220*target.scale
                           and abs(m.scale-target.scale) <= target.scale*.2 for m in matches):
                        corroborated += 1
                if corroborated >= 2:
                    bx, by, w, h = target.box
                    bounds = [bx+x, by+top, w, h]
                    if _visible_box(bounds, visible):
                        hits.append(Match('properties', target.score, bounds, target.scale, 'dock_icon'))
    finally:
        finder.search_regions = old_regions
    unique = {tuple(hit.box): hit for hit in hits}
    return next(iter(unique.values())) if len(unique) == 1 else None


def _panel_label(text, expected):
    actual, wanted = norm_label(text), norm_label(expected)
    return actual == wanted or (len(wanted) >= 8 and abs(len(actual)-len(wanted)) <= 1
                                and SequenceMatcher(None, actual, wanted).ratio() >= .88)


def _visible_box(box, allowed):
    x, y, w, h = box
    return (x >= 0 and y >= 0 and w > 0 and h > 0 and y+h <= allowed.shape[0]
            and x+w <= allowed.shape[1] and allowed[y:y+h, x:x+w].all())


def find_properties_fill(frame, visible, layout, text_finder, pane=None, region=None):
    """OCR can locate a Fill row, but only a visible square swatch is clickable.

    Prefer provider-verified pane bounds. Otherwise require a Properties header,
    Appearance section and Stroke row, outside the excluded artwork canvas.
    """
    if text_finder is None:
        return None
    if pane is not None:
        allowed = np.zeros(visible.shape, dtype=bool)
        x, y, w, h = map(int, pane)
        allowed[max(0, y):max(0, y+h), max(0, x):max(0, x+w)] = True
        allowed &= visible
    else:
        allowed = visible & layout.mask
    if region is not None:
        restricted = np.zeros_like(allowed)
        x, y, w, h = map(int, region)
        restricted[max(0, y):min(allowed.shape[0], y+h), max(0, x):min(allowed.shape[1], x+w)] = True
        allowed &= restricted
    rows = []
    ys, xs = np.nonzero(allowed)
    if len(xs):
        crop = (int(xs.min()), int(ys.min()), int(xs.max()-xs.min()+1), int(ys.max()-ys.min()+1))
        if crop[2] >= 40 and crop[3] >= 12:
            rows.extend(text_finder._recognize(frame, crop))
    rows = [(text, box) for text, box in rows if _visible_box(box, allowed)]
    hits = []
    for text, label in rows:
        if norm_label(text) not in ("fill", "fillcolor", "fillcolour"):
            continue
        x, y, w, h = label
        if pane is None:
            headers = [box for title, box in rows if _panel_label(title, "Properties")
                       and box[1]+box[3] <= y < box[1]+max(700, 45*h)
                       and box[0]-max(20, h*2) <= x < box[0]+max(350, 20*h)]
            context = {norm_label(title) for title, box in rows
                       if abs(box[0]-x) < max(120, 5*w) and abs(box[1]-y) < max(180, 10*h)}
            if len(headers) != 1 or "appearance" not in context or not {"stroke", "opacity"} & context:
                continue
        # Read actual square edges beside the label instead of guessing a click offset.
        left, top = max(0, x-6*h), max(0, y-h)
        right, bottom = min(frame.shape[1], x+w+6*h), min(frame.shape[0], y+2*h)
        crop = frame[top:bottom, left:right]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
        if not gray.size:
            continue
        # Thin, dark borders and equal-luminance color swatches disappear in
        # grayscale Canny alone. Include color-channel edges and close tiny gaps.
        edges = cv2.Canny(gray, 10, 35)
        if crop.ndim == 3:
            for channel in cv2.split(crop):
                edges |= cv2.Canny(channel, 10, 35)
        edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        candidates = [(contour, .65) for contour in contours]
        # A white no-fill swatch with a red diagonal can split edge contours,
        # especially in antialiased/captured UI. Segment color distance from the
        # surrounding panel as a second, independent source of square bounds.
        if crop.ndim == 3:
            background = np.median(crop.reshape(-1, crop.shape[2]), axis=0)
            difference = np.max(np.abs(crop.astype(np.float32)-background), axis=2)
        else:
            difference = np.abs(crop.astype(np.float32)-np.median(crop))
        contrasting = (difference > 25).astype(np.uint8)*255
        contrasting = cv2.morphologyEx(contrasting, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        components, _ = cv2.findContours(contrasting, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        candidates.extend((contour, .55) for contour in components)
        squares = []
        for contour, density in candidates:
            rx, ry, rw, rh = cv2.boundingRect(contour)
            box = [rx+left, ry+top, rw, rh]
            if (.65*h <= rw <= 2.5*h and .65*h <= rh <= 2.5*h and .75 <= rw/rh <= 1.33
                    and abs(ry+top+rh/2-(y+h/2)) <= .7*h
                    and (box[0]+rw <= x-2 or box[0] >= x+w+2)
                    and cv2.contourArea(contour) >= density*rw*rh and _visible_box(box, allowed)):
                squares.append(box)
        if squares:
            square = min(squares, key=lambda box: (max(x-(box[0]+box[2]), box[0]-(x+w), 0), -box[2]*box[3]))
            if square not in hits:
                hits.append(square)
    return Match("fill", 1., hits[0], 1., "ocr_swatch") if len(hits) == 1 else None


def expanded_properties(rows, header, allowed):
    """A header plus visible settings distinguishes an open pane from its opener."""
    x, y, w, h = header
    content = set()
    for text, (rx, ry, rw, rh) in rows:
        if (y + h <= ry < y + max(700, 45*h) and x - 20 <= rx < x + max(300, 5*w)
                and rw > 0 and rh > 0 and rx >= 0 and ry >= 0
                and rx + rw <= allowed.shape[1] and ry + rh <= allowed.shape[0]
                and allowed[ry:ry+rh, rx:rx+rw].all()):
            content.add(norm_label(text))
    sections = {norm_label(s) for s in ("Transform", "Appearance", "Quick Actions", "Document")}
    fields = {norm_label(s) for s in ("Fill", "Stroke", "Opacity", "Units", "Artboard", "Width", "Height")}
    return bool(content & sections and content & fields)


def find_panel_label(frame, visible, layout, text_finder, label, sibling_labels):
    if text_finder is None:
        return None
    rows = []
    allowed = layout.mask & visible
    for region in mask_regions(allowed):
        if region[2] >= 40 and region[3] >= 12:
            rows.extend(text_finder._recognize(frame, region))
    candidates = []
    siblings = {norm_label(name) for name in sibling_labels}
    for text, box in rows:
        if not _panel_label(text, label):
            continue
        x, y, w, h = box
        if (x < 0 or y < 0 or w <= 0 or h <= 0
                or y + h > allowed.shape[0] or x + w > allowed.shape[1]
                or not allowed[y:y+h, x:x+w].all()):
            continue
        # Without a verified canvas exclusion, require nearby panel labels.
        # This keeps an isolated word in artwork from becoming a click target.
        expanded = norm_label(label) == "properties" and expanded_properties(rows, box, allowed)
        if not layout.canvases and not expanded and not any(
            norm_label(other) in siblings
            and norm_label(other) != norm_label(label)
            and abs(other_box[0] - x) < max(6 * w, 120)
            and abs(other_box[1] - y) < max(10 * h, 100)
            for other, other_box in rows
        ):
            continue
        if box not in candidates:
            candidates.append(box)
    if len(candidates) != 1:
        expanded = [box for box in candidates if norm_label(label) == "properties" and expanded_properties(rows, box, allowed)]
        if len(expanded) == 1:
            return Match(label, 1.0, expanded[0], 1.0, "ocr_open")
        return None
    expanded = norm_label(label) == "properties" and expanded_properties(rows, candidates[0], allowed)
    return Match(label, 1.0, candidates[0], 1.0, "ocr_open" if expanded else "ocr")
