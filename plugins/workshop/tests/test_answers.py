import isolation  # noqa: F401
import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_patch import cli_patch  # noqa: E402
from fakes import Case, acted, to_draft  # noqa: E402

from workshop import answers, lead  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.engine_base import RETRY_AFTER  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import Comment  # noqa: E402
from workshop.tick import ask_lead  # noqa: E402
from workshop.tools import UsageLimit  # noqa: E402

LINE = "Name migrations by date."


class Recording(Case):
    """Each thing you say at a stop is kept once, and nothing workshop or the Operator does is."""

    def asked(self):
        run = self.start()
        (self.kept() / "ask.md").write_text("Ask: Which API?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        return self.engine.advance(run)

    def held(self):
        return self.park_gone(self.start())

    def gate(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def said(self):
        return [(e["act"], e["answer"]) for e in answers.entries(self.engine.store)]

    def one(self, stop, act, expected):
        self.setUp()
        run = stop()
        question = run.reason
        act(run)
        self.assertEqual(self.said(), [expected])
        entry = answers.entries(self.engine.store)[0]
        self.assertEqual((entry["question"], entry["repo"], entry["key"], len(entry["at"])), (question, "repo", "DE-1", 20))

    def comment(self, text):
        def act(run):
            self.source.said = [Comment(run.blocked_at + 1, True, "me", text)]
            self.engine.unblock(run)

        return act

    def test_each_act_is_kept_once_with_its_question(self):
        self.one(self.asked, lambda run: self.engine.answer(run, "v2"), ("answer", "v2"))
        self.one(self.held, lambda run: self.engine.retry(run, "Use v2"), ("retry", "Use v2"))
        self.one(self.held, lambda run: self.engine.retry(run), ("retry", "retry"))
        self.one(self.held, lambda run: self.engine.accept(run, "Fine"), ("override", "Fine"))
        self.one(self.held, lambda run: self.engine.accept(run), ("override", "override"))
        self.one(self.gate, lambda run: self.engine.approve(run), ("approve", "approve"))
        self.one(self.gate, lambda run: self.engine.reject(run, "Split it"), ("reject", "Split it"))
        self.one(self.asked, self.comment("Use v2"), ("comment", "Use v2"))
        self.one(self.held, self.comment("Try again"), ("comment", "Try again"))
        self.one(self.held, self.comment("/ai retry Use v2"), ("retry", "Use v2"))
        self.one(self.held, self.comment("/ai override"), ("override", "override"))

    def test_an_answer_the_cli_routes_at_a_gate_with_no_step_to_go_to_is_kept_once(self):
        for typed, expected in (("", ("approve", "approve")), ("Split it", ("reject", "Split it"))):
            self.setUp()
            run = self.gate()
            run.current.pop("then")
            self.engine.save(run)
            sent = ["send-to", "DE-1", typed] if typed else ["approve", "DE-1", self.engine.choices(run)[0][0][0]]  # the option's own label
            config = self.root / "config.toml"
            config.write_text("", encoding="utf-8")
            with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": str(self.root)}), cli_patch("Engine", return_value=self.engine), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(sent), 0)
            self.assertEqual((self.said(), len(acted(self.engine))), ([expected], 1))

    def test_what_nobody_typed_is_not_kept(self):
        run = self.asked()
        lead.settle(self.engine, run, {"question": run.reason, "answer": "x", "rule": "r", "suggest": ""})
        self.assertEqual(self.said(), [])
        self.setUp()
        run = self.held()  # getting here took a rule's retry
        self.assertTrue([e for e in self.engine.store.history() if e["type"] == "rule_retried"])
        lead.settle_stopped(self.engine, run, {"seen": {"suggest": "Gone."}, "retry": True, "note": "", "step": "tasks"})
        self.assertEqual(self.said(), [])
        self.setUp()
        self.engine.answer(self.asked(), "Merged: #1.", who="Workshop, on the person's go,", where="with merge-listed")
        self.assertEqual(self.said(), [])
        self.setUp()
        run = self.asked()
        (self.kept() / "ask.md").unlink()
        self.engine.answered_in_pane(run)
        self.assertEqual(self.said(), [])

    def test_the_log_reads_newest_first(self):
        self.assertEqual(answers.listing(self.engine.store), "No answers kept yet.")
        run = self.asked()
        answers.record(self.engine.store, run, "answer", "first")
        answers.record(self.engine.store, run, "answer", "second")
        shown = answers.listing(self.engine.store)
        self.assertLess(shown.index("A: second"), shown.index("A: first"))
        self.assertIn("repo/DE-1 answer\nQ: tasks asks: Ask: Which API?", shown)


class Proposals(Case):
    def setUp(self):
        super().setUp()
        self.shared = self.root / "config" / "workflow.md"
        env = mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(self.shared.parent / "prompts"), "WORKSHOP_REPOS": str(self.root / "repos")})
        env.start()
        self.addCleanup(env.stop)

    def answered(self, repo="etl", key="DE-1", answer="By date."):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        run.repo, run.key, run.reason = repo, key, f"Ask: How should {repo} name migrations?"
        answers.record(self.engine.store, run, "answer", answer)
        return run

    def look(self, *proposals):
        self.tools.replies = [json.dumps({"proposals": list(proposals)})]
        ask_lead(self.engine, {})

    def proposal(self, cites, **more):
        return {"line": LINE, "why": "Asked twice.", "answers": cites, **more}

    def twice(self):
        self.answered()
        self.answered("sync", "7")

    def events(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def looks(self):
        return [one for one in self.tools.asked if "Propose a standing decision" in one["prompt"]]

    def test_recurring_answers_are_proposed_once(self):
        self.twice()
        self.look(self.proposal([1, 2]))
        ask_lead(self.engine, {})  # nothing new since
        self.assertEqual(len(self.looks()), 1)
        self.assertEqual(self.looks()[0]["tags"], {"role": "operator", "step": "operator"})
        self.answered("vault", "9")
        self.look(self.proposal([1, 2, 3], line="Date the migrations."))
        self.assertEqual([p["line"] for p in lead.pending(self.engine)], [LINE])
        self.assertEqual(len(self.tools.notes), 1)
        self.assertEqual(len(self.events("spent")), 2)
        card = lead.cards(self.engine)
        for part in (f"Add the standing decision: {LINE}", "etl/DE-1", "sync/7", "A: By date.", f"Into: {self.shared}, which every repo reads (a new file)"):
            self.assertIn(part, card)
        self.assertFalse(self.shared.exists())

    def test_a_failed_notification_makes_no_second_look(self):
        self.twice()
        with mock.patch.object(self.tools, "notify", side_effect=OSError("no herdr")), self.assertRaises(OSError):
            self.look(self.proposal([1, 2]))
        ask_lead(self.engine, {})
        self.assertEqual(len(self.looks()), 1)
        self.assertEqual([p["line"] for p in lead.pending(self.engine)], [LINE])

    def test_what_the_answers_dont_back_is_never_asked(self):
        self.answered()
        self.look(self.proposal([]), self.proposal([9]), self.proposal([1]), self.proposal([1], line="Two\nlines", beyond="x"), self.proposal("1"))
        self.assertEqual(lead.pending(self.engine), [])
        self.answered()
        self.look()  # a ticket-specific answer, and a model that proposes nothing
        self.assertEqual(lead.pending(self.engine), [])
        self.answered()
        self.look(self.proposal([1], beyond="It's how the team names every one."))
        self.assertEqual(len(lead.pending(self.engine)), 1)

    def test_a_line_already_decided_is_not_asked(self):
        self.shared.parent.mkdir(parents=True)
        self.shared.write_text(f"## Standing decisions\n\n- {LINE}\n", encoding="utf-8")
        self.twice()
        self.look(self.proposal([1, 2]))
        self.assertEqual(lead.pending(self.engine), [])

    def own_file(self, repo, text="- Stacks: git-spice.\n"):
        file = self.root / "repos" / repo / "workflow.md"
        file.parent.mkdir(parents=True)
        file.write_text(text, encoding="utf-8")
        return file

    def test_answers_on_two_repos_go_to_the_shared_file_even_where_the_newest_has_its_own(self):
        own = self.own_file("sync")
        self.twice()
        self.look(self.proposal([1, 2]))
        card = lead.cards(self.engine)
        self.assertIn(f"Into: {self.shared}, which every repo reads (a new file), as the answers come from more than one repo", card)
        self.assertEqual(lead.decide(self.engine, "go", "1"), f"Written to {self.shared}.")
        self.assertIn(LINE, self.shared.read_text(encoding="utf-8"))
        self.assertNotIn(LINE, own.read_text(encoding="utf-8"))

    def test_answers_on_one_repo_go_to_its_own_file(self):
        own = self.own_file("etl")
        self.answered()
        self.answered(key="DE-2")
        self.look(self.proposal([1, 2]))
        card = lead.cards(self.engine)
        self.assertIn(f"Into: {own}\n", card)
        self.assertNotIn("more than one repo", card)
        lead.decide(self.engine, "go", "1")
        self.assertIn(LINE, own.read_text(encoding="utf-8"))
        self.assertFalse(self.shared.exists())

    def test_a_line_in_the_shared_file_is_not_asked_of_a_repo_with_its_own(self):
        self.own_file("sync")
        self.shared.parent.mkdir(parents=True)
        self.shared.write_text(f"## Standing decisions\n\n- {LINE}\n", encoding="utf-8")
        self.twice()
        self.look(self.proposal([1, 2]))
        self.assertEqual(lead.pending(self.engine), [])

    def test_a_go_writes_the_line(self):
        self.twice()
        self.look(self.proposal([1, 2]))
        self.assertEqual(lead.decide(self.engine, "go", "1"), f"Written to {self.shared}.")
        self.assertIn(f"## Standing decisions\n- {LINE}\n", self.shared.read_text(encoding="utf-8").replace("\n\n-", "\n-"))
        self.assertEqual((len(self.events("decision_kept")), lead.pending(self.engine)), (1, []))
        with self.assertRaises(ToolError):
            lead.decide(self.engine, "go", "1")

    def test_a_no_writes_nothing_and_holds_for_every_repo(self):
        self.twice()
        self.look(self.proposal([1, 2]))
        lead.decide(self.engine, "no", "1")
        self.answered("vault", "8")
        self.answered("vault", "9")
        self.look(self.proposal([3, 4], line=f"- {LINE.upper()}"), self.proposal([2, 3], line="Reworded."))
        self.assertEqual((lead.pending(self.engine), self.shared.exists()), ([], False))

    def test_a_secret_is_neither_shown_nor_written(self):
        token = "ghp_" + "a1B2c3D4e5F6" * 3
        self.answered(answer=f"Use {token}.")
        self.answered("sync", "7")
        self.look(self.proposal([1, 2], line=f"Use {token}."))
        card = lead.cards(self.engine)
        self.assertNotIn(token, card)
        with self.assertRaisesRegex(ToolError, "looks like a GitHub token"):
            lead.decide(self.engine, "go", "1")
        self.assertFalse(self.shared.exists())

    def test_the_commands_show_the_log_and_take_your_go(self):
        self.twice()
        self.look(self.proposal([1, 2]))
        config = self.root / "config.toml"
        config.write_text("", encoding="utf-8")
        self.throttle.hold_new = lambda running: ""

        def said(*argv):
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": str(self.root)}), cli_patch("Engine", return_value=self.engine), contextlib.redirect_stdout(out):
                self.assertEqual(main(list(argv)), 0)
            return out.getvalue()

        self.assertIn("sync/7 answer\nQ: Ask: How should sync name migrations?\nA: By date.", said("answers"))
        self.assertIn(f"1. Add the standing decision: {LINE}", said("decisions"))
        self.assertIn("proposed standing decisions: 1, see workshop decisions", said("status"))
        self.assertIn(f"Written to {self.shared}.", said("decisions", "go", "1"))
        self.assertEqual(said("decisions"), "No standing decisions are proposed.\n")

    def test_it_is_off_with_the_lead_and_stops_at_the_cap(self):
        self.answered()
        self.assertIsNone(lead.consult_proposals(self.engine, {"enabled": False}))
        self.assertIsNone(lead.consult_proposals(self.engine, {"daily_usd": 0}))
        self.assertEqual(self.looks(), [])

    def test_a_look_the_usage_limit_refused_waits_for_the_reset(self):
        self.twice()
        resets = self.now + 3600
        self.tools.replies = [UsageLimit("limit", resets)]
        ask_lead(self.engine, {})
        self.now = resets
        ask_lead(self.engine, {})
        self.assertEqual(len(self.looks()), 1)
        self.now = resets + RETRY_AFTER
        self.look(self.proposal([1, 2]))
        self.assertEqual((len(self.looks()), len(lead.pending(self.engine))), (2, 1))

    def test_a_failed_look_is_not_repeated_until_a_new_answer(self):
        self.twice()
        self.tools.replies = ["not JSON"]
        ask_lead(self.engine, {})
        ask_lead(self.engine, {})
        self.assertEqual((len(self.looks()), len(self.events("check_failed"))), (1, 1))
        self.answered("vault", "9")
        ask_lead(self.engine, {})
        self.assertEqual(len(self.looks()), 2)

    def test_a_go_never_makes_a_repos_own_file_again(self):
        own = self.own_file("etl", "# Workflow choices\n")
        self.answered()
        self.answered(key="DE-2")
        self.look(self.proposal([1, 2]))
        own.unlink()
        with self.assertRaisesRegex(ToolError, "has gone"):
            lead.decide(self.engine, "go", "1")
        self.assertEqual((own.exists(), self.shared.exists(), len(lead.pending(self.engine))), (False, False, 1))

    def test_after_a_go_another_repos_question_is_answered_from_it(self):
        self.twice()
        self.look(self.proposal([1, 2]))
        lead.decide(self.engine, "go", "1")
        run = self.engine.start("vault", "V-1", self.root, "main", to_draft(), self.source)  # neither of the repos it came from
        (self.engine.store.files(run) / "ask.md").write_text("Ask: How are migrations named?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        self.tools.replies = [json.dumps({"answer": "By date.", "rule": f"- {LINE}", "suggest": ""})]
        run = lead.look(self.engine, self.engine.advance(run), {})
        self.assertIn(f"- {LINE}", self.tools.asked[-1]["prompt"])
        answered = self.events("lead_answered")[0]
        self.assertEqual((run.stands, answered["repo"], answered["rule"]), ("working", "vault", f"- {LINE}"))

    def test_the_question_look_never_reads_the_log(self):
        self.answered(answer="SENTINEL-ANSWER")
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        (self.kept() / "ask.md").write_text("Ask: How are migrations named?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        run = self.engine.advance(run)
        lead.look(self.engine, run, {})
        self.assertNotIn("SENTINEL-ANSWER", self.tools.asked[-1]["prompt"])
        self.assertIn("How are migrations named?", self.tools.asked[-1]["prompt"])


if __name__ == "__main__":
    unittest.main()
