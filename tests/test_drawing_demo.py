"""Drawing guidance uses verified artboard coordinates and cannot complete exercises."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt

from dydact.course.drawing import rectangle_demo, overlap
from dydact.course.model import CourseStep, Lesson
from dydact.course.session import Event, SessionController
from dydact.course.ui_state import viewport_candidates
from dydact.overlay.drawing import DrawingOverlay
from dydact.vision.coords import Rect
from test_narration import APP, FakeActivity, FakeBox, FakeGuide, FakeSpeech


MONITOR = dict(left=100, top=50, width=1200, height=900)


def document():
    return dict(document="practice", artboard=[0, 600, 800, 0], paths=[],
                view=dict(bounds=[-100, 700, 900, -50]),
                ui=dict(known=True, viewports=[[200, 150, 1000, 750]], active_viewport=[200, 150, 1000, 750]))


class DrawingPlacementTests(unittest.TestCase):
    def test_rectangle_is_inside_visible_artboard_in_monitor_relative_pixels(self):
        target = rectangle_demo(document(), MONITOR)
        self.assertIsNotNone(target)
        self.assertGreater(target.x, 200)
        self.assertGreater(target.y, 200)
        self.assertLess(target.x+target.w, 1000)
        self.assertLess(target.y+target.h, 800)

    def test_pan_and_zoom_recompute_position_instead_of_using_fixed_screen_points(self):
        state = document()
        first = rectangle_demo(state, MONITOR)
        state["view"]["bounds"] = [0, 650, 1000, -100]
        moved = rectangle_demo(state, MONITOR)
        self.assertIsNotNone(moved)
        self.assertNotEqual(first, moved)
        state["view"]["bounds"] = [100, 500, 600, 125]
        zoomed = rectangle_demo(state, MONITOR)
        self.assertIsNotNone(zoomed)
        self.assertNotEqual(moved, zoomed)

    def test_unknown_or_ambiguous_viewport_never_guesses_a_canvas_position(self):
        state = document()
        state["ui"].pop("active_viewport")
        state["ui"]["viewports"].append([300, 100, 500, 375])
        self.assertIsNone(rectangle_demo(state, MONITOR))
        state["ui"] = dict(known=False)
        self.assertIsNone(rectangle_demo(state, MONITOR))

    def test_offscreen_artboard_and_inconsistent_view_geometry_are_rejected(self):
        state = document()
        state["artboard"] = [2000, 600, 2800, 0]
        self.assertIsNone(rectangle_demo(state, MONITOR))
        state = document()
        state["view"]["bounds"] = [0, 100, 100, 0]
        self.assertIsNone(rectangle_demo(state, MONITOR))

    def test_dialog_or_popup_stops_demonstration(self):
        for key in ("focused_popup", "modal_open", "menu_active"):
            state = document()
            state["ui"][key] = True
            self.assertIsNone(rectangle_demo(state, MONITOR))

    def test_existing_artwork_and_lesson_card_are_avoided(self):
        state = document()
        first = rectangle_demo(state, MONITOR)
        other = rectangle_demo(state, MONITOR, [Rect(first.x-20, first.y-45, first.w+50, first.h+75)])
        self.assertIsNotNone(other)
        self.assertFalse(overlap(first, other))
        state["paths"] = [dict(bounds=[0, 600, 800, 0])]
        self.assertIsNone(rectangle_demo(state, MONITOR))

    def test_native_viewport_requires_verified_container_geometry(self):
        nodes = [dict(handle=1, class_name="OWL.Document", box=[100, 100, 1020, 800]),
                 dict(handle=2, class_name="DroverLord - Window Class", box=[100, 100, 1000, 750]),
                 dict(handle=3, class_name="DroverLord - Window Class", box=[110, 110, 1000, 750])]
        self.assertEqual(viewport_candidates(nodes), [dict(container=1, box=[100, 100, 1000, 750])])
        self.assertEqual(viewport_candidates(nodes[1:]), [])

    def test_high_dpi_caption_and_cursor_margins_are_reserved_inside_artboard(self):
        target = rectangle_demo(document(), {**MONITOR, "dpr": 2.})
        self.assertIsNotNone(target)
        self.assertGreaterEqual(target.y-84, 216)
        self.assertLessEqual(target.x-36+max(target.w+90, 340), 984)


class DrawingSessionTests(unittest.TestCase):
    def setUp(self):
        self.session = SessionController()
        self.lesson = Lesson("draw", "Draw", "", (CourseStep("try", "Draw a rectangle.", completion={"kind":"rectangle_created"}),))
        self.session.dispatch(Event("start", data=(self.lesson, 0)))

    def test_document_geometry_only_requests_demo_and_never_accepts_action(self):
        commands = self.session.dispatch(Event("demo_snapshot", self.session.state.generation, document()))
        self.assertEqual([command.kind for command in commands], ["demo_document"])
        self.assertFalse(self.session.state.accepted)
        self.assertEqual(self.session.state.index, 0)

    def test_drag_hides_demo_and_replay_requests_fresh_geometry(self):
        generation = self.session.state.generation
        self.assertEqual([c.kind for c in self.session.dispatch(Event("action_started", generation))], ["stop_demo"])
        self.assertEqual(self.session.dispatch(Event("demo_snapshot", generation, document())), ())
        commands = self.session.dispatch(Event("replay"))
        self.assertIn("refresh_demo", [command.kind for command in commands])
        self.assertFalse(self.session.state.demo_suppressed)

    def test_old_geometry_after_pause_or_skip_cannot_show_demo(self):
        old = self.session.state.generation
        self.session.dispatch(Event("pause"))
        self.assertEqual(self.session.dispatch(Event("demo_snapshot", old, document())), ())
        self.session.dispatch(Event("resume"))
        self.assertEqual(self.session.dispatch(Event("demo_snapshot", old, document())), ())
        self.session.dispatch(Event("next"))
        self.assertEqual(self.session.dispatch(Event("demo_snapshot", self.session.state.generation, document())), ())


class DrawingSurfaceTests(unittest.TestCase):
    def test_same_target_does_not_restart_animation_and_clear_stops_it(self):
        now = [0.]
        overlay = DrawingOverlay(clock=lambda: now[0])
        self.addCleanup(overlay.close)
        with patch("dydact.overlay.drawing.exclude_from_capture"), patch("dydact.overlay.drawing._force_topmost"):
            target = Rect(200, 200, 150, 100)
            overlay.demonstrate(target)
            self.assertTrue(overlay._anim.isActive())
            now[0] = 1.
            overlay.demonstrate(target)
            self.assertEqual(overlay.started, 0.)
            overlay.clear()
            self.assertIsNone(overlay.target)
            self.assertFalse(overlay._anim.isActive())
            self.assertTrue(overlay.windowFlags() & Qt.WindowTransparentForInput)
            self.assertTrue(overlay.windowFlags() & Qt.WindowDoesNotAcceptFocus)

    def test_course_adapter_maps_geometry_and_stops_demo_on_real_drag(self):
        from dydact.course.runner import CourseRunner
        from dydact.uigraph.graph import UIGraph
        from pathlib import Path
        from tempfile import TemporaryDirectory
        box, guide, activity, drawing = FakeBox(), FakeGuide(), FakeActivity(), Mock()
        guide.cap = SimpleNamespace(monitor=MONITOR)
        with TemporaryDirectory() as folder, patch("dydact.course.progress.PROGRESS_FILE", Path(folder)/"progress.json"), \
                patch("dydact.course.runner.CourseSpeech", FakeSpeech):
            runner = CourseRunner(box, guide, UIGraph.load(), activity=activity, drawing=drawing)
            self.addCleanup(box.course_page.close)
            self.addCleanup(runner.stop)
            runner._on_mode("course")
            runner.start()
            index = next(i for i, step in enumerate(runner.lesson.steps) if step.completion.get("kind") == "rectangle_created")
            runner._move(index)
            drawing.reset_mock()
            activity.document_observed.emit(runner._render_token, document())
            drawing.show_canvas_demonstration.assert_called_once()
            activity.interaction_started.emit(runner._render_token)
            drawing.clear_drawing.assert_called_once()
            drawing.reset_mock()
            activity.document_observed.emit(runner._render_token, document())
            drawing.show_canvas_demonstration.assert_not_called()

    def test_drawing_replay_is_available_while_voice_is_muted(self):
        box = FakeBox()
        self.addCleanup(box.course_page.close)
        page = box.course_page
        page.set_state("Draw", "Step 1", "Drag a rectangle", (0, 1), False, "Next")
        page.mute_btn.setChecked(True)
        self.assertFalse(page.replay_btn.isEnabled())
        page.set_drawing(True)
        self.assertTrue(page.replay_btn.isEnabled())
        page.set_paused(True)
        self.assertFalse(page.replay_btn.isEnabled())
