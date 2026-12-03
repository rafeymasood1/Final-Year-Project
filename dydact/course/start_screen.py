"""Recognize visible startup choices, independently of the number of open files."""
from __future__ import annotations

import re


def classify_start_screen(lines, ui):
    """Exact visible labels plus corroborating screen text; never infer Home from zero files."""
    normalized = [(re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip(), box)
                  for text, box in lines]

    def find(label):
        return next((box for text, box in normalized if text == label), None)

    def padded(box, amount=12):
        x, y, w, h = box
        return [x-amount, y-amount, w+2*amount, h+2*amount]

    def common_preset():
        common = find("common")
        if common:
            x, y, w, h = common
            size = next((box for text, box in normalized
                         if re.fullmatch(r"1366\s*(?:x\s*)?768\s*px", text)
                         and abs((box[0]+box[2]/2)-(x+w/2)) < max(80, w)
                         and 0 <= box[1]-y <= max(70, h*4)), None)
            if size:
                sx, sy, sw, sh = size
                # Include the preset's preview above its label, so selecting
                # either the picture or the name addresses the same target.
                inset, preview = max(12, h*.75), max(80, h*5)
                return [min(x, sx)-inset, y-preview, max(x+w, sx+sw)-min(x, sx)+2*inset, sy+sh-y+preview+16]
        return None

    create_local = find("save on your computer") or find("on your computer")
    if create_local:
        return dict(screen="save_location", target=padded(create_local))
    options = find("illustrator options")
    ok = find("ok")
    if options and ok:
        return dict(screen="illustrator_options", target=padded(ok))
    save = find("save")
    if save and (find("save as") or any(text.startswith("file name") for text, _ in normalized)):
        return dict(screen="save_dialog", target=padded(save))

    welcome = any("welcome to illustrator" in text for text, _ in normalized)
    new_file = find("new file")
    if welcome and new_file and not ui.get("modal_open"):
        common = common_preset()
        if common:
            return dict(screen="home_web", target=common)
        return dict(screen="home", target=padded(new_file))
    web, create = find("web"), find("create")
    new_dialog = any(text == "new document" or text == "preset details" for text, _ in normalized)
    if new_dialog and web and create:
        common = common_preset()
        return dict(screen="new_document", target=padded(web),
                    controls=dict(web=padded(web), common=common, create=padded(create)))
    if ui.get("known") and ui.get("active_viewport") and not ui.get("modal_open") and not welcome:
        return dict(screen="workspace", target=None)
    return dict(screen="unknown", target=None)


def inspect_start_screen(ui, *, finder=None):
    """One masked OCR pass in the disposable observer process, off the Qt thread."""
    import cv2
    from ..vision.capture import ScreenCapture
    from ..vision.ocr import TextFinder

    # The virtual desktop supports Illustrator on a secondary monitor as well.
    cap = ScreenCapture(monitor_index=0)
    try:
        frame, visible = cap.grab_illustrator()
        dialog = ui.get("foreground_bounds") if ui.get("modal_open") else None
        if dialog:
            import numpy as np
            x, y, w, h = dialog
            x, y = int(x-cap.monitor["left"]), int(y-cap.monitor["top"])
            clipped = np.zeros_like(visible)
            left, top = max(0, x), max(0, y)
            right, bottom = max(0, min(visible.shape[1], x+int(w))), max(0, min(visible.shape[0], y+int(h)))
            if right > left and bottom > top:
                clipped[top:bottom, left:right] = True
            visible &= clipped
        ys, xs = visible.nonzero()
        if not len(xs):
            return dict(screen="unknown", target=None)
        left, top, right, bottom = int(xs.min()), int(ys.min()), int(xs.max())+1, int(ys.max())+1
        crop = frame[top:bottom, left:right]
        scale = min(1., 1600 / crop.shape[1])
        if scale < 1:
            crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        lines = (finder if finder is not None else TextFinder())._recognize(crop, None)
        origin_x, origin_y = cap.monitor["left"]+left, cap.monitor["top"]+top
        lines = [(text, [origin_x+x/scale, origin_y+y/scale, w/scale, h/scale])
                 for text, (x, y, w, h) in lines]
        return classify_start_screen(lines, ui)
    finally:
        cap._sct.close()
