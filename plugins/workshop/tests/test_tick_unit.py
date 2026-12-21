import isolation  # noqa: F401
import unittest
from pathlib import Path

UNIT = Path(__file__).parents[1] / "systemd" / "workshop-tick.service"


class TickUnit(unittest.TestCase):
    def test_commands_outlive_the_tick(self):
        service = UNIT.read_text().split("[Service]", 1)[1]
        self.assertIn("KillMode=process", service.splitlines())


if __name__ == "__main__":
    unittest.main()
