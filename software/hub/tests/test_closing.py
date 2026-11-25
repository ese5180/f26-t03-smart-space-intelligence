"""Close S²I from inside the Hub (11/21): stop.ps1 does it where it can, and the Hub closes down by itself elsewhere."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from s2i_hub import closing
from s2i_hub.api import create_app
from s2i_hub.hub import Config, Hub


class TheStopScript(unittest.TestCase):
    def test_it_runs_outside_the_hubs_process_tree_with_the_path_kept_whole(self):
        script = Path(r"D:\A folder\with spaces\stop.ps1")
        command = closing.stop_command(script)
        self.assertEqual(command[:6], ["cmd.exe", "/d", "/c", "start", "", "/b"])
        self.assertTrue(command[6].lower().endswith("powershell.exe"))
        self.assertEqual(command[-2:], ["-File", str(script)])

    def test_it_is_started_only_on_windows_and_only_when_it_is_there(self):
        popen = mock.Mock()
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "stop.ps1"
            self.assertFalse(closing.run_stop_script(script, popen, windows=True))   # not there
            script.write_text("")
            self.assertFalse(closing.run_stop_script(script, popen, windows=False))
            popen.assert_not_called()
            self.assertTrue(closing.run_stop_script(script, popen, windows=True))
            self.assertEqual(popen.call_args.kwargs["creationflags"], closing.NO_WINDOW)
            popen.side_effect = OSError("no cmd")
            self.assertFalse(closing.run_stop_script(script, popen, windows=True))

    def test_the_hub_points_at_the_script_beside_it(self):
        self.assertEqual(closing.STOP_SCRIPT.name, "stop.ps1")
        self.assertTrue(closing.STOP_SCRIPT.exists())


class ClosingFromThePage(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.hub = Hub(Config(Path(self.folder.name), simulate=True))
        self.stopped = []
        self.hub.on_quit = lambda: self.stopped.append(True)
        self.client = TestClient(create_app(self.hub), base_url="http://127.0.0.1")
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.folder.cleanup()

    def test_stop_ps1_closes_it_where_it_can(self):
        """It asks for /api/quit itself and then closes the windows; the Hub does not close down twice."""
        with mock.patch.object(closing, "run_stop_script", return_value=True) as run, \
                mock.patch.object(self.hub, "close_down") as close_down:
            reply = self.client.post("/api/close")
        self.assertEqual((reply.status_code, reply.json()), (202, {"by": "stop.ps1"}))
        run.assert_called_once()
        close_down.assert_not_called()
        self.assertEqual(self.stopped, [])

    def test_elsewhere_the_hub_closes_down_by_itself_and_says_what_it_managed(self):
        with mock.patch.object(closing, "run_stop_script", return_value=False):
            reply = self.client.post("/api/close")
        self.assertEqual(reply.status_code, 202)
        self.assertEqual(reply.json()["by"], "hub")
        self.assertEqual(set(reply.json()), {"by", "lights_off", "lights_not_answering", "model_released", "model_unsure"})
        self.assertEqual(self.stopped, [True])

    def test_a_hub_on_another_port_closes_itself_and_leaves_the_real_one_alone(self):
        self.hub.port = 8790
        with mock.patch.object(closing, "run_stop_script", return_value=True) as run:
            reply = self.client.post("/api/close")
        run.assert_not_called()
        self.assertEqual(reply.json()["by"], "hub")
        self.assertEqual(self.stopped, [True])

    def test_not_while_software_is_being_written_to_a_gateway(self):
        """Fifth review, 11/21: closing cut nrfutil off half way through slot 0 or the bootloader."""
        with mock.patch.object(self.hub, "writing", return_value="Gateway software (install) is under way"), \
                mock.patch.object(closing, "run_stop_script", return_value=True) as run:
            for path in ("/api/close", "/api/quit"):
                reply = self.client.post(path)
                self.assertEqual(reply.status_code, 409, path)
                self.assertIn("unable to start", reply.json()["detail"])
        run.assert_not_called()
        self.assertEqual(self.stopped, [])

    def test_no_other_site_can_close_it(self):
        with mock.patch.object(closing, "run_stop_script", return_value=True) as run:
            reply = self.client.post("/api/close", headers={"Origin": "http://example.com"})
        self.assertEqual(reply.status_code, 403)
        run.assert_not_called()
        self.assertEqual(self.stopped, [])


if __name__ == "__main__":
    unittest.main()
