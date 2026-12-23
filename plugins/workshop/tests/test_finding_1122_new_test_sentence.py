"""A builder must not be told that `proof` refuses a new test which it lets through."""

import isolation  # noqa: F401
import unittest

from workshop.engine_base import step_prompt
from workshop.pipeline import load, prompt_text
from workshop.proof import weakened
from workshop.store import Run

PLAIN_NEW_TEST = """diff --git a/tests/test_a.py b/tests/test_a.py
--- a/tests/test_a.py
+++ b/tests/test_a.py
@@ -3,0 +4,2 @@
+    def test_new_case(self):
+        self.assertEqual(total([]), 0)
"""


class Finding(unittest.TestCase):
    def test_a_builder_is_not_told_that_a_plain_new_test_is_refused(self):
        pipeline = load("ticket")
        step = next(step for step in pipeline["steps"] if step["id"] == "implement")
        text = step_prompt(Run(repo="", key="7", repo_path="", base="main", pipeline=pipeline), step, prompt_text(step["prompt"]), {})
        self.assertEqual(list(weakened(PLAIN_NEW_TEST)), [])
        self.assertNotIn("A new test in an old test file is refused", text)


if __name__ == "__main__":
    unittest.main()
