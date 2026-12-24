"""The builder writes a design note once one step keeps sending its work back."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import design_note  # noqa: E402
from workshop.pipeline import contract_text, load  # noqa: E402
from workshop.review import findings  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402
from fakes import Case, to_draft  # noqa: E402

ASKED = "## Design note first"
ONE = "### F1 blocking: it leaks\n"
MARKED = ONE + "Small fix: yes\n"
NOTE = "KIND: one\nRULE: keep no text at all\n"


class Rounds(Case):
    def start(self, *kept):
        self.engine.stall_minutes = self.engine.quiet_minutes = 999
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(*kept), self.source, commands={"qa": "make test"})
        for step in run.pipeline["steps"]:
            if step.get("then"):
                for rule in step["then"].values():
                    rule["max"] = 9
        self.tools.replies = ["DIFFERENT | another theory"] * 20  # no diagnostic unless a test wants one
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        return self.build(run)

    def build(self, run, note=None):
        if note:
            (self.kept() / "design-note.md").write_text(note)
        (self.kept() / "premise.md").write_text("PREMISE: a guess\n")
        return self.finish_agent(run, run.step_agent, "implement")

    def qa(self, run, code):
        (self.kept() / "qa.exit").write_text(f"{code}\n")
        return self.engine.advance(run)

    def review(self, run, found=ONE, verdict="CHANGES_NEEDED"):
        if run.current["id"] == "qa":
            run = self.qa(run, 0)
        return self.finish_agent(run, run.step_agent, "ai-review", f"## Findings\n\n{found}\nVERDICT: {verdict}\n")

    def sent(self):
        return self.tools.prompts[-1][1]

    def logged(self, run):
        return [(e["step"], e["by"], e["round"]) for e in self.engine.store.events(run) if e["type"] == "design_note"]

    def test_only_the_second_send_back_asks_for_a_note_and_names_both_reports(self):
        run = self.review(self.start())
        self.assertNotIn(ASKED, self.sent())
        run = self.review(self.build(run))
        text = self.sent()
        for part in (ASKED, "`KIND: one` or `KIND: several`", "`RULE:`", "Don't patch the cases one by one", "Fix what it found, nothing else", "`**Invariant:**`", str(self.kept() / "ai-review.md"), str(self.kept() / "ai-review-1.md")):
            self.assertIn(part, text)

    def test_each_sender_counts_on_its_own(self):
        self.review(self.build(self.qa(self.start(), 1)))
        self.assertNotIn(ASKED, self.sent())

    def test_a_command_step_asks_at_the_same_count(self):
        self.qa(self.build(self.qa(self.start(), 1)), 1)
        self.assertIn(ASKED, self.sent())

    def test_each_later_round_asks_for_a_new_note_and_keeps_the_last(self):
        run = self.build(self.review(self.build(self.review(self.start()))), NOTE)
        run = self.review(run)
        self.assertIn(ASKED, self.sent())
        self.assertFalse((self.kept() / "design-note.md").exists())
        self.assertEqual((self.kept() / "design-note-1.md").read_text(), NOTE)

    def test_only_a_lone_marked_finding_skips_the_note(self):
        cases = {"lone and marked": (MARKED, False), "two marked": (MARKED + MARKED.replace("F1", "F2"), True), "lone, no mark": (ONE, True), "unreadable": ("F1 blocking: odd\n", True)}
        for name, (found, asked) in cases.items():
            with self.subTest(name):
                self.setUp()
                run = self.build(self.review(self.start()))
                self.review(run, found)
                self.assertEqual(ASKED in self.sent(), asked)

    def test_a_retry_keeps_the_count_and_a_restart_clears_it(self):
        run = self.review(self.start())
        self.engine._park(run, "stopped", "broken")
        run = self.engine.retry(run, "again")
        run = self.review(self.build(run))
        self.assertIn(ASKED, self.sent())
        self.build(run, NOTE)
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        self.assertEqual((run.send_backs, run.note, self.engine.facts(run)["design_note"]), ({}, {}, {}))

    def test_your_rework_after_self_review_clears_the_count(self):
        run = self.review(self.start())
        run = self.review(self.build(run), verdict="PASS", found="")
        self.assertEqual(run.send_backs, {"ai-review": 1})
        self.engine._take_back(run, "rework")
        self.assertEqual((run.send_backs, run.note), ({}, {}))

    def test_your_no_and_a_step_that_writes_nothing_are_not_counted(self):
        run = self.start("ci")
        ci = next(s for s in run.pipeline["steps"] if s["id"] == "ci")
        run.step, run.status, run.phase = run.index_of("ci"), "waiting", ""
        run = self.engine.reject(run, "not yet")
        self.assertEqual((run.current["id"], run.send_backs), ("implement", {}))
        design_note.sent_back(self.engine, run, ci, {"id": "pr-text", "kind": "agent", "read_only": True}, "FAILED")
        self.assertEqual((run.send_backs, run.note), ({}, {}))

    def test_a_rule_retry_asks_again(self):
        run = self.review(self.build(self.review(self.start())))
        self.tools.statuses[run.step_agent] = "gone"
        before = len(self.tools.prompts)
        for _ in range(3):
            run = self.engine.advance(run)
            if len(self.tools.prompts) > before:
                break
        self.assertGreater(len(self.tools.prompts), before)
        self.assertIn(ASKED, self.sent())

    def test_a_missing_note_is_told_once_and_the_run_goes_on(self):
        for note in (None, "KIND: one\n", "RULE: x\n"):
            with self.subTest(note=note):
                self.setUp()
                run = self.review(self.build(self.review(self.start())))
                run = self.build(run, note)
                self.assertIn("is missing, or lacks", self.tools.prompts[-1][1])
                self.assertIn(f"then write `{self.kept() / 'implement.md'}` again", self.tools.prompts[-1][1])
                self.assertEqual(run.current["id"], "implement")
                run = self.build(run)
                self.assertEqual((run.current["id"], self.logged(run), run.note), ("qa", [], {}))

    def test_a_note_is_logged_once_and_explain_shows_it(self):
        run = self.review(self.start())
        self.assertEqual(self.engine.facts(run)["design_note"], {})
        run = self.build(self.review(self.build(run)), NOTE)
        run = self.engine.advance(self.engine.advance(run))
        self.assertEqual(self.logged(run), [("implement", "ai-review", 2)])
        self.assertEqual(self.engine.facts(run)["design_note"], {"by": "ai-review", "round": 2, "text": NOTE.strip()})
        self.assertIn("Design note from round 2, sent back by ai-review:\n" + NOTE.strip(), self.engine.explain(run))
        self.assertNotIn("keep no text", (self.engine.store.root / "events.jsonl").read_text())

    def test_explain_takes_terminal_escapes_out_of_the_note(self):
        run = self.build(self.review(self.build(self.review(self.start()))), NOTE + "\x1b[2Jgone\n")
        said = self.engine.explain(run)
        self.assertNotIn("\x1b", said)
        self.assertIn("RULE: keep no text at all\n", said)

    def test_a_failed_step_keeps_the_report_it_writes_over(self):
        run = self.start()
        step = run.current
        for text in ("first", "second"):
            self.engine._fail_step(run, step, text)
        self.assertIn("first", (self.kept() / f"{step['id']}-1.md").read_text())

    def test_the_request_never_has_an_empty_list_of_reports(self):
        run = self.review(self.build(self.review(self.start())))
        for path in self.kept().glob("ai-review*.md"):
            path.unlink()
        self.assertIn(f"those in `{self.kept()}`", design_note.prompt_added(self.engine, run, run.current))

    def test_stats_counts_the_no_that_stops_the_run_at_its_cap(self):
        run = self.start()
        for step in run.pipeline["steps"]:
            for rule in step.get("then", {}).values():
                rule["max"] = 2
        run = self.build(self.review(self.build(self.review(run))), NOTE)
        run = self.review(run)
        self.assertEqual(run.status, "parked")
        self.assertEqual(design_note.figures(self.engine.store.events(run))["with_note"], {"rounds": 1, "sent_back_again": 1})

    def test_the_setting_moves_the_first_note(self):
        for rounds, asked in ((1, [True]), (3, [False, False, True])):
            with self.subTest(rounds):
                self.setUp()
                self.engine.note_rounds = rounds
                run = self.start()
                for expected in asked:
                    run = self.review(run)
                    self.assertEqual(ASKED in self.sent(), expected)
                    run = self.build(run, NOTE if expected else None)

    def test_the_request_waits_for_a_diagnostic_that_is_due(self):
        run = self.start()
        self.tools.tree, self.tools.replies = None, ["SAME | the cache"]
        run = self.qa(self.build(self.qa(run, 1)), 1)
        run = self.qa(self.build(run, NOTE), 1)
        self.assertNotIn(ASKED, self.sent())
        self.assertIn(ASKED, (self.kept() / "held-implement.md").read_text())


class Plain(unittest.TestCase):
    def test_the_setting_must_be_a_whole_number_from_1(self):
        for value in (0, -1, 1.5, "2", True):
            with self.subTest(value=value):
                self.assertIn("[design_note] rounds", design_note.check_settings({"rounds": value}))
        self.assertEqual([design_note.check_settings(table) for table in ({}, {"rounds": 1})], ["", ""])

    def test_the_parser_reads_the_mark_and_leaves_the_rest_alone(self):
        text = "## Findings\n\n### F1 blocking: a\nTried: a guard\n**Small fix:** yes\n\n### F2 blocking: b\n```\nSmall fix: yes\n```\n"
        first, second = findings(text)
        self.assertEqual((first["tried"], first["small"], "small" in second), ("a guard", "yes", False))

    def test_each_review_prompt_says_when_to_mark(self):
        for name in ("ai-review.md", "ai-re-review.md", "ai-review-light.md", "ai-re-review-light.md", "security.md", "security-re-review.md"):
            with self.subTest(name):
                self.assertIn("`Small fix: yes`", contract_text(name))

    def test_stats_compares_rounds_with_a_note_and_without(self):
        def event(kind, key="A", **fields):
            return {"at": "2026-12-23T10:00:00", "repo": "r", "key": key, "type": kind, **fields}

        def back(key="A", by="ai-review", step="implement", verdict="CHANGES_NEEDED"):
            return event("sent_back", key, by=by, step=step, verdict=verdict)

        log = [back(), back(), event("design_note", step="implement", by="ai-review", round=2), back()]
        log += [back("B"), back("B"), back("B", by="qa"), back("B", by="approve", verdict="REJECTED"), back("B", by="open-pr", step="pr-text")]
        self.assertEqual(design_note.figures(log), {"with_note": {"rounds": 1, "sent_back_again": 1}, "without_note": {"rounds": 2, "sent_back_again": 0}})
        self.assertIn("  with a design note: 1 rounds, 1 sent back again", stats(log))
        self.assertIn("  without a design note: 0 rounds, 0 sent back again", stats([back(), back(), event("design_note", step="implement", by="ai-review", round=2)]))
        self.assertEqual(stats_data(log)["design_note"], design_note.figures(log))
        self.assertNotIn("send-back by one step", stats([back()]))


if __name__ == "__main__":
    unittest.main()
