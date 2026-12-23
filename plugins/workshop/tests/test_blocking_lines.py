"""A finding blocks only where it says how it is met, what it costs and what caused it: features/blocking_lines.md."""

import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import scoring  # noqa: E402
from workshop.features.blocking_lines import ALWAYS, ASKED, LINES, lacking  # noqa: E402
from workshop.pipeline import contract_text, expand, validate  # noqa: E402
from workshop.review import as_notes, finding_blocks, findings, with_gaps  # noqa: E402
from fakes import Case  # noqa: E402

PROMPTS = ("second-check.md", "ai-review-light.md", "ai-re-review-light.md")
WHY = ("Reached by: a normal run", "Costs: the result", "Caused by: file.py:1")


def rule(text):
    """The rule on what blocks, as a prompt holds it, with the blank line after it."""
    start, end = text.index("A finding is `blocking` only where its body"), text.index(ASKED)
    return text[start : end + len(ASKED)] + "\n\n"


def finding(*body, id="F1", kind="blocking", summary="it breaks"):
    return "\n".join([f"### {id} {kind}: {summary}", "", "file.py:1", *body, "", ""])


def report(*blocks, verdict="CHANGES_NEEDED"):
    return f"## Findings\n\n{''.join(blocks)}VERDICT: {verdict}\n"


class Prompts(unittest.TestCase):
    def test_the_three_hold_the_rule_in_the_same_words_below_the_mark(self):
        texts = [contract_text(name) for name in PROMPTS]
        self.assertEqual(len({rule(text) for text in texts}), 1)
        said = rule(texts[0])
        for words in (*(f"- `{name}:`" for name in LINES), *(f"- `{value}`:" for value in ALWAYS), "a race with no path in normal use", "a file edited by hand or a planted input", "an agent that sets out to get round a guard", "unless the ticket is about that guard"):
            self.assertIn(words, said)
        for text in texts:
            self.assertLess(text.index("<!-- workshop -->"), text.index(said))

    def test_no_other_line_calls_every_reproduced_fault_blocking(self):
        self.assertNotIn("A fault you reproduced is `blocking`", contract_text("second-check.md"))
        for name in PROMPTS:
            self.assertNotIn("by the list above", contract_text(name))

    def test_the_full_prompts_dont_ask_for_the_lines(self):
        for name in ("ai-review.md", "ai-re-review.md", "security.md", "security-re-review.md", "independent-review.md"):
            self.assertNotIn(ASKED, contract_text(name))

    def test_the_pages_and_the_row_name_the_lines(self):
        root = Path(__file__).resolve().parents[3]
        pages = {name: (root / "plugins/workshop/workshop/features" / name).read_text(encoding="utf-8") for name in ("trial.md", "second_check.md")}
        pages["workflow.md"] = next(line for line in (root / "docs/reference/workflow.md").read_text(encoding="utf-8").splitlines() if line.startswith("| Second check |"))
        for page, text in pages.items():
            for name in (*LINES, "Always blocks"):
                with self.subTest(page=page, name=name):
                    self.assertIn(f"`{name}:`", text)


class Lines(unittest.TestCase):
    def lacks(self, *body, **how):
        return "F1" in lacking(report(finding(*body, **how)))

    def test_all_three_lines_block_and_each_is_needed(self):
        self.assertFalse(self.lacks(*WHY))
        for at, name in enumerate(LINES):
            for left in ([], [f"{name}:"], [f"**{name}:** "], ["```", WHY[at], "```"]):
                with self.subTest(name=name, left=left):
                    self.assertIn(f"lacks `{name}:`.", lacking(report(finding(*WHY[:at], *left, *WHY[at + 1 :])))["F1"])

    def test_a_line_counts_in_bold_or_as_a_bullet(self):
        for form in ("- {}: {}", "**{}:** {}", "* **{}**: {}", "`{}:` {}"):
            with self.subTest(form):
                self.assertFalse(self.lacks(*(form.format(*line.split(": ", 1)) for line in WHY)))

    def test_four_values_always_block_and_no_other(self):
        for value in ALWAYS:
            for line in (f"Always blocks: {value}", f"- **Always blocks:** `{value}`."):
                self.assertFalse(self.lacks(line), line)
        for value in ("", "yes", "a race", "insecurity", "metadata", "done"):
            self.assertTrue(self.lacks(f"Always blocks: {value}"), value)

    def test_a_value_counts_with_other_words_round_it(self):
        for value in ("security fault", "a security fault", "Security (path traversal)", "`security`: no owner check", "security, data", "_security_", "done line (the second one)", "lost data", "an empty test"):
            self.assertFalse(self.lacks(f"Always blocks: {value}"), value)

    def test_a_heading_that_starts_security_always_blocks(self):
        for summary in ("**Security:** a leak", "Security fault: a leak", "Security - a leak"):
            self.assertFalse(self.lacks(summary=summary), summary)
        for summary in ("Securities: a leak", "Unconfirmed: Security: a leak"):
            self.assertTrue(self.lacks(summary=summary), summary)

    def test_the_other_kinds_keep_theirs(self):
        for kind in ("needs you", "pre-existing", "note"):
            self.assertFalse(self.lacks(kind=kind))

    def test_one_turned_keeps_its_id_heading_and_body(self):
        for head in ("### F1 blocking: blocking: it breaks", "### F1 (a.py:1) blocking: blocking: it breaks", "- F1 (a.py:1) Blocking: blocking: it breaks"):
            with self.subTest(head):
                text = report(f"{head}\n\nThe body.\n\n", finding(*WHY, id="F2"))
                once = as_notes(text, lacking(text))
                self.assertEqual([(f["id"], f["kind"], f["summary"]) for f in findings(once)], [("F1", "note", "blocking: it breaks"), ("F2", "blocking", "it breaks")])
                self.assertIn("The body.", finding_blocks(once)["F1"])
                self.assertEqual(as_notes(once, lacking(text)), once)

    def test_the_known_gaps_go_ahead_of_how_to_revert(self):
        self.assertEqual(with_gaps("Text.\n\n## How to revert\n\nRevert.\n", ["- one", "- one"]), "Text.\n\n## Known gaps\n\n- one\n\n## How to revert\n\nRevert.\n")


