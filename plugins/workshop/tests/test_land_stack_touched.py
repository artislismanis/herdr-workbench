"""A stack meets the rule of workshop merge on a suite left to CI."""

import isolation  # noqa: F401
import unittest

import test_land
from workshop.merging import finish_merges


class StackTouched(test_land.Lands):
    def test_no_required_check_holds_a_stack_where_qa_ran_only_some_tests(self):
        url, top = test_land.URL, test_land.TOP
        ready = [url, top]
        self.engine.store.save(type(self.run_)(**{**self.run_.__dict__, "key": "DE-2", "pr": top}))
        self.tools.stacked, self.tools.below, self.tools.required = True, (), ()
        self.tools.open_below = lambda pr: [{"html_url": url, "base": {"ref": "main"}}] if pr == top else []
        self.tools.open_stack = lambda pr: [url, top]
        self.tools.stack_base = lambda pr: "main"
        self.tools.pr_state = lambda pr, fresh=False: {"state": "OPEN", "isDraft": pr in ready, "baseRefName": "main", "reviewDecision": ""}
        self.tools.mark_ready = lambda work, pr: ready.remove(pr)
        cfg = self.cfg()
        cfg["repos"]["repo"]["commands"] = {"touched": "x"}
        self.cfg = lambda **how: cfg
        self.tick()
        self.now += 200
        finish_merges(self.engine, cfg)
        self.assertEqual((self.tick(), len(self.tools.notes)), ([], 1))
        self.assertIn("main requires no check", self.tools.bodies[0])


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(StackTouched, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
