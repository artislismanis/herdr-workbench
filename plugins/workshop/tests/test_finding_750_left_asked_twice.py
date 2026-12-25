"""A PR that the tick left and that already has a decision gets no second one to merge it."""

import isolation  # noqa: F401
import unittest

from board_acceptance_world import url
from test_board_needs_you_only import LANDS, Numbered
from workshop.engine_base import LANDING, VERDICTS


class LeftAskedTwice(Numbered):
    extra = LANDS

    def test_a_pr_with_work_of_its_own_is_asked_about_once(self):
        self.add("926", stands="finished", pr=url(926), quiet=0.1, opened=True)
        self.store.write(LANDING, {url(926): {"head": "", "ready": "head926"}})
        self.store.write(VERDICTS, {"at": self.now - 60, "prs": {url(926): {"kind": "leave", "why": "a reason"}}})
        for state, checks, kind in (("changes requested", "SUCCESS", "respond"), ("checks failing", "FAILURE", "fix")):
            with self.subTest(state):
                self.pr(926, move="you", mine=True, state=state, checks=checks)
                self.assertEqual([one["kind"] for one in self.decisions() if one["ref"] == url(926)], [kind])


if __name__ == "__main__":
    unittest.main()