class Reviews(Case):
    """A run at `ai-review`, on an arm of the trial of the light prompts."""

    writes_notes = True

    def setUp(self):
        super().setUp()
        none = str(self.root / "none")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": none, "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)

    def at_review(self, arm="trial", steps=("implement", "ai-review", "pr-text")):
        self.engine.store.note("repo", "prep-DE-1", "rated", risk="low", by="you", suggested="")
        trial = {"prompt": "ai-review-light.md", "again": "ai-re-review-light.md", "share": 50}
        pipeline = validate(expand({"steps": list(steps), "step": {"ai-review": {"model": "opus", "trial": trial}}}, "mine"))
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        with mock.patch.object(scoring.RNG, "random", return_value={"trial": 0.1, "main": 0.9}[arm]):
            return self.finish_agent(run, run.step_agent, "implement")

    def review(self, run, *blocks, verdict="CHANGES_NEEDED", step="ai-review"):
        return self.finish_agent(run, run.step_agent, step, report(*blocks, verdict=verdict))

    def written(self, run):
        return (self.engine.store.files(run) / "ai-review.md").read_text(encoding="utf-8")

    def turned(self):
        return [(e["step"], e["ids"]) for e in self.engine.store.history() if e["type"] == "downgraded"]

    def test_a_missing_line_makes_a_note_and_all_three_block(self):
        for name, body, goes in (("none", WHY, "implement"), *((LINES[n], WHY[:n] + WHY[n + 1 :], "ai-review") for n in range(3))):
            with self.subTest(missing=name):
                self.setUp()
                run = self.review(self.at_review(), finding(*body))
                self.assertEqual(run.current["id"], goes)
                (found,) = findings(self.written(run))
                self.assertEqual((found["kind"], self.turned()), ("blocking", []) if name == "none" else ("note", [("ai-review", ["F1"])]))
                self.assertEqual(f"lacks `{name}:`" in self.written(run), name != "none")

    def test_the_reviewer_is_asked_for_the_verdict_and_the_note_reaches_the_pr_text(self):
        run = self.review(self.at_review(), finding())
        told = self.tools.prompts[-1][1]
        self.assertIn("the verdict is `VERDICT: PASS`", told)
        self.assertIn("notes.json", told)
        self.assertEqual(self.tools.asked, [])  # no model checks a finding that sends nothing back
        run = self.review(run, finding(*WHY), verdict="PASS")  # it writes `blocking` back, with the lines
        self.assertEqual((run.current["id"], self.engine._gaps(run)), ("pr-text", ["- it breaks"]))
        self.assertEqual(self.turned(), [("ai-review", ["F1"])])

    def test_a_reviewer_that_keeps_its_verdict_sends_nothing_back(self):
        run = self.at_review()
        for _ in range(3):
            self.assertEqual(run.current["id"], "ai-review")
            run = self.review(run, finding())
        self.assertEqual(run.current["id"], "pr-text")
        self.assertTrue(self.written(run).endswith("VERDICT: PASS\n"))

    def test_only_the_finding_that_blocks_goes_back_and_the_note_stays_listed(self):
        run = self.review(self.at_review(), finding(*WHY), finding(id="F2", summary="a race"))
        self.assertEqual((run.current["id"], self.turned()), ("implement", [("ai-review", ["F2"])]))
        self.assertEqual(self.engine._gaps(run), ["- a race"])

    def test_a_security_fault_with_words_round_its_value_goes_back_and_stays_out_of_the_pr_text(self):
        run = self.review(self.at_review(), finding("Always blocks: security (path traversal)"))
        self.assertEqual((run.current["id"], self.turned(), self.engine._gaps(run)), ("implement", [], []))

    def test_a_round_whose_prompt_didnt_ask_keeps_it_blocking(self):
        run = self.review(self.at_review("main"), finding())
        self.assertEqual((run.current["id"], self.turned()), ("implement", []))
        self.setUp()  # a review under way as this was installed
        run = self.at_review()
        (self.engine.store.files(run) / "prompt-ai-review-1.md").write_text("Review it.\n", encoding="utf-8")
        run = self.review(run, finding())
        self.assertEqual((run.current["id"], self.turned()), ("implement", []))

    def test_security_keeps_it_blocking_beside_a_light_review(self):
        run = self.at_review(steps=("implement", "ai-review", "security", "pr-text"))
        run = self.review(run, verdict="PASS")
        self.assertEqual(run.current["id"], "security")
        run = self.review(run, finding(), step="security")
        text = (self.engine.store.files(run) / "security.md").read_text(encoding="utf-8")
        self.assertEqual((findings(text)[0]["kind"], self.turned()), ("blocking", []))


if __name__ == "__main__":
    unittest.main()
