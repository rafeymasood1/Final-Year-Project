"""Canvas checks, demonstrations and an unrelated scene model share one engine."""
from copy import deepcopy
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtCore import Qt

from dydact.canvas import engine
from dydact.canvas.contracts import CanvasLayout, DemoPlan, Evidence, Result, Status
from dydact.canvas.gestures import gesture
from dydact.course.activity import ActivityMonitor
from dydact.course.input import ShortcutWatcher, mouse
from dydact.course.model import CourseStep, Lesson, lesson_revision, problems
from dydact.course.session import Event, Phase, SessionController, Snapshot
from dydact.overlay.drawing import DrawingOverlay
from dydact.vision.coords import Rect
import test_course_checks as checks
import test_drawing_demo as drawing
import test_narration as fixtures


class SceneAdapter:
    """Test double, not a Blender integration: its data is camera quaternions."""
    app_id = 'test_scene_canvas'
    outcomes = frozenset({'view_orbited'})
    demonstrations = frozenset({'orbit'})
    surfaces = frozenset({'viewport_3d'})
    mutations = frozenset()

    def validate(self, rule):
        return [] if rule.get('kind') in self.outcomes else ['unsupported scene outcome']

    def evaluate(self, rule, evidence):
        if evidence.after is None:
            return Result(Status.UNAVAILABLE, 'Scene observation unavailable.')
        changed = (evidence.before and evidence.before['scene'] == evidence.after['scene']
                   and evidence.before['camera_quaternion'] != evidence.after['camera_quaternion'])
        return Result(Status.SATISFIED if changed else Status.WAITING)

    def plan(self, demonstration, state, monitor, occlusions=()):
        return gesture('orbit', self.layout(state, monitor).surface, 'Orbit the view')

    def layout(self, state, monitor):
        return CanvasLayout(Rect(100,100,400,300))

    def advice(self, rule, evidence):
        return ''

    def probe_advice(self, error):
        return 'Return to your scene.'

    def make_observer(self):
        raise AssertionError('The pure engine must not start a real application or observer')


class CanvasEngineTests(TestCase):
    def test_results_distinguish_waiting_unavailable_and_unsupported(self):
        rule = {'kind':'rectangle_created'}
        self.assertEqual(engine.evaluate('illustrator',rule,Evidence(None,None)).status, Status.UNAVAILABLE)
        self.assertEqual(engine.evaluate('illustrator',rule,Evidence(checks.document(),checks.document())).status, Status.WAITING)
        self.assertEqual(engine.evaluate('illustrator',{'kind':'extrude_mesh'},Evidence(None,{})).status, Status.UNSUPPORTED)
        self.assertEqual(engine.evaluate('unknown_app',rule,Evidence(None,{})).status, Status.UNSUPPORTED)

    def test_cross_app_and_incomplete_observations_cannot_complete(self):
        rule = {'kind':'rectangle_created'}
        before, after = checks.document(), checks.document(2)
        first = engine.verify('illustrator',rule,None,Evidence(before,after))
        self.assertTrue(first.result.satisfied)
        wrong = engine.verify('illustrator',rule,first.candidate,Evidence(before,after,app_id='other'))
        self.assertFalse(wrong.complete)
        self.assertIsNone(wrong.candidate)
        truncated = engine.verify('illustrator',rule,first.candidate,Evidence(before,dict(after,truncated=True)))
        self.assertIsNone(truncated.candidate)
        self.assertFalse(engine.verify('illustrator',rule,truncated.candidate,Evidence(before,after)).complete)

    def test_changed_baseline_breaks_stability_even_with_same_current_state(self):
        rule = {'kind':'rectangle_created'}
        before, after = checks.document(), checks.document(3)
        first = engine.verify('illustrator',rule,None,Evidence(before,after))
        self.assertFalse(engine.verify('illustrator',rule,first.candidate,Evidence(checks.document(2),after)).complete)

    def test_bad_provider_payload_is_unavailable_instead_of_a_crash(self):
        result = engine.evaluate('illustrator',{'kind':'rectangle_created'},Evidence(checks.document(), {'paths':None}))
        self.assertEqual(result.status, Status.UNAVAILABLE)

    def test_unknown_app_does_not_launch_illustrator_observer(self):
        with patch('dydact.course.probe_client.ProbeClient', side_effect=AssertionError('wrong app')):
            monitor = ActivityMonitor('unregistered_canvas_app')
            try:
                self.assertFalse(monitor.supported)
                self.assertIsNone(monitor._client)
            finally:
                monitor.close()

    def test_engine_and_builtin_capabilities_import_without_qt_or_app_apis(self):
        code = "import sys; from dydact.canvas.engine import capabilities; capabilities('illustrator'); assert 'PySide6' not in sys.modules; assert 'comtypes' not in sys.modules"
        result = subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_demonstrations_do_not_change_existing_progress_revision(self):
        step = CourseStep('try','Draw.',completion={'kind':'rectangle_created'})
        lesson = Lesson('x','X','',(step,))
        old = asdict(step)
        old.pop('demonstration')
        self.assertEqual(lesson_revision(lesson),sha256(json.dumps([old],sort_keys=True).encode()).hexdigest())
        self.assertEqual(lesson_revision(lesson),lesson_revision(replace(lesson,steps=(replace(step,demonstration={'kind':'rectangle_drag'}),))))


