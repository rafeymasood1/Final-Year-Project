"""Recovery must explain observed blockers and retry without weakening completion."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock, patch

from dydact.course.activity import ActivityMonitor
from dydact.course.model import CourseStep, Lesson
from dydact.course.recovery import action_advice, probe_advice
from dydact.course.session import Event, Phase, SessionController, Snapshot
from dydact.ui.frontend import PromptBox
from test_course_activity import FakeInput
from test_course_checks import document
import test_narration as fixtures

APP = fixtures.APP


class AdviceTests(TestCase):
    def test_selection_advice_only_when_no_rectangle_is_selected(self):
        before = document()
        after = deepcopy(before)
        after['paths'][0]['selected'] = False
        self.assertIn('Select your rectangle first', action_advice({'kind':'fill_changed'}, before, after))
        self.assertEqual(action_advice({'kind':'fill_changed'}, before, before), '')

    def test_no_document_and_wrong_document_are_distinct(self):
        self.assertIn('No document is open', action_advice({'kind':'moved'}, document(), {'document':None}))
        after = document()
        after['document'] = 'Other'
        after['paths'] = []
        self.assertIn('different document', action_advice({'kind':'moved'}, document(), after))

    def test_unknown_ui_is_not_claimed_to_be_an_open_picker(self):
        rule = {'kind':'fill_changed', 'require_popup_closed':True}
        self.assertIn("can't confirm", action_advice(rule, document(), document()))
        before, after = document(), document()
        before['ui'] = dict(known=True, menu_active=False, focused_popup=False, modal_open=False, popups=[], surfaces=[])
        after['ui'] = dict(before['ui'], popups=['picker'], focused_popup=True)
        self.assertIn('open menu or color picker', action_advice(rule, before, after))

    def test_dialog_only_snapshot_does_not_claim_document_absence(self):
        self.assertEqual(action_advice({'kind':'saved'}, document(), {'ui':{'known':False}}), '')
        current = {'ui':{'known':True, 'modal_open':True}}
        self.assertIn('Finish the save dialog', action_advice({'kind':'saved'}, document(), current))
        self.assertIn('Finish creating', action_advice({'kind':'document_new'}, None, current))

    def test_save_advice_and_complex_document_advice(self):
        self.assertIn('(.ai)', action_advice({'kind':'saved'}, None, document()))
        after = document()
        after.update(file_exists=True, path='practice.ai')
        self.assertIn('Ctrl+S', action_advice({'kind':'saved'}, None, after))
        after['truncated'] = True
        self.assertIn('too many paths', action_advice({'kind':'moved'}, None, after))

    def test_failures_do_not_expose_raw_errors_or_guess_that_every_error_is_busy(self):
        self.assertIn('not responding', probe_advice('Document observer exceeded 3s'))
        self.assertIn('unavailable in this Illustrator version', probe_advice('This version does not expose artwork UUIDs'))
        advice = probe_advice('Unexpected error with PRIVATE_DOCUMENT_NAME')
        self.assertNotIn('PRIVATE_DOCUMENT_NAME', advice)
        self.assertNotIn('busy', advice)


class RetryTests(TestCase):
    def test_retry_rejects_old_observations_and_requires_two_fresh_samples(self):
        session = SessionController()
        lesson = Lesson('retry', 'Retry', '', (CourseStep('try', 'Keep speaking.', completion={'kind':'document_ready'}),))
        session.dispatch(Event('start', data=(lesson, 0)))
        previous = session.state
        sample = Snapshot(None, document())
        session.dispatch(Event('snapshot', previous.generation, sample))
        commands = session.dispatch(Event('check_again'))
        self.assertEqual([c.kind for c in commands], ['recheck'])
        self.assertEqual(session.state.index, 0)
        self.assertEqual(session.state.speech_request, previous.speech_request)
        self.assertTrue(session.state.speaking)
        for event in (Event('snapshot', previous.generation, sample),
                      Event('action_verified', previous.generation), Event('detection_failed', previous.generation, 'old')):
            self.assertEqual(session.dispatch(event), ())
        session.dispatch(Event('snapshot', session.state.generation, sample))
        self.assertFalse(session.state.accepted)
        session.dispatch(Event('snapshot', session.state.generation, sample))
        self.assertTrue(session.state.accepted)

    def test_retry_is_ignored_while_paused_or_after_acceptance(self):
        session = SessionController()
        lesson = Lesson('retry', 'Retry', '', (CourseStep('try', 'Draw.', completion={'kind':'document_ready'}),))
        session.dispatch(Event('start', data=(lesson, 0)))
        session.dispatch(Event('pause'))
        self.assertEqual(session.dispatch(Event('check_again')), ())
        session.dispatch(Event('resume'))
        session.dispatch(Event('action_verified', session.state.generation))
        self.assertEqual(session.dispatch(Event('check_again')), ())

    def test_monitor_retry_preserves_baseline_and_waits_for_pending_read(self):
        monitor = ActivityMonitor('illustrator')
        self.addCleanup(monitor.close)
        monitor.input = FakeInput()
        with patch.object(monitor, '_poll'):
            monitor.arm({'kind':'moved'}, 10)
        before = document()
        monitor._baseline = before
        monitor._pending = True
        monitor._candidate = 'old'
        with patch.object(monitor._pool, 'submit') as submit:
            monitor.recheck(11)
            submit.assert_not_called()
        self.assertIs(monitor._baseline, before)
        self.assertIsNone(monitor._candidate)
        self.assertEqual(monitor.input.armed, (11, ''))
        monitor._received(10, document(2), '')
        self.assertIs(monitor._baseline, before)


class RecoveryUiTests(TestCase):
    make_runner = fixtures.NarrationTests.make_runner

    def test_help_shows_retry_and_skip_and_is_cleared_for_next_step(self):
        box = PromptBox(APP.primaryScreen())
        self.addCleanup(box.close)
        box.show_mode('course')
        page = box.course_page
        page.set_state('Lesson', 'Step', 'Color the shape.', (1,3), True, 'Skip')
        page.set_details('Fill', 'A new color', 'Open Fill.')
        page.set_retryable(True)
        page.set_automatic(True)
        box.set_course_compact(True)
        page.set_detection_status('Select your rectangle first.')
        page.help_btn.click()
        self.assertFalse(box.card.isHidden())
        self.assertFalse(page.check_again_btn.isHidden())
        self.assertFalse(page.next_btn.isHidden())
        self.assertEqual(page.recovery_text.text(), 'Select your rectangle first.')
        page.set_paused(True)
        self.assertFalse(page.check_again_btn.isEnabled())
        page.set_state('Lesson', 'Next', 'An explanation.', (2,3), True, 'Next')
        self.assertTrue(page.check_again_btn.isHidden())
        self.assertEqual(page.recovery_text.text(), '')

    def test_runner_failure_opens_help_and_retry_refreshes_without_replaying(self):
        runner = self.make_runner()
        lesson = Lesson('retry', 'Retry', '', (CourseStep('try', 'Draw a tile.', completion={'kind':'rectangle_created'}, help='Drag on the artboard.'),))
        runner.lesson = lesson
        runner._dispatch(Event('start', data=(lesson, 0)))
        old = runner.session.state
        runner.activity.recheck = Mock()
        runner._dispatch(Event('detection_failed', old.generation, 'Illustrator is not responding. Wait, then choose Check again.'))
        self.assertTrue(runner.page.help_btn.isChecked())
        self.assertFalse(runner.page.check_again_btn.isHidden())
        with patch.object(runner.speech, 'say') as say:
            runner.page.check_again_btn.click()
            say.assert_not_called()
        runner.activity.recheck.assert_called_once_with(runner.session.state.generation)
        self.assertEqual(runner.i, 0)
        self.assertEqual(runner.session.state.speech_request, old.speech_request)
