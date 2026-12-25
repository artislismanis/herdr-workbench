import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_engine_planning as planning  # noqa: E402
from workshop.pipeline import load  # noqa: E402

FIRST = "TOPIC: explore | Engine | Where do the steps go?\nTOPIC: light | Stats | How is it counted?\nVERDICT: READY\n"
AGAIN = "TOPIC: light | Stats | How is it counted?\nTOPIC: settled | Engine | Known.\nVERDICT: READY\n"


class OutlineAgain(unittest.TestCase):
    def setUp(self):
        self.p = planning.Prepare("test_nothing_reaches_the_work_item_while_you_talk")
        self.p.setUp()

    def test_an_outline_made_again_gets_the_steps_of_the_new_one(self):
        p = self.p
        run = p.engine.start("r", "prep-7", p.root, "main", load("prepare-staged"), p.source, preparing=True, until=2)
        run = p.agree(run, "outline", FIRST)
        self.assertEqual(run.current["id"], "explore-1")
        p.tools.statuses[run.step_agent] = "gone"
        run = p.engine.advance(run)
        run = p.engine.retry(run, "split it again", to="outline")
        self.assertEqual(run.current["id"], "outline")
        run = p.agree(run, "outline", AGAIN)
        self.assertEqual([s["id"] for s in run.pipeline["steps"]], ["outline", "light-1", "join", "queue"])
        self.assertEqual(run.until, 3)


if __name__ == "__main__":
    unittest.main()
