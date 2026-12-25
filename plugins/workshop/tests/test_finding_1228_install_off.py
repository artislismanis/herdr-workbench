import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_install_machine_fault import TOKEN, Machine  # noqa: E402
from workshop.features import focus  # noqa: E402


class InstallOff(Machine):
    """`workshop focus` promises no retry once `[lead] act` leaves out `install`."""

    def test_no_retry_is_promised_with_the_tick_install_off(self):
        self.broken(TOKEN)
        self.merge()
        self.tick()
        self.well()
        self.tick(act=())
        cfg = {"repos": {}, "lead": {"act": []}}
        (line,) = focus.not_installed(SimpleNamespace(engine=self.engine, cfg=cfg))
        self.assertNotIn("tick will try again", line)


if __name__ == "__main__":
    unittest.main()
