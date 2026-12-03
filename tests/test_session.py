"""Session races are ordinary event sequences: no Qt, threads, audio or Illustrator."""
from dataclasses import replace
from itertools import permutations
import unittest

from dydact.course.model import CourseStep, Lesson
from dydact.course.session import Event, Phase, SessionController, SessionState, Snapshot, transition


LESSON = Lesson("example", "Example", "", (
    CourseStep("info", "Introduction."),
    CourseStep("try", "Draw.", completion={"kind": "document_ready"}),
    CourseStep("do", "Select.", target="selection"),
    CourseStep("do", "Select again.", target="selection"),
), summary="Finished.")


class SessionTests(unittest.TestCase):
    def start(self, index=0, voice=True):
        controller = SessionController()
        controller.dispatch(Event("voice", data=voice))
        commands = controller.dispatch(Event("start", data=(LESSON, index)))
        return controller, commands

    def end_speech(self, controller, success=True):
        return controller.dispatch(Event("speech_ended", controller.state.speech_request, success))

    def elapse(self, controller):
        return controller.dispatch(Event("advance_elapsed", controller.state.timer_request, controller.state.generation))

    def test_transition_is_deterministic_and_does_not_mutate_input(self):
        state = SessionState()
        event = Event("start", data=(LESSON, 0))
        result = transition(state, event)
        self.assertEqual(result, transition(state, event))
        self.assertEqual(state, SessionState())
        self.assertEqual(result[0].phase, Phase.NARRATING)
        self.assertIn("play", [c.kind for c in result[1]])

    def test_info_requires_audio_end_then_delay(self):
        c, _ = self.start()
        self.elapse(c)
        self.assertEqual(c.state.index, 0)
        commands = self.end_speech(c)
        self.assertEqual(c.state.phase, Phase.STEP_COMPLETE)
        self.assertEqual(sum(x.kind == "delay_advance" for x in commands), 1)
        self.elapse(c)
        self.assertEqual(c.state.index, 1)

    def test_action_and_audio_can_finish_in_either_order(self):
        for order in permutations(("action_verified", "speech_ended")):
            with self.subTest(order=order):
                c, _ = self.start(1)
                for kind in order:
                    request = c.state.speech_request if kind == "speech_ended" else c.state.generation
                    c.dispatch(Event(kind, request, True))
                    self.assertEqual(c.state.index, 1)
                self.assertEqual(c.state.phase, Phase.STEP_COMPLETE)
                self.elapse(c)
                self.assertEqual(c.state.index, 2)

    def test_skip_while_narrating_rejects_old_audio_detector_and_timer(self):
        c, _ = self.start(1)
        old = c.state
        c.dispatch(Event("next"))
        current = c.state
        for event in (Event("speech_ended", old.speech_request, True),
                      Event("action_verified", old.generation),
                      Event("advance_elapsed", old.timer_request, old.generation),
                      Event("sentence", old.speech_request, 0),
                      Event("position", old.speech_request, (100, 200)),
                      Event("detection_failed", old.generation, "late error")):
            self.assertEqual(c.dispatch(event), ())
            self.assertEqual(c.state, current)

    def test_same_target_on_consecutive_steps_does_not_admit_old_route(self):
        c, _ = self.start(2)
        old = c.state.generation
        c.dispatch(Event("next"))
        self.assertEqual(c.state.step.target, "selection")
        self.assertEqual(c.dispatch(Event("action_verified", old, "selection")), ())
        self.assertFalse(c.state.accepted)

    def test_duplicates_complete_a_step_only_once(self):
        c, _ = self.start(1)
        generation, speech = c.state.generation, c.state.speech_request
        c.dispatch(Event("action_verified", generation))
        self.assertEqual(c.dispatch(Event("action_verified", generation)), ())
        self.end_speech(c)
        timer = Event("advance_elapsed", c.state.timer_request, generation)
        c.dispatch(timer)
        state = c.state
        for event in (timer, Event("speech_ended", speech, True), Event("action_verified", generation)):
            self.assertEqual(c.dispatch(event), ())
            self.assertEqual(c.state, state)

    def test_replay_invalidates_pending_advance_and_old_audio(self):
        c, _ = self.start()
        self.end_speech(c)
        timer = Event("advance_elapsed", c.state.timer_request, c.state.generation)
        speech = c.state.speech_request
        c.dispatch(Event("replay"))
        self.assertEqual(c.dispatch(timer), ())
        self.assertEqual(c.dispatch(Event("speech_ended", speech, True)), ())
        self.elapse(c)
        self.assertEqual(c.state.index, 0)
        self.end_speech(c)
        self.elapse(c)
        self.assertEqual(c.state.index, 1)

    def test_failed_or_muted_info_requires_manual_next_and_replay_recovers(self):
        for action in (Event("voice", data=False), Event("speech_ended", 1, False)):
            c, _ = self.start()
            c.dispatch(action)
            self.elapse(c)
            self.assertEqual(c.state.index, 0)
            self.assertFalse(c.state.auto_info)
            c.dispatch(Event("voice", data=True))
            self.end_speech(c)
            self.elapse(c)
            self.assertEqual(c.state.index, 1)

    def test_muting_after_info_audio_ended_cancels_automatic_advance(self):
        c, _ = self.start()
        self.end_speech(c)
        timer = Event("advance_elapsed", c.state.timer_request, c.state.generation)
        c.dispatch(Event("voice", data=False))
        c.dispatch(timer)
        self.elapse(c)
        self.assertEqual(c.state.index, 0)
        c.dispatch(Event("next"))
        self.assertEqual(c.state.index, 1)

    def test_muting_accepted_practice_releases_audio_gate(self):
        c, _ = self.start(1)
        c.dispatch(Event("action_verified", c.state.generation))
        commands = c.dispatch(Event("voice", data=False))
        self.assertIn("delay_advance", [x.kind for x in commands])
        self.elapse(c)
        self.assertEqual(c.state.index, 2)

    def test_pause_invalidates_audio_action_and_timers_then_repeats_step(self):
        c, _ = self.start(1)
        old = c.state
        c.dispatch(Event("pause"))
        self.assertEqual(c.state.phase, Phase.PAUSED)
        self.assertGreater(c.state.speech_request, old.speech_request)
        for event in (Event("next"), Event("replay"), Event("action_verified", old.generation),
                      Event("advance_elapsed", old.timer_request, old.generation)):
            self.assertEqual(c.dispatch(event), ())
        self.end_speech(c)
        self.assertEqual(c.state.phase, Phase.PAUSED)
        commands = c.dispatch(Event("resume"))
        self.assertEqual(c.state.phase, Phase.NARRATING)
        self.assertIn("play", [x.kind for x in commands])
        self.assertEqual(c.state.index, old.index)
        self.assertTrue(next(x for x in commands if x.kind == "observe").data)

    def test_accepted_action_and_end_while_paused_advance_only_on_return(self):
        c, _ = self.start(1)
        c.dispatch(Event("action_verified", c.state.generation))
        c.dispatch(Event("pause"))
        self.end_speech(c)
        self.elapse(c)
        self.assertEqual(c.state.index, 1)
        commands = c.dispatch(Event("resume"))
        self.assertNotIn("delay_advance", [x.kind for x in commands])
        self.assertFalse(c.state.accepted)
        self.end_speech(c)
        c.dispatch(Event("action_verified", c.state.generation))
        self.elapse(c)
        self.assertEqual(c.state.index, 2)

    def test_resume_replans_current_tool_with_new_generation(self):
        c, _ = self.start(2)
        c.dispatch(Event("pause"))
        commands = c.dispatch(Event("resume"))
        self.assertEqual(c.state.phase, Phase.NARRATING)
        highlight = next(x for x in commands if x.kind == "highlight")
        self.assertEqual(highlight.request, c.state.generation)
        self.assertEqual(highlight.data, "selection")
        c.dispatch(Event("guidance_ready", highlight.request))
        self.assertEqual(c.state.phase, Phase.NARRATING)

    def test_stop_during_pause_prevents_resume_or_late_results(self):
        c, _ = self.start()
        request = c.state.speech_request
        c.dispatch(Event("pause"))
        c.dispatch(Event("stop"))
        state = c.state
        for event in (Event("resume"), Event("speech_ended", request, True), Event("next")):
            self.assertEqual(c.dispatch(event), ())
            self.assertEqual(c.state, state)

    def test_app_return_does_not_cancel_a_manual_pause(self):
        c, _ = self.start()
        c.dispatch(Event("pause", data="manual"))
        c.dispatch(Event("pause", data="app"))
        self.assertEqual(c.dispatch(Event("resume", data="app")), ())
        self.assertEqual(c.state.phase, Phase.PAUSED)
        self.assertEqual(c.state.pause_reasons, frozenset({"manual"}))
        commands = c.dispatch(Event("resume", data="manual"))
        self.assertEqual(c.state.index, 0)
        self.assertIn("play", [command.kind for command in commands])

    def test_old_audio_end_after_resume_cannot_skip_repeated_intro(self):
        c, _ = self.start()
        old = c.state.speech_request
        c.dispatch(Event("pause", data="app"))
        c.dispatch(Event("resume", data="app"))
        self.assertEqual(c.dispatch(Event("speech_ended", old, True)), ())
        self.elapse(c)
        self.assertEqual(c.state.index, 0)
        self.end_speech(c)
        self.elapse(c)
        self.assertEqual(c.state.index, 1)

    def test_document_samples_enter_verifying_then_complete(self):
        c, _ = self.start(1, voice=False)
        sample = Snapshot(None, {"document_count": 1, "document": "practice"})
        c.dispatch(Event("snapshot", c.state.generation, sample))
        self.assertEqual(c.state.phase, Phase.VERIFYING)
        commands = c.dispatch(Event("snapshot", c.state.generation, sample))
        self.assertEqual(c.state.phase, Phase.STEP_COMPLETE)
        self.assertIn("accept_action", [x.kind for x in commands])

    def test_input_or_probe_failure_breaks_sample_stability(self):
        sample = Snapshot(None, {"document_count": 1, "document": "practice"})
        for kind in ("detection_reset", "detection_failed"):
            with self.subTest(kind=kind):
                c, _ = self.start(1, voice=False)
                c.dispatch(Event("snapshot", c.state.generation, sample))
                c.dispatch(Event(kind, c.state.generation, "retry"))
                if kind == "detection_failed":
                    self.assertEqual(c.state.phase, Phase.RECOVERING)
                c.dispatch(Event("snapshot", c.state.generation, sample))
                self.assertFalse(c.state.accepted)
                c.dispatch(Event("snapshot", c.state.generation, sample))
                self.assertTrue(c.state.accepted)

    def test_shortcut_verification_does_not_require_document_samples(self):
        c, _ = self.start(2, voice=False)
        lesson = replace(LESSON, steps=(CourseStep("do", "Select.", target="selection", completion={"kind":"shortcut", "keys":"v"}),))
        c.dispatch(Event("start", data=(lesson, 0)))
        c.dispatch(Event("snapshot", c.state.generation, Snapshot(None, None, frozenset({"v"}))))
        self.assertTrue(c.state.accepted)

    def test_restart_rejects_results_from_previous_run(self):
        c, _ = self.start(1)
        old = c.state
        c.dispatch(Event("start", data=(LESSON, 1)))
        self.assertGreater(c.state.generation, old.generation)
        self.assertEqual(c.dispatch(Event("action_verified", old.generation)), ())
        self.assertEqual(c.dispatch(Event("speech_ended", old.speech_request, True)), ())

    def test_checkpoint_start_at_saved_step_and_summary_never_auto_restarts(self):
        c, _ = self.start(3)
        self.assertEqual(c.state.index, 3)
        commands = c.dispatch(Event("next"))
        self.assertEqual(c.state.phase, Phase.LESSON_COMPLETE)
        self.assertEqual(sum(x.kind == "complete" for x in commands), 1)
        self.end_speech(c)
        self.elapse(c)
        self.assertEqual(c.state.index, len(LESSON.steps))


if __name__ == "__main__":
    unittest.main()
