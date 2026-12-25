"""Each step and the Principal are told to save text with Write and Edit, by the full path: features/denied.md."""

import isolation  # noqa: F401
import re
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from fakes import Case  # noqa: E402
from test_denied import own_step, shipped_prompts  # noqa: E402
from workshop import workstream_lead  # noqa: E402
from workshop.pipeline import prompt_text  # noqa: E402
from workshop.tools import lead_brief  # noqa: E402

BOTH = (
    "Save any text you write with the Write or Edit tool",
    "from the start",
    "That covers reports, PR text, docs and code.",
    "Bash is for the output of a command, such as a test log. It is also for a change that a tool of the repo makes.",
    "Give the full path each time. A deny rule reads a short path from the folder you started in.",
)
STEP = (
    *BOTH,
    "from the start, not only after a refusal.",
    "Read a file that is already there before you write over it. Write refuses a file you haven't read.",
    "Where a Bash save was refused, save that text with Write instead.",
    "A refused Write or Edit is a denial like any other. Never go back to Bash for it.",
)
BY_BASH = re.compile(r"heredoc|<<|\bcat >|\btee\b|\bscripts?\b", re.IGNORECASE)
ALLOWED = (  # each has one of those words and asks for no text to be saved that way
    "Don't write it with a heredoc, a redirect or a script.",
    "with another tool, a script, a wrapper or a subagent",
    "here that script is missing",
    "and a script in a temporary folder",  # turns a PDF or CSV into pictures
    "your scripts and logs go in a temporary folder",
)


def by_bash(text):
    for words in ALLOWED:
        text = text.replace(words, "")
    return BY_BASH.findall(text)


class Told(Case):
    def assert_said(self, text, words, where):
        for line in words:
            self.assertIn(line, text, where)

    def test_every_shipped_steps_prompt_has_the_rule(self):
        for name in shipped_prompts():
            self.assert_said(prompt_text(name), STEP, name)

    def test_a_step_of_your_own_has_the_rule(self):
        self.assert_said(own_step(self), STEP, "own step")

    def test_the_lead_brief_has_the_rule_with_and_without_work_items(self):
        for work_items in ("", "[ai]"):
            self.assert_said(lead_brief(work_items), BOTH, f"tickets={work_items!r}")


class NoPromptAsksForBash(unittest.TestCase):
    def test_no_prompt_asks_for_a_heredoc_or_a_script(self):
        files = [*(PLUGIN / "workshop" / "prompts").glob("*.md"), PLUGIN / "lead-chat.md"]
        texts = {path.name: path.read_text(encoding="utf-8") for path in files}
        texts["workstream_lead.PROMPT"] = workstream_lead.PROMPT
        for name, text in texts.items():
            self.assertEqual(by_bash(text), [], name)

    def test_the_check_finds_a_prompt_that_asks_for_one(self):
        for said in ("Write the report with a heredoc.", "cat > {run}/pr.md", "Save it with a Python script.", "python3 - <<'EOF'", "Pipe it to tee."):
            self.assertTrue(by_bash(said), said)


if __name__ == "__main__":
    unittest.main()
