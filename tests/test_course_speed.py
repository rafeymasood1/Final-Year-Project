"""Reusable accessibility transport and input-driven independent confirmation."""
from io import StringIO
import json
import sys
import time
from unittest import TestCase
from unittest.mock import Mock, patch

from dydact.worker import JsonWorker
from dydact.vision.layout import LayoutDetector
from dydact.vision.layout_uia import serve
from dydact.course.activity import ActivityMonitor
from test_course_activity import FakeInput
from test_course_checks import document
import test_narration as fixtures


class AccessibilityWorkerTests(TestCase):
    def test_repeated_target_queries_reuse_the_process_but_send_fresh_selectors(self):
        code = '''import os,sys,json
for line in sys.stdin:
 data=json.loads(line)
 print(json.dumps({"request":data["request"],"state":[{"pid":os.getpid(),"selector":data.get("selector")}]}),flush=True)
'''
        detector = LayoutDetector('illustrator', {})
        detector._client = JsonWorker([sys.executable, '-u', '-c', code])
        self.addCleanup(detector.close)
        first = detector._probe(selector={'name':'Properties'})[0]
        second = detector._probe(selector={'name':'Fill'})[0]
        self.assertEqual(first['pid'], second['pid'])
        self.assertEqual(second['selector'], {'name':'Fill'})
        self.assertEqual(detector._client.process_starts, 1)

    def test_server_reacquires_controls_and_recovers_after_a_bad_request(self):
        source = StringIO('[]\n'+json.dumps({'request':1,'processes':['illustrator.exe'],'monitor':{}})+'\n'
                          +json.dumps({'request':2,'processes':['illustrator.exe'],'monitor':{}})+'\n')
        output = StringIO()
        with patch('dydact.vision.layout_uia.probe', side_effect=[[{'name':'Properties'}], []]) as probe:
            serve(source, output)
        responses = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertIn('error', responses[0])
        self.assertEqual(responses[1]['state'], [{'name':'Properties'}])
        self.assertEqual(responses[2]['state'], [])
        self.assertEqual(probe.call_count, 2)

    def test_warmup_does_not_touch_illustrator(self):
        output = StringIO()
        with patch('dydact.vision.layout_uia.probe') as probe:
            serve(StringIO('{"request":1,"warm":true}\n'), output)
        probe.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())['state'], [])


class InputSchedulingTests(TestCase):
    def monitor(self):
        monitor = ActivityMonitor('illustrator')
        monitor.input = FakeInput()
        self.addCleanup(monitor.close)
        with patch.object(monitor, '_poll'):
            monitor._latest = document()
            monitor._latest_at = time.monotonic()
            monitor.arm({'kind':'rectangle_created'}, 10)
        return monitor

    def test_settled_input_schedules_a_check_but_never_during_a_drag(self):
        monitor = self.monitor()
        monitor._input_changed()
        self.assertTrue(monitor._settled.isActive())
        monitor.input.mouse_down = True
        with patch.object(monitor._pool, 'submit') as submit:
            monitor._settled.timeout.emit()
            submit.assert_not_called()
        monitor.pause()
        self.assertFalse(monitor._settled.isActive())

    def test_successful_sample_schedules_independent_confirmation_and_new_input_cancels_it(self):
        monitor = self.monitor()
        monitor.managed = True
        samples = []
        monitor.observed.connect(lambda token, sample: samples.append(sample))
        with patch('dydact.course.activity.foreground_matches', return_value=True):
            monitor._received(10, document(2), '')
        self.assertEqual(len(samples), 1)
        self.assertTrue(monitor._confirmation.isActive())
        self.assertLessEqual(monitor._confirmation.interval(), 50)
        monitor._input_changed()
        self.assertFalse(monitor._confirmation.isActive())
        monitor.cancel()
        self.assertFalse(monitor._settled.isActive())
