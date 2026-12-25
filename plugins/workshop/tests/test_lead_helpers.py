import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_lead_never_builds import DOCS, section  # noqa: E402
from workshop.tools import lead_brief  # noqa: E402


class Helpers(unittest.TestCase):
    def test_the_brief_starts_each_helper_where_it_works(self):
        for work_items in ("", "[ai]"):
            job = section(lead_brief(work_items), "Helper agents", "##")
            for wanted in ("Start each helper agent in the worktree or scratch folder it works in", "run `cd <folder>` alone and then call `Agent`", "`cd` back", "`herdr agent start`", "a pane that is in the folder of the helper", "Where you can't set the start folder", "give the helper full paths"):
                with self.subTest(work_items=work_items, wanted=wanted):
                    self.assertIn(wanted, job)

    def test_the_page_holds_a_template_with_places_for_the_paths(self):
        template = section(DOCS.read_text(encoding="utf-8"), "Talk to the Principal", "###").partition("```text\n")[2].partition("```")[0]
        for wanted in ("<folder>", "<full path>"):
            with self.subTest(wanted=wanted):
                self.assertIn(wanted, template)


if __name__ == "__main__":
    unittest.main()
