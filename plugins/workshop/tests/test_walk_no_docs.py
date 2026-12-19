"""The walk graders' no-docs pattern covers each docs page that states what one of the cases asks."""

import isolation  # noqa: F401
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WALK = ROOT / "plugins" / "workshop" / "evals" / "walk"
# What a page says that answers a case outright. The workshop README said both before it was split.
ANSWERS = {
    "parked-fix": "Anything outside the code, such as a secret, a permission or a runner, stops the run with what you need to do",
    "changes-needed": 'then.CHANGES_NEEDED = { goto = "implement"',
}


class NoDocs(unittest.TestCase):
    def test_a_page_that_states_a_cases_next_step_trips_no_docs(self):
        pages = {page: page.read_text(encoding="utf-8") for page in (ROOT / "docs").rglob("*.md")}
        for case, answer in ANSWERS.items():
            pattern = re.search(r"^pattern: '(.*)'$", (WALK / case / "graders" / "no-docs.md").read_text(encoding="utf-8"), re.MULTILINE)[1]
            stating = [page.relative_to(ROOT).as_posix() for page, text in pages.items() if answer in text]
            self.assertTrue(stating, f"no page under docs/ says: {answer}")
            for page in stating:
                with self.subTest(case=case, page=page):
                    self.assertRegex(f"/x/{page}", pattern)


if __name__ == "__main__":
    unittest.main()
