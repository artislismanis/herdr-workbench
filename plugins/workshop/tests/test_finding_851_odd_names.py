"""A diff with an odd file name is judged like any other: never a crash of the step."""

import isolation  # noqa: F401
import unittest

from test_protected_edit import Edits, added, edit


class OddNames(Edits):
    def test_a_name_git_reads_but_python_cannot_unquote_goes_back_to_the_agent(self):
        new = ".claude/b.md"
        run = self.ask(edit(f'diff --git a/x b/{new}\nsimilarity index 100%\nrename from "a\\x"\nrename to {new}\n', new))
        self.assertEqual((run.status, run.reason), ("running", ""))
        self.assertIn("was not applied", self.told())

    def test_a_good_diff_in_a_folder_that_starts_with_a_colon_stops_for_the_person(self):
        path = ":x/.claude/a.md"
        run = self.ask(edit(added(path, "one"), path))
        self.assertEqual(run.status, "waiting", run.reason)
        self.assertTrue(run.edit_digest)


if __name__ == "__main__":
    unittest.main()
