"""Real worker transport, bounded recovery, cached COM, and priority audio preparation."""
from concurrent.futures import Future
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import numpy as np

from dydact.course.document_probe import ObserverSession, serve, snapshot
from dydact.course.probe_client import ProbeClient
from dydact.course.speech import CourseSpeech, audio_path
from dydact.course.start_screen import inspect_start_screen
import test_narration as fixtures


WORKER = '''import sys,json,os,time
for line in sys.stdin:
    data=json.loads(line)
    if data.get("warm_screen"): time.sleep(2)
    if data.get("screen_context"): sys.exit(0)
    print(json.dumps({"request":data["request"],"state":{"pid":os.getpid()}}),flush=True)
'''


class WorkerTransportTests(unittest.TestCase):
    def client(self):
        client = ProbeClient([sys.executable, "-u", "-c", WORKER])
        self.addCleanup(client.close)
        return client

    def test_reuses_one_process_across_independent_requests(self):
        client = self.client()
        first, second = client.request(), client.request()
        self.assertEqual(first["pid"], second["pid"])
        self.assertEqual(client.process_starts, 1)

    def test_timeout_discards_worker_and_next_request_cannot_receive_stale_response(self):
        client = self.client()
        first = client.request()
        with self.assertRaises(TimeoutError):
            client.request(warm_screen=True, timeout=.05)
        next_state = client.request()
        self.assertNotEqual(first["pid"], next_state["pid"])
        self.assertEqual(client.process_starts, 2)

    def test_worker_exit_is_recovered_on_next_request(self):
        client = self.client()
        client.request()
        with self.assertRaisesRegex(RuntimeError, "exited"):
            client.request(screen_context=True)
        client.request()
        self.assertEqual(client.process_starts, 2)

    def test_close_interrupts_pending_work_without_waiting_on_gui_thread(self):
        client = self.client()
        client.request()
        errors = []
        def pending():
            try:
                client.request(warm_screen=True)
            except (RuntimeError, OSError, ValueError) as error:
                errors.append(error)
        thread = Thread(target=pending)
        thread.start()
        time.sleep(.03)
        started = time.perf_counter()
        client.close()
        self.assertLess(time.perf_counter()-started, .2)
        thread.join(timeout=1)
        self.assertFalse(thread.is_alive())
        self.assertTrue(errors)


class ObserverSessionTests(unittest.TestCase):
    def test_modal_ocr_reads_only_the_active_dialog(self):
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        capture = SimpleNamespace(grab_illustrator=lambda: (frame, np.ones((100, 200), dtype=bool)),
                                  monitor=dict(left=100, top=50), _sct=Mock())
        finder = SimpleNamespace(_recognize=Mock(return_value=[]))
        with patch("dydact.vision.capture.ScreenCapture", return_value=capture):
            inspect_start_screen(dict(modal_open=True, foreground_bounds=[160, 70, 80, 50]), finder=finder)
        self.assertEqual(finder._recognize.call_args.args[0].shape, (50, 80, 3))
        capture._sct.close.assert_called_once()

    def test_offscreen_dialog_does_not_trigger_full_desktop_ocr(self):
        capture = SimpleNamespace(grab_illustrator=lambda: (np.zeros((100, 200, 3), dtype=np.uint8), np.ones((100, 200), dtype=bool)),
                                  monitor=dict(left=0, top=0), _sct=Mock())
        finder = SimpleNamespace(_recognize=Mock(return_value=[]))
        with patch("dydact.vision.capture.ScreenCapture", return_value=capture):
            state = inspect_start_screen(dict(modal_open=True, foreground_bounds=[-400, -400, 50, 50]), finder=finder)
        self.assertEqual(state["screen"], "unknown")
        finder._recognize.assert_not_called()

    def test_session_reuses_com_binding_and_ocr_engine(self):
        app = SimpleNamespace(DoJavaScript=Mock(return_value='{"document_count":0,"document":null}'))
        session = ObserverSession()
        with patch("comtypes.client.GetActiveObject", return_value=app) as bind, \
                patch("dydact.course.document_probe.native_ui_state", return_value=dict(known=True)), \
                patch("dydact.vision.ocr.TextFinder") as finder:
            snapshot(session=session, warm_screen=True)
            snapshot(session=session, warm_screen=True)
        bind.assert_called_once()
        finder.assert_called_once()

    def test_broken_com_binding_is_released_for_reconnection(self):
        app = SimpleNamespace(DoJavaScript=Mock(side_effect=[RuntimeError("Disconnected"), '{"document_count":0}']))
        session = ObserverSession()
        with patch("comtypes.client.GetActiveObject", return_value=app) as bind, \
                patch("dydact.course.document_probe.native_ui_state", return_value={}):
            with self.assertRaisesRegex(RuntimeError, "Disconnected"):
                snapshot(session=session)
            snapshot(session=session)
        self.assertEqual(bind.call_count, 2)

    def test_server_keeps_protocol_clean_and_survives_a_failed_request(self):
        output = StringIO()
        with patch("dydact.course.document_probe.snapshot", side_effect=[RuntimeError("Busy"), {"document_count":0}]):
            serve(StringIO('{"request":1}\n{"request":2}\n'), output)
        replies = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(replies[0], dict(request=1, error="Busy"))
        self.assertEqual(replies[1]["state"], dict(document_count=0))


class AudioPriorityTests(unittest.TestCase):
    def speech(self):
        speech = CourseSpeech()
        self.addCleanup(speech.close)
        return speech

    def test_queued_prefetch_is_promoted_to_playback_pool(self):
        speech = self.speech()
        queued, urgent = Future(), Future()
        with TemporaryDirectory() as directory, patch("dydact.course.speech.CACHE", Path(directory)), \
                patch.object(speech._prefetch_pool, "submit", return_value=queued), \
                patch.object(speech._pool, "submit", return_value=urgent) as live:
            speech.prepare("A contextual prompt.")
            self.assertIs(speech._request("A contextual prompt."), urgent)
        self.assertTrue(queued.cancelled())
        live.assert_called_once()

    def test_completed_disk_cache_does_not_wait_for_an_executor(self):
        speech = self.speech()
        with TemporaryDirectory() as directory, patch("dydact.course.speech.CACHE", Path(directory)), \
                patch.object(speech._pool, "submit") as live, patch.object(speech._prefetch_pool, "submit") as background:
            path = audio_path("Cached prompt.")
            path.write_bytes(b"already-generated-audio")
            self.assertEqual(speech._request("Cached prompt.").result(), path)
        live.assert_not_called()
        background.assert_not_called()


class LookaheadTests(unittest.TestCase):
    make_runner = fixtures.NarrationTests.make_runner

    def test_intro_prepares_screen_specific_narration_before_screen_detection(self):
        runner = self.make_runner()
        with patch.object(runner.speech, "prepare") as prepare:
            runner.start()
        prepared = {call.args[0] for call in prepare.call_args_list}
        first_action = runner.lesson.steps[1]
        self.assertIn(first_action.say, prepared)
        self.assertTrue({variant["say"] for variant in first_action.screen_variants.values()} <= prepared)
