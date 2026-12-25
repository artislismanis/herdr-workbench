import isolation  # noqa: F401
import unittest

from workshop import stats
from workshop.engine_base import RESTACK_STEP, route_code


class RestackStop(unittest.TestCase):
    def test_a_failed_restack_keeps_its_group(self):
        reason = f"{RESTACK_STEP['then']['FAILED']['park']} See restack.md."
        code = route_code(RESTACK_STEP, "FAILED")
        self.assertEqual(stats._stops([{"type": "held", "held_as": "stop", "reason": reason, "reason_code": code}]), {"other": 1})


if __name__ == "__main__":
    unittest.main()
