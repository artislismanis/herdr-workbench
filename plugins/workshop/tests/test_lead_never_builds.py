import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_workstream_lead import Lead  # noqa: E402
from workshop.tools import lead_brief  # noqa: E402

DOCS = Path(__file__).resolve().parents[3] / "docs" / "reference" / "lead-agent.md"
WT_OPEN = "~/.config/herdr/bin/wt-open"


def section(text: str, heading: str, level: str) -> str:
    return text.partition(f"\n{level} {heading}\n")[2].partition(f"\n{level} ")[0]


class LeadTab(unittest.TestCase):
    def test_the_brief_keeps_delivery_out_of_the_chat(self):
        for work_items in ("", "[ai]"):
            job = section(lead_brief(work_items), "Never build", "##")
            for wanted in ("never build", "code or doc change", "quick fix", "a work item", "`workshop start <repo> <key>`", "main checkout", WT_OPEN, "`herdr agent start", "`herdr agent prompt", "`agent_not_ready`", "`agent_blocked`", "unblock", "in step", "surveys", "slows", "no deny list", "open a draft PR and never merge or post", "ask the person to open the worktree", "`herdr worktree list", "`herdr pane list", "`herdr agent read <name>`", "Ask the person to answer there, then send the task", "Propose each fix as a work item"):
                with self.subTest(work_items=work_items, wanted=wanted):
                    self.assertIn(wanted, job)


class WorkstreamLead(Lead):
    def test_the_briefing_keeps_delivery_out_of_the_chat(self):
        self.on()
        self.open()
        brief = self.opened[-1][1]
        for wanted in ("never build", "code or doc change", "quick fix", "wait for the person's go", "`workshop start <repo> <key>`", "main checkout", WT_OPEN, "`herdr agent start", "`herdr agent prompt", "`agent_not_ready`", "`agent_blocked`", "unblock", "in step", "surveys", "slows", "no deny list", "open a draft PR and never merge or post", "ask the person to open the worktree", "`herdr worktree list", "`herdr pane list", "`herdr agent read <name>`", "ask the person to answer in its pane. Then send the task", "propose each fix as a work item", "all within that go"):
            with self.subTest(wanted=wanted):
                self.assertIn(wanted, brief)


class Docs(unittest.TestCase):
    def test_the_page_says_neither_lead_builds(self):
        page = DOCS.read_text(encoding="utf-8")
        for heading in ("The Lead", "Talk to the Principal"):
            with self.subTest(heading=heading):
                self.assertIn("never builds", section(page, heading, "###"))


if __name__ == "__main__":
    unittest.main()
