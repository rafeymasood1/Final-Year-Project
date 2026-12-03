"""Pure completion rules over read-only Illustrator snapshots and matched shortcuts."""
from __future__ import annotations

import math
from itertools import combinations, islice

KINDS = {"shortcut", "document_new", "document_ready", "rectangle_created", "selected",
         "moved", "undo", "duplicated", "fill_changed", "composition", "composition_changed",
         "zoom_in", "zoom_out", "pan", "fit_artboard", "saved"}
KINDS.update({'path_created', 'path_selected', 'path_moved', 'path_fill_changed'})
MUTATIONS = {"rectangle_created", "moved", "duplicated", "fill_changed", "composition_changed"}
MUTATIONS.update({'path_created', 'path_moved', 'path_fill_changed'})


def rule_problems(rule):
    if not isinstance(rule, dict):
        return ["completion must be an object"]
    if not rule:
        return []
    errors = []
    if not isinstance(rule.get("kind"), str) or rule.get("kind") not in KINDS:
        errors.append(f"unknown completion kind {rule.get('kind')!r}")
    keys = rule.get("keys", "")
    if not isinstance(keys, str) or (rule.get("kind") == "shortcut" and not keys):
        errors.append("completion keys must be a shortcut string")
    for field in ("min_rectangles", "min_colors"):
        if field in rule and (type(rule[field]) is not int or rule[field] < 1):
            errors.append(f"{field} must be a positive integer")
    for field in ("require_keys", "require_popup_closed", "baseline_previous", "separate"):
        if field in rule and type(rule[field]) is not bool:
            errors.append(f"{field} must be true or false")
    return errors


def near(a, b, tolerance=.5):
    return len(a) == len(b) and all(abs(x-y) <= tolerance for x, y in zip(a, b))


def rectangles(state):
    return {p["id"]: p for p in state.get("paths", []) if p.get("rectangle")}


def same_document(before, after):
    if not before.get("document") or not after.get("document"):
        return False
    # Stable artwork UUIDs survive saving/renaming an untitled document.
    old_ids = {p['id'] for p in before.get('paths', [])}
    new_ids = {p['id'] for p in after.get('paths', [])}
    return before["document"] == after["document"] or bool(old_ids & new_ids)


def inside(bounds, container, margin=.5):
    l, t, r, b = bounds
    cl, ct, cr, cb = container
    return l >= cl-margin and r <= cr+margin and t <= ct+margin and b >= cb-margin


def valid_composition(state, rule):
    board = state.get("artboard")
    if not board:
        return False
    # The goal is at least N suitable tiles. An extra accidental tiny rectangle
    # or artwork off the page must not invalidate the three correct tiles.
    items = [p for p in rectangles(state).values() if inside(p["bounds"], board) and p.get("fill")]
    needed = rule.get("min_rectangles", 1)
    if len(items) < needed:
        return False
    colors = {p["fill"] for p in items}
    if len(colors) < rule.get("min_colors", 1):
        return False
    items.sort(key=lambda p: (p["bounds"][2]-p["bounds"][0])*(p["bounds"][1]-p["bounds"][3]), reverse=True)
    # Bounded search keeps arbitrary large documents from stalling the GUI.
    for group in islice(combinations(items, max(needed, rule.get("min_colors", 1))), 10000):
        if len({p["fill"] for p in group}) < rule.get("min_colors", 1):
            continue
        separated = True
        if rule.get("separate"):
            for a, b in combinations(group, 2):
                al, at, ar, ab = a["bounds"]
                bl, bt, br, bb = b["bounds"]
                if not (ar + .5 <= bl or br + .5 <= al or at + .5 <= bb or bt + .5 <= ab):
                    separated = False
                    break
        if separated:
            return True
    return False


def translated(before, after):
    a, b = before["bounds"], after["bounds"]
    return (near([a[2]-a[0], a[1]-a[3]], [b[2]-b[0], b[1]-b[3]]) and not near(a, b, 1))


def popup_closed(before, after):
    """A keypress cannot prove dismissal: require a known, unobstructed UI state."""
    previous = (before or {}).get("ui", {})
    current = (after or {}).get("ui", {})
    if not previous.get("known") or not current.get("known"):
        return False
    if any(current.get(key, True) for key in ("menu_active", "focused_popup", "modal_open")):
        return False
    return all(isinstance(current.get(key), list) and isinstance(previous.get(key), list)
               and not set(current[key]) - set(previous[key]) for key in ("popups", "surfaces"))