class NonRectanglePathTests(TestCase):
    def test_composed_conditions_share_one_baseline_and_stable_verification(self):
        before, after = checks.document(), checks.document(2)
        for path in after['paths']:
            path['rectangle'] = False
        rule = {'all':[{'kind':'path_created'},{'kind':'path_selected'}]}
        self.assertEqual(engine.condition_problems('illustrator',rule),[])
        evidence = Evidence(before,after)
        first = engine.verify('illustrator',rule,None,evidence)
        self.assertFalse(first.complete)
        self.assertTrue(engine.verify('illustrator',rule,first.candidate,evidence).complete)
        self.assertTrue(engine.is_mutation('illustrator',rule,evidence))
        for path in after['paths']:
            path['selected'] = False
        waiting = engine.verify('illustrator',rule,first.candidate,Evidence(before,after))
        self.assertEqual(waiting.result.status,Status.WAITING)
        self.assertIsNone(waiting.candidate)
        self.assertIn('Select your path',engine.adapter_for('illustrator').advice(rule,Evidence(before,after)))

    def test_alternatives_and_capability_validation(self):
        rule = {'any':[{'kind':'path_created'},{'kind':'path_selected'}]}
        state = checks.document()
        self.assertTrue(engine.evaluate('illustrator',rule,Evidence(state,state)).satisfied)
        self.assertFalse(engine.is_mutation('illustrator',rule,Evidence(state,state)))
        self.assertTrue(engine.condition_problems('illustrator',{'all':[]}))
        self.assertTrue(engine.condition_problems('illustrator',{'all':[{'kind':'mesh_extruded'}]}))
        deep = {'kind':'path_created'}
        for _ in range(8):
            deep = {'all':[deep]}
        self.assertTrue(engine.condition_problems('illustrator',deep))
        self.assertEqual(engine.evaluate('illustrator',deep,Evidence(state,state)).status,Status.UNSUPPORTED)

    def test_freeform_path_creation_selection_move_and_fill(self):
        before, after = checks.document(), checks.document(2)
        for state in (before,after):
            for path in state['paths']:
                path['rectangle'] = False
        self.assertTrue(engine.evaluate('illustrator',{'kind':'path_created'},Evidence(before,after)).satisfied)
        self.assertFalse(engine.evaluate('illustrator',{'kind':'rectangle_created'},Evidence(before,after)).satisfied)
        self.assertTrue(engine.evaluate('illustrator',{'kind':'path_selected'},Evidence(before,after)).satisfied)
        after = deepcopy(before)
        after['paths'][0]['bounds'] = [40,400,120,300]
        self.assertTrue(engine.evaluate('illustrator',{'kind':'path_moved'},Evidence(before,after)).satisfied)
        after['paths'][0]['fill'] = 'rgb:0,255,0'
        self.assertTrue(engine.evaluate('illustrator',{'kind':'path_fill_changed'},Evidence(before,after)).satisfied)

    def test_path_creation_needs_a_new_identity_and_a_complete_document(self):
        state = checks.document()
        self.assertFalse(engine.evaluate('illustrator',{'kind':'path_created'},Evidence(state,state)).satisfied)
        self.assertEqual(engine.evaluate('illustrator',{'kind':'path_created'},Evidence(state,dict(state,truncated=True))).status,Status.UNAVAILABLE)


