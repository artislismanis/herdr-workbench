import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import doctor as module  # noqa: E402
from workshop.doctor import Result  # noqa: E402


LOOKED = mock.patch("workshop.updates.missing", return_value=[])


def setUpModule():
    """No test asks GitHub for a newer workshop."""
    LOOKED.start()


def tearDownModule():
    LOOKED.stop()


class HerdrDown(unittest.TestCase):
    def test_the_probe_is_not_started_when_the_herdr_server_check_failed(self):
        ok = Result("x", True)

        def tried(name, *argv):
            return Result(name, name != "herdr server", "no server")

        with mock.patch.multiple(module, _tools=lambda: [], settings_check=lambda *a: ok, temp_space=lambda *a: ok, unresolved=lambda *a: [], _try=tried, _repo=lambda *a, **_: [], models=lambda *a: []), mock.patch.object(module, "probe_run", return_value=Result("probe", True)) as probed:
            found = module.doctor({"repos": {"r": {"path": tempfile.gettempdir()}}}, launch=False, probe=True)[:-1]  # the last line says what the repo allows
        self.assertEqual((probed.call_count, found[-1].detail), (0, "fix these checks first: herdr server"))


if __name__ == "__main__":
    unittest.main()