def evaluate(rule, before, after, shortcuts=(), undo_target=None):
    """Missing baselines never turn relative actions into successes."""
    kind = rule.get("kind")
    if kind == "shortcut":
        return rule["keys"] in shortcuts
    if not after or after.get("truncated"):
        return False
    if rule.get("require_keys") and rule.get("keys") not in shortcuts:
        return False
    if rule.get("require_popup_closed") and not popup_closed(before, after):
        return False
    if isinstance(kind,str) and kind.startswith('path_'):
        paths = {p['id']: p for p in after.get('paths', [])}
        if kind == 'path_selected':
            return (not before or same_document(before, after)) and any(p.get('selected') for p in paths.values())
        if before is None or not same_document(before, after):
            return False
        previous_paths = {p['id']: p for p in before.get('paths', [])}
        if kind == 'path_created':
            return any(key not in previous_paths and inside(item['bounds'], after['artboard'])
                       for key, item in paths.items())
        if kind == 'path_moved':
            return any(key in previous_paths and translated(previous_paths[key], item)
                       and inside(item['bounds'], after['artboard']) for key, item in paths.items())
        if kind == 'path_fill_changed':
            return any(key in previous_paths and item.get('fill') and item.get('selected')
                       and item['fill'] != previous_paths[key].get('fill') for key, item in paths.items())
    current = rectangles(after)
    if kind == "document_ready":
        return bool(after.get("document")) and len(current) >= rule.get("min_rectangles", 0)
    if kind == "selected":
        return (not before or same_document(before, after)) and any(p.get("selected") for p in current.values())
    if kind == "composition":
        return (not before or same_document(before, after)) and valid_composition(after, rule)
    if kind == "saved":
        return (bool(after.get("file_exists")) and after.get("saved") is True
                and after.get("path", "").lower().endswith(".ai")
                and ("min_rectangles" not in rule or valid_composition(after, rule))
                and (not before or same_document(before, after)))
    if before is None:
        return False
    if kind == "document_new":
        if not after.get("document") or after.get("ui", {}).get("modal_open"):
            return False
        if after.get("document_count", 0) > before.get("document_count", 0):
            return True
        # Closing an old file and creating a new one can leave the count unchanged.
        # Compare the inventory; switching between already-open files is insufficient.
        if isinstance(before.get("documents"), list) and isinstance(after.get("documents"), list):
            return after["document"] in set(after["documents"]) - set(before["documents"])
        return False
    if not same_document(before, after):
        return False
    previous = rectangles(before)
    if kind == "rectangle_created":
        return any(key not in previous and inside(item["bounds"], after["artboard"])
                   for key, item in current.items())
    if kind == "duplicated":
        return any(key not in previous and any(
            old_key in current and near(old["bounds"], current[old_key]["bounds"])
            and near([item["bounds"][2]-item["bounds"][0], item["bounds"][1]-item["bounds"][3]],
                     [old["bounds"][2]-old["bounds"][0], old["bounds"][1]-old["bounds"][3]])
            for old_key, old in previous.items()) for key, item in current.items())
    if kind == "moved":
        return any(key in previous and translated(previous[key], item)
                   and inside(item["bounds"], after["artboard"]) for key, item in current.items())
    if kind == "fill_changed":
        return any(key in previous and item.get("fill") and item.get("selected")
                   and item["fill"] != previous[key].get("fill") for key, item in current.items())
    if kind == "undo":
        if not undo_target:
            # After an app restart the old mutation snapshot is unavailable.
            # Require the observed Undo shortcut AND an actual translation back,
            # with the same objects and fills; the shortcut alone is insufficient.
            return ("ctrl+z" in shortcuts and set(current) == set(previous)
                    and any(translated(previous[key], item) for key, item in current.items())
                    and all(previous[key].get("fill") == item.get("fill") for key, item in current.items()))
        if not same_document(undo_target, after):
            return False
        target = rectangles(undo_target)
        return (set(target) == set(current) and set(current) == set(previous)
                and any(not near(previous[key]["bounds"], item["bounds"]) for key, item in current.items())
                and all(near(target[key]["bounds"], item["bounds"])
                        and target[key].get("fill") == item.get("fill") for key, item in current.items()))
    if kind == "composition_changed":
        return valid_composition(after, rule) and any(
            key in previous and translated(previous[key], item) for key, item in current.items())
    old_view, view = before.get("view", {}), after.get("view", {})
    old_zoom, zoom = old_view.get("zoom", 0), view.get("zoom", 0)
    if kind == "zoom_in":
        return zoom > old_zoom + .001
    if kind == "zoom_out":
        return 0 < zoom < old_zoom - .001
    if kind == "pan":
        old_bounds, bounds = old_view.get("bounds", []), view.get("bounds", [])
        if len(old_bounds) != 4 or len(bounds) != 4:
            return False
        same_viewport_size = near([old_bounds[2]-old_bounds[0], old_bounds[1]-old_bounds[3]],
                                  [bounds[2]-bounds[0], bounds[1]-bounds[3]], 1)
        return (math.isclose(zoom, old_zoom, abs_tol=.001)
                and same_viewport_size
                and len(view.get("center", [])) == 2 and len(old_view.get("center", [])) == 2
                and not near(view["center"], old_view["center"], 1))
    if kind == "fit_artboard":
        bounds, board = view.get("bounds"), after.get("artboard")
        if not bounds or not board or not inside(board, bounds, 2):
            return False
        wr = (board[2]-board[0]) / max(1, bounds[2]-bounds[0])
        hr = (board[1]-board[3]) / max(1, bounds[1]-bounds[3])
        changed = not near(view.get("bounds", []), old_view.get("bounds", []))
        return max(wr, hr) >= .65 and ("ctrl+0" in shortcuts or changed)
    return False
