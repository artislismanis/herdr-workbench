import isolation  # noqa: F401
import unittest

from test_basewatch import CFG, ONE, TWO, Base
from workshop.merging import finish_merges
from workshop.shell import ToolError


def check(name, state):
    return {"name": name, "state": state, "link": ""}


class LaterFailure(Base):
    def test_a_check_that_fails_after_the_first_red_must_pass_too(self):
        self.merge(ONE)
        self.ci["merge1"] = [check("lint", "FAILURE"), check("test", "IN_PROGRESS")]
        finish_merges(self.engine, CFG)
        self.ci["merge1"] = [check("lint", "FAILURE"), check("test", "FAILURE")]
        finish_merges(self.engine, CFG)
        self.engine.tools.commit_sha.side_effect = lambda slug, ref: "docs"
        self.ci["docs"] = [check("lint", "SUCCESS")]
        with self.assertRaisesRegex(ToolError, "red after"):
            self.merge(TWO)


if __name__ == "__main__":
    unittest.main()
