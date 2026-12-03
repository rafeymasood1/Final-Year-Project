"""Compatibility entry points. New canvas checks dispatch through app capabilities.

Legacy imports keep working; Illustrator rule implementations live in its adapter.
"""
from ..apps.illustrator.canvas.rules import (KINDS, MUTATIONS, near, rectangles,
    same_document, inside, valid_composition, translated, popup_closed)
from ..canvas.contracts import Evidence
from ..canvas.engine import condition_problems, evaluate as canvas_evaluate


def rule_problems(rule, *, app="illustrator"):
    if not rule:
        return [] if isinstance(rule, dict) else ["completion must be an object"]
    if isinstance(rule, dict) and rule.get('kind') == 'shortcut':
        return [] if isinstance(rule.get('keys'), str) and rule['keys'] else ['completion keys must be a shortcut string']
    return condition_problems(app,rule)


def evaluate(rule, before, after, shortcuts=(), undo_target=None, *, app="illustrator"):
    if rule.get('kind') == 'shortcut':
        return rule.get('keys') in shortcuts
    return canvas_evaluate(app, rule, Evidence(before, after, frozenset(shortcuts), undo_target, app)).satisfied
