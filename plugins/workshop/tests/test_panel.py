"""Extra reviewers read a high-risk change beside `ai-review`, and nothing acts on what they find: features/panel.md."""

import isolation  # noqa: F401
import json
import os
import select
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import cost, hidden, profiles  # noqa: E402
from workshop.features import panel  # noqa: E402
from workshop.pipeline import PipelineError  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.gh_login import MADE_UP  # noqa: E402
from workshop.tools import TOKEN_KEYS, Launch, Tools, reviewer_settings  # noqa: E402
from fakes import Case, to_draft  # noqa: E402

PASS = "## Findings\n\nVERDICT: PASS\n"


def report(*findings):
    """A report with these findings, each a kind and a summary."""
    listed = "".join(f"### F{number} {kind}: {summary}\n\nIn `a.py:1`.\n\n" for number, (kind, summary) in enumerate(findings, 1))
    return f"## Findings\n\n{listed}"


class Panel(Case):
    def start(self):
        pipeline = to_draft()
        for step in pipeline["steps"]:
            if step["id"] == "ai-review":
                step["panel"] = ["sonnet", "haiku"]
        return self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)

    def answer(self, number, text, **found):
        folder = self.tools.reviewers[number]["folder"]
        reply = {"result": text, "usage": {"input_tokens": 100, "output_tokens": 10}, "total_cost_usd": 0.5, **found}
        (folder / "answer.json").write_text(json.dumps(reply), encoding="utf-8")
        (folder / "exit").write_text("0\n", encoding="utf-8")

    def tick(self):
        panel.tick_ended(self.engine, {})
        return self.engine.store.load("repo", "DE-1")

    def first_done(self, text=PASS):
        run = self.to_verify()
        return self.finish_agent(run, run.step_agent, "ai-review", text)

    def events(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def stuck(self, text):
        """An `ai-review` that gives no verdict, asked for once more and then stopped."""
        run = self.to_verify()
        for _ in range(2):
            run = self.finish_agent(run, run.step_agent, "ai-review", text)
        self.assertEqual(run.stands, "stop")
        return run

    def merged(self):
        return json.loads((self.kept() / "panel.json").read_text(encoding="utf-8"))

    def failures(self):
        return [e["reason"] for e in self.events("check_failed")]


class Starting(Panel):
    def test_the_first_round_starts_each_extra_reviewer_on_the_files_ai_review_reads(self):
        run = self.to_verify()
        self.assertEqual([r["model"] for r in self.tools.reviewers], ["sonnet", "haiku"])
        commits = {commit for _, commit in self.tools.checkouts}
        self.assertEqual(commits, {run.panel["commit"]})
        self.assertIn(run.checking, run.panel["commit"])
        self.assertEqual([r["work"] for r in self.tools.reviewers], [path for path, _ in self.tools.checkouts])

    def test_an_extra_reviewer_is_led_to_no_report(self):
        run = self.to_verify()
        first, second = self.tools.reviewers
        prompt = (first["folder"] / "prompt.md").read_text(encoding="utf-8")
        for name in ("ai-review.md", "notes.json", "panel.json", str(self.engine.store.files(run))):
            self.assertNotIn(name, prompt)
        self.assertIn(str(first["folder"] / "in" / "work-item.md"), prompt)
        self.assertIn(str(first["folder"] / "in" / "standards.md"), prompt)
        self.assertTrue((first["folder"] / "in" / "work-item.md").exists())
        self.assertEqual([p.name for p in (first["folder"] / "in").glob("*review*")], [])
        self.assertEqual(first["closed"], [self.engine.store.files(run), second["folder"]])

    def test_a_later_round_starts_none(self):
        run = self.first_done(report(("blocking", "it breaks")) + "VERDICT: CHANGES_NEEDED\n")
        run = self.finish_agent(run, run.step_agent or run.agent, "build")
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual(len(self.tools.reviewers), 2)

    def test_an_extra_reviewer_is_refused_the_hidden_tests(self):
        folder = self.root / "hidden-tests"
        with mock.patch.object(self.engine, "_kept_from", return_value=folder):
            self.to_verify()
        for reviewer in self.tools.reviewers:
            self.assertLessEqual(set(hidden.deny_rules(folder)), set(reviewer["launch"].settings["permissions"]["deny"]))

    def test_a_review_of_a_pr_starts_none(self):
        run = self.to_verify()
        step = run.pipeline["steps"][run.index_of("ai-review")]
        run.panel, run.reviewing = {}, True
        panel.prompted(self.engine, run, step)
        self.assertEqual((run.panel, len(self.tools.reviewers)), ({}, 2))


class Cells(unittest.TestCase):
    def steps(self, name, cell):
        return {step["id"]: step for step in profiles.build(name, cell)["steps"]}

    def test_only_the_shipped_high_cells_have_a_panel(self):
        for name, cell in profiles.shipped().items():
            found = self.steps(name, cell)["ai-review"].get("panel")
            self.assertEqual(found, ["sonnet", "sonnet"] if name.endswith("-high") else None, name)
            self.assertEqual(cell.get("reviewers", 1), 3 if name.endswith("-high") else 1, name)

    def test_only_a_cell_turns_the_panel_on(self):
        with self.assertRaisesRegex(PipelineError, "set by a cell's reviewer_models"):
            profiles.build("S-low", {"step": {"ai-review": {"panel": ["sonnet"]}}})

    def test_a_bad_setting_names_its_key(self):
        for cell, key in (
            ({"reviewers": 0}, "reviewers is"),
            ({"reviewers": 4}, "reviewers is"),
            ({"reviewers": True}, "reviewers is"),
            ({"reviewers": "3"}, "reviewers is"),
            ({"reviewers": 3, "reviewer_models": ["sonnet"]}, "reviewer_models"),
            ({"reviewers": 2}, "reviewer_models"),
            ({"reviewer_models": ["sonnet"]}, "reviewer_models"),
            ({"reviewers": 2, "reviewer_models": [""]}, "reviewer_models"),
        ):
            with self.subTest(cell=cell), self.assertRaisesRegex(PipelineError, key):
                profiles.build("S-high", cell)


class Merging(Panel):
    def test_two_reports_of_one_fault_become_one_entry_and_the_event_holds_no_text(self):
        self.first_done(report(("note", "the name is odd")) + "VERDICT: PASS\n")
        self.answer(0, report(("blocking", "a zero total divides")))
        self.answer(1, report(("note", "a total of nought crashes")))
        self.tools.replies = ["P1 | KEEP | so it is\nP2 | KEEP | nothing guards it\nP3 | SAME P2 | the same line"]
        run = self.tick()
        self.assertIn("raised by reviewer-1", self.tools.asked[-1]["prompt"])
        self.assertIn("raised by reviewer-3", self.tools.asked[-1]["prompt"])
        self.assertEqual([(f["kind"], f["reviewers"], f["kept"]) for f in self.merged()], [("blocking", ["reviewer-2", "reviewer-3"], True), ("note", ["reviewer-1"], True)])
        (event,) = self.events("panel")
        self.assertEqual(event["step"], "ai-review")
        self.assertEqual(sorted(event["models"]), ["reviewer-1", "reviewer-2", "reviewer-3"])
        self.assertEqual(event["models"]["reviewer-3"], "haiku")
        self.assertEqual({key for f in event["findings"] for key in f}, {"id", "kind", "kept", "reviewers"})
        self.assertNotIn("divides", json.dumps(event))
        self.assertTrue(run.panel["done"])
        self.assertEqual(len(self.tools.removed), 3)  # each reviewer's checkout and the check's

    def test_the_cost_is_logged_apart_and_leaves_the_budget_alone(self):
        self.first_done()
        before = cost.total(self.events("claimed") + self.events("spent"))
        self.answer(0, report(("note", "one")))
        self.answer(1, report())
        self.tick()
        spent = [e for e in self.events("spent") if e.get("panel")]
        self.assertEqual([(e["step"], e["usd"]) for e in spent], [("panel", 0.5), ("panel", 0.5), ("panel", 0.05)])
        self.assertEqual(cost.total(self.events("claimed") + self.events("spent")), before)

    def test_kept_comes_first_then_blocking_then_the_most_reviewers(self):
        self.first_done(report(("note", "gone")) + "VERDICT: PASS\n")
        self.answer(0, report(("note", "lone"), ("note", "shared")))
        self.answer(1, report(("note", "shared too"), ("blocking", "alone and unclear")))
        self.tools.replies = ["P1 | DROP | a.py:3 guards it\nP2 | KEEP | yes\nP3 | KEEP | yes\nP4 | SAME P3 | same\nP5 | DROP | no\nP5 | KEEP | yes"]
        self.tick()
        self.assertEqual([(f["id"], f["kept"]) for f in self.merged()], [("P5", True), ("P3", True), ("P2", True), ("P1", False)])
        self.assertEqual(self.merged()[0]["kind"], "blocking")

    def test_two_repeats_that_point_at_each_other_stay_apart(self):
        self.first_done()
        self.answer(0, report(("note", "one")))
        self.answer(1, report(("note", "other")))
        self.tools.replies = ["P1 | SAME P2 | yes\nP2 | SAME P2 | yes"]
        self.tick()
        self.assertEqual([f["id"] for f in self.merged()], ["P1", "P2"])

    def test_a_blocking_finding_from_the_panel_changes_no_route(self):
        run = self.first_done()
        step, status, rounds = run.step, run.stands, dict(run.loops)
        self.answer(0, report(("blocking", "a new fault")))
        self.answer(1, report())
        run = self.tick()
        self.assertEqual(self.merged()[0]["kind"], "blocking")
        self.assertEqual((run.step, run.stands, run.loops), (step, status, rounds))
        self.assertEqual((self.kept() / "ai-review.md").read_text(encoding="utf-8").count("new fault"), 0)

    def test_the_merge_waits_for_ai_review_and_the_run_never_waits_for_the_panel(self):
        run = self.to_verify()
        self.answer(0, report())
        self.answer(1, report())
        run = self.tick()
        self.assertEqual(self.events("panel"), [])
        self.finish_agent(run, run.step_agent, "ai-review", PASS)
        self.tick()
        self.assertEqual(len(self.events("panel")), 1)

    def test_a_review_passed_by_hand_is_still_merged(self):
        self.stuck(report(("note", "half done")))
        self.answer(0, report())
        self.answer(1, report())
        self.tick()
        self.assertEqual(self.events("panel"), [])
        self.engine.accept(self.engine.store.load("repo", "DE-1"))
        self.tick()
        self.assertEqual(self.merged()[0]["reviewers"], ["reviewer-1"])


class Failing(Panel):
    def test_a_reviewer_that_fails_or_writes_no_report_leaves_the_others(self):
        status = self.first_done().stands
        self.answer(0, "I could not do it.")
        self.answer(1, "Overloaded", is_error=True)
        self.assertEqual(self.tick().stands, status)
        self.assertEqual(len(self.failures()), 2)
        self.assertIn("reviewer-2 left no readable report", self.failures()[0])
        self.assertIn("Overloaded", self.failures()[1])
        self.assertEqual(list(self.events("panel")[0]["models"]), ["reviewer-1"])

    def test_a_reviewer_past_its_time_limit_is_stopped(self):
        run = self.first_done()
        self.answer(0, report())
        self.now += run.panel["limit"]
        self.tick()
        self.assertEqual(self.tools.stopped, [5002])
        self.assertEqual(self.failures(), ["panel: reviewer-3 passed its time limit"])
        self.assertEqual(sorted(self.events("panel")[0]["models"]), ["reviewer-1", "reviewer-2"])

    def test_an_ended_reviewer_leaves_no_settings_file(self):
        self.first_done()
        flags = [reviewer_settings(r["folder"]) for r in self.tools.reviewers]
        for flag in flags:
            flag.parent.mkdir(parents=True, exist_ok=True)
            flag.write_text("{}", encoding="utf-8")
        self.answer(0, report())
        self.answer(1, report())
        self.tick()
        self.assertEqual([flag.exists() for flag in flags], [False, False])

    def test_a_reviewer_that_timeout_stopped_says_so(self):
        self.first_done()
        self.answer(1, report())
        (self.tools.reviewers[0]["folder"] / "exit").write_text("124\n", encoding="utf-8")
        self.tick()
        self.assertEqual(self.failures(), ["panel: reviewer-2 passed its time limit"])
        self.assertEqual(self.tools.stopped, [5001])  # what its claude started

    def test_a_reviewer_that_was_killed_is_a_failure(self):
        self.first_done()
        self.tools.dead = {5001, 5002}
        self.tick()
        self.assertEqual(len(self.failures()), 2)

    def test_a_reviewer_that_doesnt_start_costs_the_run_nothing(self):
        self.tools.start_reviewer = mock.Mock(side_effect=ToolError("no claude"))
        run = self.to_verify()
        self.assertEqual(run.stands, "working")
        self.assertEqual(run.panel["waiting"], {})
        self.assertEqual(len(self.failures()), 2)

    def test_a_failed_merge_logs_no_panel(self):
        status = self.first_done().stands
        self.answer(0, report(("note", "one")))
        self.answer(1, report())
        self.tools.replies = [ToolError("claude failed: timed out")]
        self.assertEqual(self.tick().stands, status)
        self.assertEqual(self.events("panel"), [])
        self.assertIn("the merge check failed", self.failures()[0])
        self.assertFalse((self.kept() / "panel.json").exists())


class Ending(Panel):
    def test_a_drop_stops_the_reviewers_and_removes_their_checkouts(self):
        run = self.stuck("no verdict")
        checkouts = [r["work"] for r in self.tools.reviewers]
        self.engine.drop(run)
        self.assertEqual(self.tools.stopped, [5001, 5002])
        self.assertFalse(any(path.exists() for path in checkouts))
        self.answer(0, report(("blocking", "late")))
        self.tick()
        self.assertEqual(self.events("panel"), [])
        self.assertEqual([e for e in self.events("spent") if e.get("panel")], [])

    def test_a_restart_stops_the_old_reviewers(self):
        self.to_verify()
        checkouts = [r["work"] for r in self.tools.reviewers]
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        self.assertEqual(self.tools.stopped, [5001, 5002])
        self.assertFalse(any(path.exists() for path in checkouts))
        self.assertEqual(run.panel, {})


class Real(unittest.TestCase):
    """The real start, with a stand-in `claude`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        for argv in (["init", "-q", "-b", "main"], ["config", "user.email", "t@example.test"], ["config", "user.name", "t"], ["commit", "-q", "--allow-empty", "-m", "base"]):
            subprocess.run(["git", *argv], cwd=self.repo, check=True)

    def test_a_checkout_holds_the_snapshot_and_no_branch_gets_it(self):
        tools = Tools()
        (self.repo / "new.py").write_text("x = 1\n", encoding="utf-8")
        head = tools.head(self.repo)
        commit = tools.commit_tree(self.repo, tools.snapshot(self.repo), head)
        (self.repo / "new.py").write_text("x = 2\n", encoding="utf-8")
        tools.add_checkout(self.repo, self.root / "copy", commit)
        self.assertEqual((self.root / "copy" / "new.py").read_text(encoding="utf-8"), "x = 1\n")
        self.assertEqual(tools.head(self.repo), head)

    def test_a_reviewer_reads_its_prompt_and_answers_in_its_folder(self):
        bin_, folder = self.root / "bin", self.root / "folder"
        bin_.mkdir()
        folder.mkdir()
        (bin_ / "claude").write_text('#!/bin/sh\nprintf "%s\\n" "$@" > ../argv\ncat\n', encoding="utf-8")
        (bin_ / "claude").chmod(0o755)
        (folder / "prompt.md").write_text("read this", encoding="utf-8")
        (folder / "checkout").mkdir()
        closed = self.root / "reports"
        with mock.patch.dict(os.environ, {"PATH": f"{bin_}:{os.environ['PATH']}"}):
            pid = Tools().start_reviewer(folder, folder / "checkout", "sonnet", "high", "main", [], Launch(["--strict-mcp-config"], {"env": {}}), 60, [closed])
            os.waitpid(pid, 0)
        self.assertEqual((folder / "exit").read_text(encoding="utf-8").strip(), "0")
        self.assertEqual((folder / "answer.json").read_text(encoding="utf-8"), "read this")
        argv = (folder / "argv").read_text(encoding="utf-8").split()
        self.assertEqual(argv[:3], ["-p", "--model", "sonnet"])
        self.assertIn("--strict-mcp-config", argv)
        flag = reviewer_settings(folder)
        self.assertEqual(flag.parent.name, "agent-settings")
        self.assertEqual(argv[argv.index("--settings") + 1], str(flag))
        deny = json.loads(flag.read_text(encoding="utf-8"))["permissions"]["deny"]
        self.assertIn(f"Read(/{closed}/**)", deny)
        self.assertIn(f"Edit(/{flag.parent}/**)", deny)

    def reviewer(self, tools, script):
        """A real start in a real checkout, with this as `claude`. Returns the checkout."""
        bin_, folder = self.root / "bin", self.root / "folder"
        bin_.mkdir()
        folder.mkdir()
        (bin_ / "claude").write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        (bin_ / "claude").chmod(0o755)
        (folder / "prompt.md").write_text("read this", encoding="utf-8")
        tools.add_checkout(self.repo, folder / "checkout", tools.head(self.repo))
        with mock.patch.dict(os.environ, {"PATH": f"{bin_}:{os.environ['PATH']}"}):
            os.waitpid(tools.start_reviewer(folder, folder / "checkout", "sonnet", "", "main", [], Launch([], {"env": {}}), 60, []), 0)
        return folder / "checkout"

    def test_an_extra_reviewer_has_the_read_only_token_alone(self):
        work = self.reviewer(Tools("build-token", "read-token", "lead-token"), "env > ../env")
        given = json.loads(reviewer_settings(work.parent).read_text(encoding="utf-8"))["env"]
        ran = dict(line.split("=", 1) for line in (work.parent / "env").read_text(encoding="utf-8").splitlines() if "=" in line)
        for env in (given, ran):
            self.assertFalse({"build-token", "read-token", "lead-token"} & set(env.values()))
        self.assertEqual((given["GH_TOKEN"], [key for key in TOKEN_KEYS if key in ran]), (MADE_UP, []))

    def test_an_extra_reviewer_checkout_has_the_push_hook(self):
        work = self.reviewer(Tools(), "true")
        hooks = Path(subprocess.run(["git", "config", "core.hooksPath"], cwd=work, capture_output=True, text=True, check=True).stdout.strip())
        self.assertIn("refs/heads/main", (hooks / "pre-push").read_text(encoding="utf-8"))

    def test_a_stop_reaches_claude_and_what_it_started(self):
        bin_, folder, alive = self.root / "bin", self.root / "folder", self.root / "alive"
        bin_.mkdir()
        (folder / "checkout").mkdir(parents=True)
        (folder / "prompt.md").write_text("read this", encoding="utf-8")
        os.mkfifo(alive)
        # The pipe ends only once claude and its child are both gone.
        (bin_ / "claude").write_text("#!/bin/sh\nexec 3> ../../alive\ntail -f /dev/null &\necho $$ $! >&3\nwait\n", encoding="utf-8")
        (bin_ / "claude").chmod(0o755)
        read = os.open(alive, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, read)
        with mock.patch.dict(os.environ, {"PATH": f"{bin_}:{os.environ['PATH']}"}):
            pid = Tools().start_reviewer(folder, folder / "checkout", "sonnet", "", "main", [], Launch([], {"env": {}}), 60, [])
        self.assertTrue(select.select([read], [], [], 30)[0])
        started = [int(one) for one in os.read(read, 100).split()]
        Tools().stop_command(pid, 1)
        gone = bool(select.select([read], [], [], 10)[0])
        if not gone:
            for one in started:
                os.kill(one, 9)
        self.assertTrue(gone)


if __name__ == "__main__":
    unittest.main()
