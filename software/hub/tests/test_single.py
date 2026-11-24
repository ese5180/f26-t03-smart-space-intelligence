"""One Hub to a data folder (fifth review, 11/21)."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from s2i_hub.single import AlreadyRunning, hold

HELD = "import sys; from pathlib import Path; from s2i_hub.single import hold; kept = hold(Path(sys.argv[1])); print('held', flush=True); sys.stdin.read()"


class OneHubToAFolder(unittest.TestCase):
    def test_a_second_process_is_turned_away_until_the_first_has_gone(self):
        with tempfile.TemporaryDirectory() as folder:
            first = subprocess.Popen([sys.executable, "-c", HELD, folder], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     cwd=Path(__file__).resolve().parents[1], text=True)
            try:
                self.assertEqual(first.stdout.readline().strip(), "held")
                with self.assertRaises(AlreadyRunning):
                    hold(Path(folder))
            finally:
                first.stdin.close()
                first.wait(10)
                first.stdout.close()   # the pipe it printed on (B-112)
            hold(Path(folder)).close()   # free again once it has gone, however it ended


if __name__ == "__main__":
    unittest.main()
