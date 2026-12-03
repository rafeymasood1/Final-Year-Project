"""Qt adapter for the pure SessionController, plus catalog and progress-file IO.

Signals become events; commands update widgets or invoke services. Lesson files
are re-read on Start/Resume. Sequencing decisions belong in session.py.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from ..paths import CURRICULUM
from .hero import text_phrases
from .model import CourseError, Lesson, lesson_revision, load_lesson, problems
from .speech import CourseSpeech
from . import progress
from .activity import ActivityMonitor
from .session import Event, Phase, SessionController
from ..canvas.engine import adapter_for, plan_demo
from ..vision.coords import Rect

log = logging.getLogger(__name__)

CATALOG = CURRICULUM / "catalog.json"
ADVANCE_MS = 80           # brief acknowledgement for completed actions; concepts advance immediately
NEXT_LABEL = {"info": "Next", "try": "Continue", "do": "Skip"}


class CourseRunner(QObject):
    state_changed = Signal()

    def __init__(self, box, guide, graph, catalog_path: Path = CATALOG, presentation=None, activity=None, drawing=None, cue=None):
        super().__init__()
        self.box, self.guide, self.graph = box, guide, graph
        self.page = box.course_page
        self.presentation = presentation
        self.cue = cue
        self._cue_anchor = None
        self._cue_text = ""
        self._cue_document = None
        self.guide.course_cues = cue is not None
        self.drawing = drawing if drawing is not None else getattr(guide, "overlay", None)
        self.session = SessionController(app_id=graph.app)
        self.speech = CourseSpeech(self)
        self.page.replay_clicked.connect(self._replay)
        self.page.pause_clicked.connect(self.toggle_pause)
        self.page.check_again_clicked.connect(lambda: self._dispatch(Event('check_again')))
        self.page.narration_toggled.connect(self._toggle_narration)
        self.speech.status_changed.connect(self.page.set_voice_status)
        self.speech.session_finished.connect(self._speech_finished)
        box.folded.connect(self._folded)
        if self.presentation:
            self.speech.session_position.connect(lambda request, position, duration:
                                                 self._dispatch(Event("position", request, (position, duration))))
            self.speech.session_sentence.connect(lambda request, index: self._dispatch(Event("sentence", request, index)))
        self.catalog_path = Path(catalog_path)
        self.app_id = str(graph.app).strip().lower()
        self.activity = activity if activity is not None else ActivityMonitor(self.app_id, self)
        self.activity.managed = True
        self.activity.completed.connect(self._detected)
        self.activity.status_changed.connect(self._detection_status)
        self.activity.observed.connect(lambda request, sample: self._dispatch(Event("snapshot", request, sample)))
        self.activity.unavailable.connect(lambda request, text: self._dispatch(Event("detection_failed", request, text)))
        self.activity.invalidated.connect(lambda request: self._dispatch(Event("detection_reset", request)))
        self.activity.document_observed.connect(lambda request, state: self._dispatch(Event("demo_snapshot", request, state)))
        self.activity.document_observed.connect(lambda request, state: self._dispatch(Event("layout_snapshot", request, state)))
        self.activity.interaction_started.connect(lambda request: self._dispatch(Event("action_started", request)))
        self.activity.view_changed.connect(lambda request: self._dispatch(Event("view_changed", request)))
        self.activity.screen_observed.connect(lambda request, screen: self._dispatch(Event("screen_context", request, screen)))
        self.activity.startup_clicked.connect(lambda request, point: self._dispatch(Event("startup_clicked", request, point)))
        self.app_root = CURRICULUM / self.app_id
        self.catalog: dict = {}
        self.course_id = ""
        self.module_id = ""
        self.path: Path | None = None
        self.lesson: Lesson | None = None
        self.mode = ""
        self._session_positions = {}
        self._session_completed = set()
        self.app_title = self.app_id.title()

        box.mode_changed.connect(self._on_mode)
        self.page.next_clicked.connect(self.next)
        self.page.back_clicked.connect(self.back)
        self.page.restart_clicked.connect(self.start)
        self.page.finish_clicked.connect(self.finish)
        self.page.overview_clicked.connect(self.show_overview)
        self.page.begin_clicked.connect(lambda: self.start(resume=True))
        self.page.home.reset_lesson_clicked.connect(lambda: self.reset_progress(False))
        self.page.home.reset_course_clicked.connect(lambda: self.reset_progress(True))
        self.page.course_changed.connect(self._select_course)
        self.page.module_changed.connect(self._select_module)
        guide.session_route_finished.connect(self._route_finished)
        guide.session_status.connect(lambda request, status: self._dispatch(Event("guidance_" + status, request)))
        guide.session_context.connect(lambda request, context: self._dispatch(Event("guidance_context", request, context)))
        guide.session_target.connect(lambda request, target: self._dispatch(Event("guidance_target", request, target)))
        self._load_catalog()
        details_changed = getattr(box, "course_details_changed", None)
        if details_changed is not None:
            details_changed.connect(self._sync_cues)

    @property
    def i(self):
        return self.session.state.index

    @property
    def active(self):
        return self.session.state.active

    @property
    def _render_token(self):
        return self.session.state.generation

    @property
    def _auto_info(self):
        return self.session.state.auto_info

    @property
    def _step_accepted(self):
        return self.session.state.accepted

    @property
    def _waiting(self):
        state = self.session.state
        return self.graph.resolve(state.step.target) if state.step and state.step.type == "do" and not state.accepted else None

    def _dispatch(self, event):
        # State is committed before any command executes. Synchronous Qt replies
        # are queued so they cannot interleave with the rest of this command batch.
        self._events = getattr(self, "_events", [])
        self._events.append(event)
        if getattr(self, "_dispatching", False):
            return
        self._dispatching = True
        try:
            while self._events:
                commands = self.session.dispatch(self._events.pop(0))
                for command in commands:
                    self._execute(command)
        finally:
            self._dispatching = False
            self._sync_cues()
            self.state_changed.emit()

    def development_skip(self):
        """Temporary developer escape hatch; normal lesson controls stay unchanged."""
        if not self.active or self.session.state.step is None:
            return
        if self.speech.skip_sentence():
            self.state_changed.emit()
            return
        self.next()

    def _execute(self, command):
        state = self.session.state
        kind = command.kind
        if kind == "stop_effects":
            self._cue_anchor, self._cue_text = None, ""
            if self.cue:
                self.cue.clear()
                reset = getattr(self.box, "reset_course_details", None)
                if reset:
                    reset()
            self._screen_highlight(())
            if self.drawing:
                self.drawing.clear_drawing()
            if command.data == "step":
                self.activity.cancel()
            else:
                self.activity.suspend()
            self.speech.stop()
            if self.presentation:
                self.presentation.clear()
            if self.guide.target is not None:
                self.guide.clear()
        elif kind == "render":
            self._render()
        elif kind == "controls":
            if state.step and state.step.type == "info":
                self.page.set_next_visible(not state.auto_info)
        elif kind == "checkpoint":
            self._save_cursor()
        elif kind == "complete":
            self._complete()
        elif kind == "play":
            text = state.step.say if state.step else state.lesson.summary or "Well done!"
            self.speech.say(text, synchronized=bool(state.step and state.step.type == "info"), request_id=command.request)
        elif kind == "stop_speech":
            self.speech.stop()
        elif kind == "prepare":
            upcoming = state.lesson.steps[state.index+1:state.index+4]
            for step in upcoming:
                self.speech.prepare(step.say, synchronized=step.type == "info")
                for variant in step.screen_variants.values():
                    self.speech.prepare(variant["say"], synchronized=step.type == "info")
            if state.index+4 >= len(state.lesson.steps):
                self.speech.prepare(state.lesson.summary)
        elif kind == "observe":
            rule = state.step.completion
            if state.step.screen_context in ("new_document", "save"):
                rule = {**rule, "screen_context": state.step.screen_context}
            self.activity.arm(rule, command.request, repeat=bool(command.data), demonstration=state.demonstration)
        elif kind == "screen_highlight":
            self._screen_highlight(command.data)
        elif kind == "guidance_target":
            self._cue_anchor = command.data["rect"]
            self._cue_text = command.data["text"]
        elif kind == "layout_snapshot":
            self._cue_document = command.data
        elif kind == "highlight":
            self.guide.search(command.data, request_id=command.request)
        elif kind == "delay_advance":
            delay = 0 if state.step and state.step.type == "info" else ADVANCE_MS
            QTimer.singleShot(delay, lambda: self._dispatch(Event("advance_elapsed", command.request, command.data)))
        elif kind == "accept_action":
            self.activity.accept_result()
            self.page.set_detection_status("Detected. Finishing the explanation…" if state.speaking else "Detected.")
        elif kind == "detection_status":
            if command.data:
                self.page.set_detection_status(command.data)
        elif kind == 'recovery':
            self.page.set_detection_status(command.data)
            self.page.set_recovery(command.data)
        elif kind == 'recheck':
            self.page.set_detection_status('Checking Illustrator…')
            self.activity.recheck(command.request)
            if state.step.type == 'do':
                self.guide.clear()
                self.guide.search(state.step.target, request_id=command.request)
        elif kind == "pause":
            self._screen_highlight(())
            if self.drawing:
                self.drawing.clear_drawing()
            self.speech.stop()
            self.activity.pause()
            self.guide.clear()
            if self.presentation:
                self.presentation.clear()
            self.page.set_immersive(False)
            self.page.set_paused(True)
            self.page.set_hint("Paused. Resume restarts this step from the beginning.")
        elif kind == "voice":
            self.speech.set_enabled(command.data)
        elif kind == "present":
            self._present_step()
        elif kind == "static":
            if self.presentation:
                self.presentation.show_static()
        elif kind == "speech_result":
            if self.presentation:
                if not command.data or state.step is None:
                    self.presentation.show_static()
                elif state.step.type == "try":
                    self.presentation.settle()
        elif kind == "sentence":
            if self.presentation:
                self.presentation.sentence(command.data)
        elif kind == "position":
            if self.presentation:
                self.presentation.position(*command.data)
        elif kind == "stop_demo":
            if self.drawing:
                self.drawing.clear_drawing()
        elif kind == "refresh_demo":
            self.activity.refresh()
        elif kind == "demo_document":
            self._show_drawing(command.data)
        else:
            raise ValueError(f"Unknown session command: {kind}")

    def _screen_highlight(self, target):
        overlay = getattr(self.guide, "overlay", None)
        monitor = getattr(getattr(self.guide, "cap", None), "monitor", None)
        if getattr(self, "_screen_highlight_active", False):
            overlay.clear()
            self._screen_highlight_active = False
        if target and overlay is not None and monitor is not None:
            x, y, w, h = target
            rect = Rect(x-monitor["left"], y-monitor["top"], w, h)
            if rect.x >= 0 and rect.y >= 0 and rect.x+w <= monitor["width"] and rect.y+h <= monitor["height"]:
                overlay.show_box(rect)
                self._screen_highlight_active = True
        if self.cue:
            self._cue_anchor = Rect(*target) if target else None
            self._cue_text = ""

    def _sync_cues(self):
        if self.cue is None:
            return
        state = self.session.state
        compact = bool(state.active and state.step and state.step.type != "info"
                       and state.phase != Phase.RECOVERING)
        self.box.set_course_compact(compact)
        if (not compact or state.accepted or getattr(self.box, "_course_details", False)):
            self.cue.clear()
            return
        # Keep one visibility policy across preparation, playback and buffering.
        # Targeted action labels stay visible; practice text waits for narration.
        waiting_for_voice = state.speaking or (state.screen_pending and state.voice_enabled)
        if waiting_for_voice and self._cue_anchor is None:
            self.cue.clear()
            return
        screen = getattr(self.box, "_screen", None)
        monitor = getattr(getattr(self.guide, "cap", None), "monitor", None)
        if screen is None or monitor is None:
            self.cue.clear()
            return
        dpr, origin = screen.devicePixelRatio(), screen.geometry()
        def logical(rect):
            return Rect(origin.x()+(rect.x-monitor["left"])/dpr,
                        origin.y()+(rect.y-monitor["top"])/dpr, rect.w/dpr, rect.h/dpr)
        target = None
        if self._cue_anchor:
            # Guide icon bounds are monitor-relative; startup controls are global.
            r = self._cue_anchor
            physical = r if state.screen_target else Rect(r.x+monitor["left"], r.y+monitor["top"], r.w, r.h)
            target = logical(physical)
        adapter = adapter_for(self.app_id)
        layout = adapter.layout(self._cue_document or {}, monitor) if adapter else None
        def local_logical(rect):
            return logical(Rect(rect.x+monitor['left'], rect.y+monitor['top'], rect.w, rect.h))
        canvas = local_logical(layout.surface) if layout and layout.surface else None
        obstacles = [local_logical(item) for item in layout.obstacles] if layout else []
        text = self._cue_text or state.step.instruction
        if state.screen_pending and target is None:
            text = "Finding the next control…"
        self.cue.present(text, target=target, canvas=canvas, obstacles=obstacles)

    def _show_drawing(self, document):
        if self.drawing is None:
            return
        monitor = getattr(getattr(self.guide, "cap", None), "monitor", None)
        if monitor is None:
            self.drawing.clear_drawing()
            return
        occlusions = []
        screen = getattr(self.box, "_screen", None)
        if screen and self.box.isVisible():
            geometry, origin, dpr = self.box.frameGeometry(), screen.geometry(), screen.devicePixelRatio()
            occlusions.append(Rect((geometry.x()-origin.x())*dpr, (geometry.y()-origin.y())*dpr,
                                   geometry.width()*dpr, geometry.height()*dpr))
        plan = plan_demo(self.app_id, self.session.state.demonstration, document,
                         {**monitor, "dpr": screen.devicePixelRatio() if screen else 1.}, occlusions)
        if plan is None:
            self.drawing.clear_drawing()
        else:
            self.drawing.show_canvas_demonstration(plan)

    def _load_catalog(self):
        """Resolve the active app from contexts.json's UIGraph, then expose its catalog."""
        try:
            data = json.loads(self.catalog_path.read_text(encoding="utf-8"))
            apps = data["apps"]
            app = apps[self.app_id]
            if not isinstance(app, dict):
                raise ValueError(f"catalog entry for {self.app_id!r} must be an object")
            courses = app["courses"]
            if not isinstance(courses, dict) or not courses:
                raise ValueError("the app has no courses")
            if any(not isinstance(course, dict) for course in courses.values()):
                raise ValueError("each course entry must be an object")
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            detail = f"Could not load curriculum for {self.app_id or 'the active app'}: {e}"
            log.error(detail)
            self.page.set_state("Course mode", "", "No course is available for this app.",
                                (0, 1), False, "Retry")
            self.page.set_hint(detail, "error")
            return

        self.catalog = courses
        self.app_title = app.get("title", self.app_id.title())
        self.page.set_catalog(
            app.get("title", self.app_id.title()),
            [(course_id, course.get("title", course_id.title()))
             for course_id, course in courses.items()],
        )
        self._select_course(str(next(iter(courses))))

    def _select_course(self, course_id: str):
        self.stop()
        course = self.catalog.get(course_id)
        if course is None:
            return
        self.course_id = course_id
        modules = course.get("modules", [])
        if not isinstance(modules, list):
            modules = []
        valid_modules = [module for module in modules
                         if isinstance(module, dict) and module.get("id")]
        self.page.set_modules([
            (str(module["id"]), str(module.get("title", module["id"].title())))
            for module in valid_modules
        ])
        if not valid_modules:
            self.path = None
            self.page.set_state(course.get("title", course_id), "", "This course has no modules.",
                                (0, 1), False, "Start", False)
            return
        saved = progress.load()
        last = saved.get("last_lesson", "")
        resumable = next((str(m["id"]) for m in valid_modules
                          if self._key(str(m["id"])) == last
                          and last in saved.get("positions", {})), None)
        recommended = next((str(m["id"]) for m in valid_modules
                            if self._key(str(m["id"])) not in saved.get("completed", [])), None)
        self._select_module(resumable or recommended or str(valid_modules[0]["id"]))

    def _select_module(self, module_id: str):
        self.stop()
        course = self.catalog.get(self.course_id, {})
        module = next((item for item in course.get("modules", [])
                       if isinstance(item, dict) and str(item.get("id")) == module_id), None)
        if module is None:
            return
        lesson_rel = module.get("lesson")
        if not isinstance(lesson_rel, str) or not lesson_rel:
            self.path = None
            self.page.set_state(module.get("title", module_id), "", "This module has no lesson file.",
                                (0, 1), False, "Retry", False)
            return
        candidate = (self.app_root / lesson_rel).resolve()
        try:
            candidate.relative_to(self.app_root.resolve())
        except ValueError:
            self.path = None
            self.page.set_state(module.get("title", module_id), "", "The lesson path is outside this app's curriculum.",
                                (0, 1), False, "Retry", False)
            return
        self.module_id = module_id
        self.path = candidate
        self.lesson = None
        self.page.module_selector.blockSignals(True)
        self.page.module_selector.setCurrentIndex(self.page.module_selector.findData(module_id))
        self.page.module_selector.blockSignals(False)
        self.show_overview()

    def _key(self, module_id=None):
        return f"{self.app_id}/{self.course_id}/{module_id or self.module_id}"

    def reset_progress(self, whole_course=False):
        if not self.page.on_home:
            return
        scope = f"{self.app_id}/{self.course_id}" if whole_course else self._key()
        try:
            progress.reset(scope, whole_course=whole_course)
        except OSError:
            log.exception("Could not reset course progress")
            self.page.home.show_reset_error()
            return
        matches = lambda key: key.startswith(scope + "/") if whole_course else key == scope
        self._session_positions = {key: value for key, value in self._session_positions.items() if not matches(key)}
        self._session_completed = {key for key in self._session_completed if not matches(key)}
        self.lesson = None
        modules = self.catalog.get(self.course_id, {}).get("modules", [])
        if whole_course and modules:
            self._select_module(str(modules[0]["id"]))
        else:
            self.show_overview()

    def _resume_index(self, lesson, key, saved):
        position = self._session_positions.get(key, saved.get("positions", {}).get(key))
        if (isinstance(position, dict) and position.get("revision") == lesson_revision(lesson)
                and type(position.get("step")) is int and 0 <= position["step"] <= len(lesson.steps)):
            return position["step"]
        return None

    def _save_cursor(self):
        if self.session.state.phase == Phase.IDLE or not self.lesson or self.i >= len(self.lesson.steps):
            return
        index = self.i + (1 if self._step_accepted else 0)
        revision = lesson_revision(self.lesson)
        self._session_positions[self._key()] = {"step": index, "revision": revision}
        try:
            progress.save_position(self._key(), index, revision)
        except OSError:
            log.exception("Could not save lesson position; retaining it for this session")

    def show_overview(self):
        self.stop()
        course = dict(self.catalog.get(self.course_id, {}))
        course["app_title"] = self.app_title
        saved = progress.load()
        completed = set(saved.get("completed", [])) | self._session_completed
        modules = []
        for module in course.get("modules", []):
            if not isinstance(module, dict) or not module.get("id"):
                continue
            module_id = str(module["id"])
            key = self._key(module_id)
            row = dict(id=module_id, title=str(module.get("title", module_id)),
                       goal="", duration=module.get("duration", "Self-paced"),
                       status="Completed" if key in completed else "Not started",
                       completed=key in completed, action="Review lesson" if key in completed else "Start lesson")
            try:
                candidate = (self.app_root / module["lesson"]).resolve()
                candidate.relative_to(self.app_root.resolve())
                preview = load_lesson(candidate)
                row["goal"] = preview.goal
                index = self._resume_index(preview, key, saved)
                if index is not None:
                    row["status"] = "Reviewing" if key in completed else "In progress"
                    row["action"] = "Resume lesson"
                    step_title = preview.steps[index].title if index < len(preview.steps) else "Lesson summary"
                    row["note"] = f"Resume at step {min(index+1, len(preview.steps))} of {len(preview.steps)}: {step_title}"
                else:
                    row["note"] = module.get("preparation", preview.goal)
            except (CourseError, KeyError, TypeError, ValueError):
                row.update(goal="This lesson could not be loaded.", status="Unavailable", available=False)
            modules.append(row)
        self.page.home.set_courses([(key, value.get("title", key)) for key, value in self.catalog.items()], self.course_id)
        self.page.show_overview(course, modules, self.module_id)

    # ---- entering / leaving Course mode ----
    def _on_mode(self, mode: str):
        self.mode = mode
        if mode == "course":
            self.show_overview()
        else:
            self.stop()

    def _folded(self):
        self.mode = ""
        self.stop()

    def pause_for_app(self):
        self._dispatch(Event("pause", data="app"))

    def resume_for_app(self):
        self._dispatch(Event("resume", data="app"))

    def toggle_pause(self):
        if self.session.state.phase == Phase.PAUSED:
            self._dispatch(Event("resume", data="manual"))
        else:
            self._dispatch(Event("pause", data="manual"))

    def _present_step(self):
        if not self.presentation:
            return
        if self.i >= len(self.lesson.steps):
            return
        step = self.lesson.steps[self.i]
        # Concepts get visual explanations; action/practice steps keep the
        # artwork visible, including during replay or unavailable narration.
        if step.type != "info":
            return
        text = step.say
        title, phrases = self.lesson.title, text_phrases(text)
        practice, number = False, self.i + 1
        self.presentation.present(title, text, phrases, animated=self.speech.enabled,
                                  practice=practice, step_number=number, visual=step.visual)
        self.page.set_immersive(True)
        self.box.raise_()  # keep lesson controls above the stage

    def _replay(self):
        self._dispatch(Event("replay"))

    def _toggle_narration(self, enabled: bool):
        self._dispatch(Event("voice", data=enabled))

    def _speech_finished(self, request: int, success: bool):
        self._dispatch(Event("speech_ended", request, success))

    def start(self, *, resume=False):
        self.stop()
        if not self._app_available():
            return
        if self.path is None:
            self._load_catalog()
            if self.path is None:
                return
        try:
            self.lesson = load_lesson(self.path)
        except CourseError as e:
            self.page.set_state("Course mode", "", "The lesson could not be loaded.", (0, 1), False,
                                "Retry")
            self.page.set_hint(str(e), "error")
            self.page.next_btn.setEnabled(True)
            return
        if self.lesson.app and self.lesson.app.strip().lower() != self.app_id:
            detail = (f"Lesson declares app {self.lesson.app!r}, but the active app is "
                      f"{self.app_id!r}.")
            self.page.set_state(self.lesson.title, "", "This lesson is for another app.",
                                (0, 1), False, "Retry")
            self.page.set_hint(detail, "error")
            return
        errors = problems(self.lesson, lambda n: self.graph.resolve(n) is not None, app=self.app_id)
        if errors:
            log.warning("lesson problems: %s", errors)
            self.page.set_state(self.lesson.title, "", "This lesson has problems:", (0, 1), False, "Retry")
            self.page.set_hint("\n".join(errors), "error")
            return
        index = self._resume_index(self.lesson, self._key(), progress.load()) if resume else None
        self._dispatch(Event("start", data=(self.lesson, index if index is not None else 0)))

    def stop(self):
        self._save_cursor()
        self._dispatch(Event("stop"))

    def _app_available(self):
        if self.guide.ensure_app_available():
            return True
        message = self.box.status.text()
        self.stop()
        self.page.set_state("Course mode", "", message, (0, 1), False, "Retry")
        return False

    # ---- navigation ----
    def next(self):
        if self.session.state.phase == Phase.PAUSED:
            return
        if not self.active:
            return self.start(resume=True)      # explicit Start / Retry
        if self.i >= len(self.lesson.steps):
            following = self._next_module()
            if following:
                index = self.page.module_selector.findData(following)
                self.page.module_selector.blockSignals(True)
                self.page.module_selector.setCurrentIndex(index)
                self.page.module_selector.blockSignals(False)
                self._select_module(following)
                return self.start(resume=True)
            return self.finish()
        self._dispatch(Event("next"))

    def finish(self):
        self.stop()
        self.box.minimize()

    def _next_module(self):
        modules = [str(item["id"]) for item in self.catalog.get(self.course_id, {}).get("modules", [])
                   if isinstance(item, dict) and item.get("id")]
        if self.module_id in modules:
            index = modules.index(self.module_id) + 1
            if index < len(modules):
                return modules[index]
        return None

    def back(self):
        self._dispatch(Event("back"))

    def _move(self, i: int):
        self._dispatch(Event("navigate", data=i))

    def _route_finished(self, request: int, node_id: str):
        self._dispatch(Event("action_verified", request, node_id))

    def _detection_status(self, token: int, text: str):
        self._dispatch(Event("detection_status", token, text))

    def _detected(self, token: int):
        self._dispatch(Event("action_verified", token))

    def _advance_after_speech(self, token: int):
        self._dispatch(Event("advance_elapsed", self.session.state.timer_request, token))

    # ---- drawing the current step ----
    def _render(self):
        """Render committed state; this method never initiates transitions."""
        lesson, n = self.lesson, len(self.lesson.steps)
        if self.i >= n:
            self.page.set_state(lesson.title, "Lesson complete", lesson.summary or "Well done!",
                                (n, n), True, "Next lesson" if self._next_module() else "Finish")
            self.page.set_completed(True, bool(self._next_module()))
            return
        step = self.session.state.step
        log.info("Course render step=%s generation=%s phase=%s target=%s", self.i,
                 self.session.state.generation, self.session.state.phase.value, step.target or step.completion.get("kind", step.type))
        last = self.i == n - 1 and step.type != "do"
        text = "Looking at Illustrator…" if self.session.state.screen_pending else step.instruction or step.say
        self.page.set_state(lesson.title, f"Step {self.i + 1} of {n}", text, (self.i, n),
                            self.i > 0, "Finish" if last else NEXT_LABEL[step.type])
        self.page.set_details(step.title, step.success, "" if self.session.state.screen_pending else step.help)
        self.page.set_drawing(bool(self.session.state.demonstration))
        self.page.set_retryable(step.type in ('do', 'try'))
        self.page.set_next_visible(not self._auto_info)
        self.page.set_automatic(step.type == "try" and bool(step.completion))
        self._present_step()

    def _complete(self):
        self._session_positions.pop(self._key(), None)
        self._session_completed.add(self._key())
        try:
            progress.mark_done(self._key())
        except OSError:
            log.exception("Could not save course completion")
            self.page.set_hint("Lesson complete. Progress could not be saved.", "error")
