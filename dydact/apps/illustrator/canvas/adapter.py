"""Illustrator canvas capabilities. All Illustrator-specific semantics live here."""
from ....canvas.contracts import DemoPlan, Evidence, Result, Status
from ....canvas.gestures import gesture
from ....vision.coords import Rect
from . import rules, recovery
from .geometry import rectangle_demo, canvas_layout


class IllustratorCanvas:
    app_id = 'illustrator'
    outcomes = frozenset(rules.KINDS) - {'shortcut'}  # Shortcut evidence belongs to tapping.
    demonstrations = frozenset({'rectangle_drag', 'pan_drag'})
    surfaces = frozenset({'active', 'active_artboard', 'active_viewport'})
    mutations = frozenset(rules.MUTATIONS)
    limits = {'entity_types': ['path'], 'max_paths': 200, 'requires_artwork_uuid': True,
              'observer': 'read-only Illustrator COM/ExtendScript',
              'not_covered': ['text content', 'placed images', 'group structure', 'effects', '3D geometry']}

    def validate(self, rule):
        return rules.rule_problems(rule)

    def evaluate(self, rule, evidence):
        if rule.get('kind') != 'shortcut':
            if evidence.after is None or evidence.after.get('truncated'):
                return Result(Status.UNAVAILABLE, 'The practice document could not be checked completely.')
        passed = rules.evaluate(rule, evidence.before, evidence.after, evidence.shortcuts, evidence.undo_target)
        return Result(Status.SATISFIED if passed else Status.WAITING)

    def default_demonstration(self, rule):
        return {'kind':'rectangle_drag', 'surface':'active_artboard'} if rule.get('kind') == 'rectangle_created' else {}

    def plan(self, demonstration, state, monitor, occlusions=()):
        kind = demonstration.get('kind')
        if kind == 'rectangle_drag':
            bounds = rectangle_demo(state, monitor, occlusions)
            return DemoPlan('rectangle', bounds, caption=demonstration.get('caption', 'Watch the drag')) if bounds else None
        if kind == 'pan_drag':
            # Reuse conservative placement: correct active view, no dialogs,
            # no covered artwork or lesson controls, and DPI-safe caption margins.
            bounds = rectangle_demo(state, monitor, occlusions)
            return gesture('drag', bounds, demonstration.get('caption', 'Drag with Hand')) if bounds else None
        return None

    def advice(self, rule, evidence):
        for operator in ('all', 'any'):
            if operator in rule:
                from ....canvas.engine import evaluate
                if evaluate(self.app_id,rule,evidence).satisfied:
                    return ''
                for child in rule[operator]:
                    message = self.advice(child,evidence)
                    if message:
                        return message
                return ''
        return recovery.action_advice(rule, evidence.before, evidence.after, evidence.shortcuts, evidence.undo_target)

    def probe_advice(self, error):
        return recovery.probe_advice(error)

    def make_observer(self):
        # Existing bounded transport/COM probe stays intact during migration.
        from ....course.probe_client import ProbeClient
        return ProbeClient()

    def layout(self, state, monitor):
        return canvas_layout(state, monitor)
