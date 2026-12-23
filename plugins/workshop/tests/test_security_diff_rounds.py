import isolation  # noqa: F401
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import profiles  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.store import Store  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402


class SecurityDiffRounds(unittest.TestCase):
    """ai-review and then security, as a medium cell runs them. A send-back from security passes ai-review again before security."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)
        by = {s["id"]: s for s in profiles.build("S-medium", profiles.shipped()["S-medium"])["steps"]}
        self.tools.tree, self.tools.touched_files = "tree0", ["a.py"]  # each build changes a file both reviewed
        pipeline = {"name": "x", "steps": [{"id": "implement", "kind": "agent", "prompt": "implement.md"}, by["ai-review"], by["security"]]}
        self.run = self.engine.start("r", "1", self.root, "main", pipeline, self.source)

    def finish(self, step, text):
        if step == "implement":
            self.tools.tree = f"tree{len(self.tools.prompts)}"
        (self.engine.store.files(self.run) / f"{step}.md").write_text(text)
        self.tools.statuses[self.run.step_agent or self.run.agent] = "idle"
        self.run = self.engine.advance(self.run)

    def test_a_second_security_round_reads_from_the_tree_the_first_security_round_saw(self):
        self.tools.replies = ["F1 | KEEP | real"]
        self.finish("implement", "Done\n")
        self.finish("ai-review", "## Findings\n\nVERDICT: PASS\n")
        self.assertEqual(self.run.current["id"], "security")
        first_saw = self.run.checking
        self.assertTrue(first_saw)
        self.finish("security", "## Findings\n\n### F1 blocking: An injection\n\nIn a.py:3.\n\nVERDICT: CHANGES_NEEDED\n")
        self.finish("implement", "Done\n")
        self.finish("ai-review", "## Findings\n\nVERDICT: PASS\n")
        self.assertEqual(self.run.current["id"], "security")
        told = self.tools.prompts[-1][1]
        found = re.search(r"git diff (tree\d+) (tree\d+)", told)
        self.assertTrue(found, "the second security round got no diff of two trees")
        self.assertEqual(found[1], first_saw)
        self.assertNotEqual(found[1], found[2])

    def test_a_first_security_round_that_is_sent_again_still_reads_the_whole_diff(self):
        self.finish("implement", "Done\n")
        self.finish("ai-review", "## Findings\n\nVERDICT: PASS\n")
        self.assertTrue(self.run.reviewed)
        step = self.run.current
        self.assertEqual(step["id"], "security")
        self.assertTrue(self.engine._round(self.run, step))
        self.assertEqual(self.engine._last_seen(self.run, step), "")
        self.assertNotIn("git diff tree", self.tools.prompts[-1][1])

    def test_security_reads_from_its_own_tree_once_a_round_has_finished(self):
        self.finish("implement", "Done\n")
        self.finish("ai-review", "## Findings\n\nVERDICT: PASS\n")
        first_saw = self.run.checking
        self.finish("security", "## Findings\n\nVERDICT: PASS\n")
        self.assertEqual(self.run.seen_by["security"], first_saw)
        self.assertEqual(self.engine._last_seen(self.run, self.run.pipeline["steps"][2]), first_saw)


if __name__ == "__main__":
    unittest.main()
