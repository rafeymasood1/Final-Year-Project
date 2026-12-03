import json
import shutil
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dydact.course.activity import probe_document
from dydact.course.document_probe import SCRIPT, snapshot


class DocumentProbeTests(unittest.TestCase):
    def test_attaches_to_existing_app_and_requests_read_only_script_without_debugger(self):
        app = SimpleNamespace(DoJavaScript=Mock(return_value='{"document_count":0,"document":null}'))
        with patch("comtypes.client.GetActiveObject", return_value=app) as active, \
                patch("comtypes.client.CreateObject") as create:
            self.assertEqual(snapshot()["document_count"], 0)
        active.assert_called_once_with("Illustrator.Application", dynamic=True)
        create.assert_not_called()
        self.assertEqual(app.DoJavaScript.call_args.args, (SCRIPT.read_text(encoding="utf-8"), (), 1))

    def test_no_running_window_means_no_app_is_launched(self):
        with patch("comtypes.client.GetActiveObject", side_effect=OSError("Not registered")), \
                patch("comtypes.client.CreateObject") as create, \
                patch("dydact.vision.layout_uia.app_windows", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "Bring Illustrator"):
                snapshot()
        create.assert_not_called()

    def test_visible_app_can_bind_when_it_is_missing_from_the_running_object_table(self):
        app = SimpleNamespace(DoJavaScript=Mock(return_value='{"document_count":0}'))
        with patch("comtypes.client.GetActiveObject", side_effect=OSError("Not registered")), \
                patch("comtypes.client.CreateObject", return_value=app) as create, \
                patch("dydact.vision.layout_uia.app_windows", return_value=[123]):
            self.assertEqual(snapshot()["document_count"], 0)
        create.assert_called_once_with("Illustrator.Application", dynamic=True)

    def test_child_process_is_bounded_and_provider_errors_are_not_successes(self):
        with patch("dydact.course.activity.subprocess.run", return_value=SimpleNamespace(
                returncode=0, stdout=json.dumps({"error":"Server unavailable"}))) as run:
            with self.assertRaisesRegex(RuntimeError, "Server unavailable"):
                probe_document()
        self.assertEqual(run.call_args.kwargs["timeout"], 3)

    def test_failed_native_probe_reports_unknown_instead_of_inventing_closed_picker(self):
        app = SimpleNamespace(DoJavaScript=Mock(return_value='{"document_count":1}'))
        with patch("comtypes.client.GetActiveObject", return_value=app), \
                patch("dydact.course.document_probe.native_ui_state", side_effect=OSError("Busy")):
            self.assertEqual(snapshot()["ui"], {"known": False})

    @unittest.skipUnless(shutil.which("node"), "Node is needed for the JSX contract test")
    def test_real_jsx_against_mock_document_model(self):
        result = subprocess.run([shutil.which("node"), str(Path(__file__).with_name("snapshot_contract.cjs")),
                                 str(SCRIPT)], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
