import isolation  # noqa: F401
import unittest
from types import SimpleNamespace

import test_engine_keeping as keeping
from workshop import board


class ClashNoCard(keeping.Case):
    BATS, GREEN, RED = keeping.WorkItemCi.BATS, keeping.WorkItemCi.GREEN, keeping.WorkItemCi.RED
    PARTLY = keeping.WorkItemCi.PARTLY
    start, at_ci, at_partly, later = keeping.WorkItemCi.start, keeping.WorkItemCi.at_ci, keeping.WorkItemCi.at_partly, keeping.WorkItemCi.later
    clashing, resolved, qa_passes = keeping.WorkItemCi.clashing, keeping.WorkItemCi.resolved, keeping.WorkItemCi.qa_passes

    def test_the_card_names_the_step_a_no_really_goes_to(self):
        run = self.resolved(self.later(self.clashing()))
        self.tools.behind, self.tools.pr = 1, {"isDraft": False}
        run = self.qa_passes(run)
        card = board.Board.step_ask(SimpleNamespace(engine=self.engine), run, "keep both")
        self.assertEqual(card.options[0][0], "fix-conflict, as usual")
        self.assertIn("build", [option[0] for option in card.options])


if __name__ == "__main__":
    unittest.main()
