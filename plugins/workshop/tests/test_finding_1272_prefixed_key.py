"""`workshop focus` finds the PR of a top item whose key has a source prefix."""

import isolation  # noqa: F401
import unittest

from test_focus import PR, World, focus


class PrefixedKey(World):
    def test_a_pr_that_names_the_ticket_of_a_prefixed_key_gives_no_line(self):
        for item, title in (("r/gh:12", "12: Fix it"), ("r/jira:ABC-12", "ABC-12 Fix it")):
            with self.subTest(item):
                self.store.write(focus.TOP, {"item": item})
                self.poll(prs=[{"url": PR, "title": title, "mine": True, "move": "you"}])
                self.assertEqual(self.said("top"), "")


if __name__ == "__main__":
    unittest.main()