class AlternateAppTests(TestCase):
    def test_scene_rotation_uses_same_lesson_session_without_illustrator_data(self):
        adapter = SceneAdapter()
        with patch.dict(engine._adapters, {adapter.app_id:adapter}):
            step = CourseStep('try','Orbit the view.',completion={'kind':'view_orbited'},
                demonstration={'kind':'orbit','surface':'viewport_3d'})
            lesson = Lesson('orbit','Orbit','',(step,),app=adapter.app_id)
            self.assertEqual(problems(lesson,lambda _:True), [])
            session = SessionController(adapter.app_id)
            session.dispatch(Event('voice',data=False))
            session.dispatch(Event('start',data=(lesson,0)))
            before = {'scene':'example','camera_quaternion':[1,0,0,0]}
            after = {'scene':'example','camera_quaternion':[.7,0,.7,0]}
            generation = session.state.generation
            commands = session.dispatch(Event('demo_snapshot',generation,after))
            self.assertEqual([c.kind for c in commands],['demo_document'])
            self.assertFalse(session.state.accepted)
            plan = adapter.plan(step.demonstration,after,{},())
            self.assertEqual(plan.kind,'path')
            self.assertGreater(len(plan.points),2)
            sample = Snapshot(before,after,app_id=adapter.app_id)
            session.dispatch(Event('snapshot',generation,sample))
            self.assertFalse(session.state.accepted)
            session.dispatch(Event('snapshot',generation,sample))
            self.assertTrue(session.state.accepted)

    def test_unsupported_scene_outcome_enters_recovery_instead_of_waiting_forever(self):
        session = SessionController('unregistered_canvas_app')
        lesson = Lesson('x','X','',(CourseStep('try','Work.',completion={'kind':'unknown'}),))
        session.dispatch(Event('start',data=(lesson,0)))
        commands = session.dispatch(Event('snapshot',session.state.generation,Snapshot(None,{})))
        self.assertEqual(session.state.phase,Phase.RECOVERING)
        self.assertIn('recovery',[c.kind for c in commands])


class CanvasPresentationTests(TestCase):
    def test_middle_drag_blocks_observation_until_all_buttons_release(self):
        watcher = ShortcutWatcher([])
        presses, clicks = [], []
        watcher.pointer_pressed.connect(lambda: presses.append(True))
        watcher.pointer_pressed_at.connect(lambda *args: clicks.append(args))
        watcher.arm(7, '')
        watcher._click(10, 20, mouse.Button.middle, True)
        self.assertTrue(watcher.mouse_down)
        self.assertEqual(len(presses), 1)
        self.assertEqual(clicks, [])
        watcher._click(10, 20, mouse.Button.left, True)
        watcher._click(10, 20, mouse.Button.left, False)
        self.assertTrue(watcher.mouse_down)
        self.assertEqual(clicks, [(7, 10.0, 20.0)])
        watcher._click(10, 20, mouse.Button.middle, False)
        self.assertFalse(watcher.mouse_down)
        self.assertEqual(watcher.serial, 4)

    def test_invalid_demo_mapping_is_suppressed_without_breaking_the_session(self):
        adapter = SceneAdapter()
        spec = {'kind':'orbit','surface':'viewport_3d'}
        with patch.dict(engine._adapters, {adapter.app_id:adapter}):
            self.assertIsNotNone(engine.plan_demo(adapter.app_id,spec,{},dict(width=1000,height=800)))
            self.assertIsNone(engine.plan_demo(adapter.app_id,spec,{},dict(width=200,height=200)))
            self.assertIsNone(engine.plan_demo(adapter.app_id,spec,{},{}))
            self.assertIsNone(engine.plan_demo(adapter.app_id,dict(spec,caption=''),{},dict(width=1000,height=800)))

    def test_pan_demo_uses_same_lifecycle_as_rectangle_demo(self):
        adapter = engine.adapter_for('illustrator')
        state = drawing.document()
        spec = {'kind':'pan_drag','surface':'active_viewport'}
        plan = adapter.plan(spec,state,drawing.MONITOR)
        self.assertIsNotNone(plan)
        self.assertEqual(plan.kind,'path')
        session = SessionController()
        lesson = Lesson('pan','Pan','',(CourseStep('try','Pan.',completion={'kind':'pan'},demonstration=spec),))
        session.dispatch(Event('start',data=(lesson,0)))
        generation = session.state.generation
        session.dispatch(Event('action_started',generation))
        self.assertEqual(session.dispatch(Event('demo_snapshot',generation,state)),())
        self.assertIn('refresh_demo',[c.kind for c in session.dispatch(Event('replay'))])
        state['ui']['modal_open'] = True
        self.assertIsNone(adapter.plan(spec,state,drawing.MONITOR))

    def test_generic_path_renderer_is_click_through_and_draws_the_plan(self):
        overlay = DrawingOverlay(clock=lambda:1.)
        self.addCleanup(overlay.close)
        plan = gesture('orbit',Rect(100,150,240,180),'Orbit the view')
        with patch('dydact.overlay.drawing.exclude_from_capture'),patch('dydact.overlay.drawing._force_topmost'):
            overlay.demonstrate(plan)
            image = overlay.grab()
            self.assertGreater(image.width(),0)
            self.assertEqual(overlay.plan,plan)
            self.assertTrue(overlay.windowFlags() & Qt.WindowTransparentForInput)
            self.assertTrue(overlay.windowFlags() & Qt.WindowDoesNotAcceptFocus)

    def test_out_of_surface_or_nonfinite_gesture_is_rejected(self):
        with self.assertRaises(ValueError):
            DemoPlan('path',Rect(0,0,100,100),((10,10),(200,200)))
        self.assertIsNone(gesture('orbit',Rect(float('nan'),0,100,100)))
