"""Capability dispatch and stable verification; no Qt, app APIs, clocks or files."""
from dataclasses import dataclass
import json

from .contracts import CanvasAdapter, DemoPlan, Evidence, Result, Status

_adapters: dict[str, CanvasAdapter] = {}


def register(adapter: CanvasAdapter):
    if not adapter.app_id or adapter.app_id in _adapters:
        raise ValueError(f'Canvas adapter already registered or unnamed: {adapter.app_id!r}')
    _adapters[adapter.app_id] = adapter


def adapter_for(app_id: str) -> CanvasAdapter | None:
    # Explicit built-in registration; external app packages can call register().
    # Never construct an import path or execute code from a lesson file.
    if app_id == 'illustrator' and app_id not in _adapters:
        from ..apps.illustrator.canvas.adapter import IllustratorCanvas
        _adapters.setdefault(app_id, IllustratorCanvas())
    return _adapters.get(app_id)


def evaluate(app_id: str, rule: dict, evidence: Evidence, *, _depth=0, _budget=None) -> Result:
    budget = _budget if _budget is not None else [64]
    budget[0] -= 1
    if _depth > 6 or budget[0] < 0 or not isinstance(rule, dict):
        return Result(Status.UNSUPPORTED, 'This canvas condition is invalid or too complex.')
    adapter = adapter_for(app_id)
    if evidence.app_id and evidence.app_id != app_id:
        return Result(Status.UNAVAILABLE, 'This observation belongs to another application.')
    operators = [key for key in ('all', 'any') if key in rule]
    if operators:
        if len(operators) != 1 or 'kind' in rule:
            return Result(Status.UNSUPPORTED, 'Choose one canvas condition operator.')
        operator = operators[0]
        children = rule[operator]
        if not isinstance(children, list) or not 1 <= len(children) <= 16:
            return Result(Status.UNSUPPORTED, 'A canvas condition needs a small list of checks.')
        results = [evaluate(app_id, child, evidence, _depth=_depth+1, _budget=budget) for child in children]
        if budget[0] < 0:
            return Result(Status.UNSUPPORTED, 'This canvas condition is too complex.')
        if operator == 'all':
            if all(result.satisfied for result in results):
                return Result(Status.SATISFIED)
            for status in (Status.UNSUPPORTED, Status.UNAVAILABLE, Status.WAITING):
                failed = next((result for result in results if result.status == status), None)
                if failed is not None:
                    return failed
        else:
            if any(result.satisfied for result in results):
                return Result(Status.SATISFIED)
            for status in (Status.WAITING, Status.UNAVAILABLE, Status.UNSUPPORTED):
                failed = next((result for result in results if result.status == status), None)
                if failed is not None:
                    return failed
    if adapter is None or rule.get('kind') not in adapter.outcomes:
        return Result(Status.UNSUPPORTED, 'Automatic checking is unavailable for this action in this app.')
    try:
        return adapter.evaluate(rule, evidence)
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return Result(Status.UNAVAILABLE, 'The observation lacks the data needed for this check.')


@dataclass(frozen=True)
class Verification:
    result: Result
    candidate: str | None = None
    complete: bool = False


def verify(app_id: str, rule: dict, candidate: str | None, evidence: Evidence) -> Verification:
    result = evaluate(app_id, rule, evidence)
    if not result.satisfied:
        return Verification(result)  # Unknown/unsupported/error breaks stability.
    try:
        signature = json.dumps({'app': app_id, 'rule': rule, 'baseline': evidence.before,
                                'current': evidence.after}, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError):
        return Verification(Result(Status.UNAVAILABLE, 'This observation cannot be compared reliably.'))
    return Verification(result, signature, signature == candidate)


def demonstration_for(app_id, rule, authored=None):
    """Only the legacy rectangle lesson gets an inferred demo during migration."""
    if authored:
        return authored
    adapter = adapter_for(app_id)
    return adapter.default_demonstration(rule) if adapter and hasattr(adapter, 'default_demonstration') else {}


def demonstration_problems(app_id, spec):
    if not isinstance(spec, dict):
        return ['demonstration must be an object']
    if not spec:
        return []
    adapter = adapter_for(app_id)
    if adapter is None or spec.get('kind') not in adapter.demonstrations:
        return ['this app does not support the requested canvas demonstration']
    if set(spec) - {'kind', 'surface', 'caption'}:
        return ['unknown canvas demonstration option']
    if spec.get('surface', 'active') not in adapter.surfaces:
        return ['unknown canvas demonstration surface']
    if 'caption' in spec and (not isinstance(spec['caption'], str) or not spec['caption'].strip() or len(spec['caption']) > 80):
        return ['demonstration caption must be short nonempty text']
    return []


def plan_demo(app_id, spec, state, monitor, occlusions=()):
    """An unavailable/invalid presentation never prevents a learner from working."""
    adapter = adapter_for(app_id)
    if not adapter or not spec or demonstration_problems(app_id,spec):
        return None
    try:
        plan = adapter.plan(spec,state,monitor,occlusions)
        if not isinstance(plan,DemoPlan):
            return None
        box = plan.bounds
        if box.x < 0 or box.y < 0 or box.x+box.w > monitor['width'] or box.y+box.h > monitor['height']:
            return None
        return plan
    except (KeyError,TypeError,ValueError,ArithmeticError):
        return None


def condition_problems(app_id, rule, *, _depth=0, _budget=None):
    budget = _budget if _budget is not None else [64]
    budget[0] -= 1
    if not isinstance(rule, dict):
        return ['completion must be an object']
    if _depth > 6 or budget[0] < 0:
        return ['canvas condition is too complex']
    if not rule:
        return [] if _depth == 0 else ['nested canvas condition is empty']
    operators = [key for key in ('all','any') if key in rule]
    if operators:
        if len(operators) != 1 or set(rule)-{operators[0],'baseline_previous'}:
            return ['a composite completion needs exactly one of all/any and optional baseline_previous']
        children = rule[operators[0]]
        if not isinstance(children,list) or not 1 <= len(children) <= 16:
            return ['a composite completion needs 1 to 16 conditions']
        if 'baseline_previous' in rule and type(rule['baseline_previous']) is not bool:
            return ['baseline_previous must be true or false']
        errors = []
        for child in children:
            errors.extend(condition_problems(app_id,child,_depth=_depth+1,_budget=budget))
        return errors
    adapter = adapter_for(app_id)
    if adapter is None or rule.get('kind') not in adapter.outcomes:
        return ['this app does not support the requested canvas outcome']
    return adapter.validate(rule)


def is_mutation(app_id, rule, evidence):
    for operator in ('all','any'):
        if operator in rule:
            return any(is_mutation(app_id,child,evidence) for child in rule[operator])
    adapter = adapter_for(app_id)
    return bool(adapter and rule.get('kind') in adapter.mutations and evaluate(app_id,rule,evidence).satisfied)


def capabilities(app_id):
    adapter = adapter_for(app_id)
    if adapter is None:
        return {'app': app_id, 'available': False, 'outcomes': [], 'demonstrations': [], 'surfaces': []}
    return {'app': app_id, 'available': True, 'conditions': ['all', 'any'], 'outcomes': sorted(adapter.outcomes),
            'demonstrations': sorted(adapter.demonstrations), 'surfaces': sorted(adapter.surfaces),
            'limits': getattr(adapter, 'limits', {})}
