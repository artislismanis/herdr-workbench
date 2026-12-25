"""A number inside a version doesn't name a work item to `workshop focus`."""

import isolation  # noqa: F401
import unittest

from test_focus import PR, World, focus


class VersionNumber(World):
    def test_a_version_in_a_title_keeps_the_line(self):
        for title in ("Bump ruff from 0.17.6 to 0.18.0", "Bump ruff to 17.1"):
            with self.subTest(title):
                self.store.write(focus.TOP, {"item": "r/17"})
                self.poll(prs=[{"url": PR, "title": title, "mine": True, "move": "you"}])
                self.assertIn("Top item r/17 has no live run", self.said("top"))


if __name__ == "__main__":
    unittest.main()
