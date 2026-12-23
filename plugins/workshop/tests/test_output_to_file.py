import isolation  # noqa: F401
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.pipeline import MARK, contract_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
PROMPTS = ROOT / "plugins" / "workshop" / "workshop" / "prompts"
RULE = "Send all output of a test or lint run to a file in your scratchpad, then read the summary lines from that file. Never run a suite again to see its result."
RUNS = re.compile(r"the repo's own commands|run the repo's (own )?checks|otherwise run them|the failing check again|\{suite\}|(?<!or )\brun (the|its) (repo's )?(own )?(full )?(tests?|test suite|suite|lint|checks)\b|unittest|pytest|\bbats\b|lint\.sh", re.IGNORECASE)
LINE = "Run a full test suite or a full lint as `workshop suite -- <command>`. Only one then runs at a time on this machine."
KNOWN = {"ai-re-review-light.md", "ai-re-review.md", "ai-review-light.md", "ai-review.md", "fix-ci.md", "fix-commit.md", "fix-conflict.md", "fix-copilot.md", "fix-finding-test.md", "fix-proof.md", "fix-qa.md", "fix.md", "implement.md", "independent-review.md", "premise-reset.md", "reply-rework.md", "restack.md", "rework.md"}


class OutputToFile(unittest.TestCase):
    def test_each_prompt_that_runs_checks_keeps_the_rule_where_no_repo_can_replace_it(self):
        texts = {path.name: contract_text(path.name) for path in PROMPTS.glob("*.md")}
        running = {name for name, text in texts.items() if RUNS.search(text)}
        self.assertLessEqual(KNOWN, running)
        for name in sorted(running):
            with self.subTest(prompt=name):
                self.assertIn(RULE, texts[name].rpartition(MARK)[2])

                self.assertIn(LINE, texts[name].rpartition(MARK)[2])

    def test_the_workbench_rules_hold_it(self):
        text = (ROOT / "claude" / "rules" / "workbench.md").read_text(encoding="utf-8")
        self.assertIn(RULE, text)
        self.assertIn(LINE, text)


if __name__ == "__main__":
    unittest.main()
