import isolation  # noqa: F401
import unittest
from unittest import mock

import test_engine_planning
from workshop import shell
from workshop.sources import GitHubSource


class SplitOverTheLimit(test_engine_planning.Prepare):
    def test_a_refusal_after_an_issue_is_made_files_no_second_one(self):
        filed, met, github = [], [], GitHubSource(self.root, "go")
        github.labels = lambda key: []

        def gh(*argv, **kwargs):
            if argv[1:3] == ("issue", "create"):
                filed.append(argv[4])
                return f"https://github.com/o/r/issues/{20 + len(filed)}\n"
            if filed and not met:
                met.append(argv)
                raise shell.Limited("gh api failed: API rate limit already exceeded")
            return "{}"

        def add_part(original, blocker, title, body):
            with mock.patch("workshop.sources.run", gh), mock.patch("workshop.sources.run_json", lambda *argv, **kwargs: (gh(*argv), {"id": 1})[1]):
                return github.add_part("7", "7" if blocker else "", title, body)

        self.work_item.add_part = add_part
        run = self.agree(self.start())
        run = self.agree(run, "design", "### How\n\nIn two.\n\nPR: Tests\nPR: Docs | S\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual((run.stands, len(met)), ("working", 1), run.reason)
        self.engine.advance(run)
        self.assertEqual(filed, ["Docs"])


for name in [name for name in dir(test_engine_planning.Prepare) if name.startswith("test_")]:
    setattr(SplitOverTheLimit, name, None)  # its tests run in test_engine_planning.py


if __name__ == "__main__":
    unittest.main()
