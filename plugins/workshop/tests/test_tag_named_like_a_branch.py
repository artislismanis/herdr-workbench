import isolation  # noqa: F401
import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_land  # noqa: E402
from workshop import lead, learn  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_base import DROPPED, MERGE_HEADS, MERGES, MERGING, Park  # noqa: E402
from workshop.merging import finish_merges, merge, merge_listed  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop import tools  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import Case  # noqa: E402

WHY = "The clone at /c has a tag named `origin/main`, which git reads in place of the branch on origin."


def git(work, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], cwd=work, check=True, capture_output=True, text=True).stdout.strip()


def commit(work, text):
    git(work, "commit", "-q", "--allow-empty", "-m", text)
    return git(work, "rev-parse", "HEAD")


class Look(unittest.TestCase):
    """The look itself, on real git."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        git(self.work, "init", "-q", "-b", "main")
        commit(self.work, "base")
        git(self.work, "remote", "add", "origin", "https://unreachable.invalid/o/r")

    def look(self):
        Tools().look_alikes(self.work, "main", "feat", "")

    def test_a_clone_with_neither_passes_and_so_does_a_name_that_only_starts_the_same(self):
        self.look()
        git(self.work, "tag", "origin/main/sub")
        git(self.work, "branch", "origin/feat/sub")
        self.look()

    def test_a_tag_or_a_local_branch_of_either_name_is_named(self):
        for make, what in ((("tag", "origin/main"), "tag named `origin/main`"), (("tag", "origin/feat"), "tag named `origin/feat`"), (("branch", "origin/main"), "local branch named `origin/main`")):
            with self.subTest(make=make):
                self.setUp()
                git(self.work, *make)
                with self.assertRaises(tools.Shadowed) as found:
                    self.look()
                said = str(found.exception)
                for part in (what, f"clone at {self.work}", "on GitHub first"):
                    self.assertIn(part, said)

    def test_a_command_to_paste_runs_nothing_that_is_in_the_name(self):
        name = "origin/feat;touch${IFS}pwned;x"
        for make, left in (("tag", "tags"), ("branch", "heads")):
            with self.subTest(make=make):
                self.setUp()
                git(self.work, make, name)
                with self.assertRaises(tools.Shadowed) as found:
                    Tools().look_alikes(self.work, name.removeprefix("origin/"))
                commands = re.findall(r"git (?:push|tag|branch) .+?(?=\. Then)", str(found.exception))
                for command in commands:
                    subprocess.run(["bash", "-c", command.replace("<new name>", "kept")], cwd=self.work, capture_output=True)
                self.assertEqual((bool(commands), (self.work / "pwned").exists()), (True, False))
                self.assertEqual(git(self.work, "for-each-ref", f"refs/{left}/{name}"), "")

    def test_a_folder_that_is_no_repo_stops_with_what_git_said(self):
        with tempfile.TemporaryDirectory() as bare, self.assertRaisesRegex(ToolError, "not a git repository"):
            Tools().look_alikes(Path(bare), "main")

    def test_a_second_review_stops_before_the_checkout_moves(self):
        origin = Path(tempfile.mkdtemp())
        git(origin, "init", "-q", "--bare", "-b", "main")
        git(self.work, "remote", "set-url", "origin", str(origin))
        git(self.work, "checkout", "-q", "-b", "feat")
        reviewed = commit(self.work, "reviewed")
        git(self.work, "tag", "origin/feat", commit(self.work, "tagged"))
        commit(self.work, "pushed since")
        git(self.work, "push", "-q", "origin", "main", "feat")
        git(self.work, "checkout", "-q", "--detach", reviewed)
        run = Run(repo="repo", key="review-9", repo_path=str(self.work), base="main", branch="feat", worktree=str(self.work), reviewing=True, pipeline={"steps": []})
        engine = Engine(Tools(), Store(Path(tempfile.mkdtemp())), None, None)
        with self.assertRaises(Park):
            engine._catch_up(run, reviewed)
        self.assertEqual(git(self.work, "rev-parse", "HEAD"), reviewed)


class Steps(Case):
    def setUp(self):
        super().setUp()
        git(self.root, "init", "-q", "-b", "main")
        commit(self.root, "base")

    def test_no_step_starts_while_the_clone_has_the_tag(self):
        self.tools.look_alikes = Tools().look_alikes
        git(self.root, "tag", "origin/main")
        run = self.start()
        self.assertEqual((run.status, self.tools.prompts), ("parked", []))
        self.assertIn("tag named `origin/main`", run.reason)

    def test_a_step_starts_where_there_is_none(self):
        self.tools.look_alikes = Tools().look_alikes
        self.assertEqual(self.start().status, "running")

    def test_a_new_run_looks_for_its_branch_before_it_keeps_the_checkout(self):
        self.tools.look_alikes = Tools().look_alikes
        git(self.root, "tag", "origin/workshop/de-1")
        run = self.start()
        self.assertEqual((run.status, run.worktree, self.tools.prompts), ("parked", "", []))
        self.assertIn("origin/workshop/de-1", run.reason)

    def test_the_notice_at_the_end_says_why_hunk_did_not_open(self):
        bodies = []
        self.tools.notify = lambda title, body: bodies.append(body)
        with mock.patch.object(self.engine, "review", side_effect=tools.Shadowed(WHY)):
            self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertIn(WHY, bodies[-1])

    def test_a_verdict_written_while_the_tag_was_there_never_counts(self):
        run = self.start()
        step, prompts = run.step, len(self.tools.prompts)
        self.tools.shadow = WHY
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.status, run.step, run.reason), ("parked", step, WHY))
        self.tools.shadow, self.tools.statuses["ws-fd420d-de-1"] = "", "idle"
        run = self.engine.resume(run)
        self.assertEqual((run.step, len(self.tools.prompts)), (step, prompts + 1))

    def delivered(self):
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.status, "done")
        self.tools.shadow, self.tools.behind = WHY, 1
        self.tools.reviews.clear()
        return run

    def sent(self):
        return self.tools.pushes, getattr(self.tools, "forced", []), self.tools.reviews

    def test_nothing_is_pushed_posted_or_opened(self):
        run = self.delivered()
        before = self.tools.pushes, [], []
        replying = Run(**{**run.__dict__, "replying": True})
        replied = mock.patch.object(self.source, "reply", create=True)
        work = Path(run.worktree)
        for path, call, stop in (
            ("your fixes", lambda: self.engine.push_fixes(run), tools.Shadowed),
            ("marking ready", lambda: self.engine.ready(run), tools.Shadowed),
            ("a reply you send", lambda: self.engine.send_replies(replying), tools.Shadowed),
            ("a reply that ends", lambda: self.engine._push_reply(replying, work), Park),
            ("a new draft or a stacked move", lambda: self.engine._push(run, work), Park),
            ("a CI or conflict fix", lambda: self.engine._push_ci(run), Park),
            ("opening hunk", lambda: self.engine.review(run), tools.Shadowed),
        ):
            with self.subTest(path), replied as reply, self.assertRaises(stop):
                call()
            self.assertEqual((self.sent(), reply.call_count), (before, 0))

    def test_an_answer_at_a_stopped_ci_step_pushes_nothing(self):
        run = self.delivered()
        before = self.sent()
        run.status, run.phase = "parked", ""
        run = self.engine._watch_on(run, "go on")
        self.assertEqual((run.status, run.reason, self.sent()), ("parked", WHY, before))

    def test_a_ci_fix_with_nothing_counted_as_unpushed_is_not_watched(self):
        run = self.delivered()
        self.tools.behind = 0  # what a tag on the head makes the count
        with self.assertRaises(Park):
            self.engine._push_ci(run)

    def test_an_answer_with_nothing_counted_as_unpushed_leaves_the_checkout(self):
        run = self.delivered()
        self.tools.behind, self.tools.heads = 0, ["mine"]
        self.tools.ci_head = "theirs"
        run.status, run.phase = "parked", ""
        with mock.patch.object(self.engine, "_move_to") as moved:
            run = self.engine._watch_on(run, "go on")
        self.assertEqual((run.status, run.reason, run.phase, moved.call_count), ("parked", WHY, "", 0))

    def stacked(self):
        run = self.delivered()
        self.engine.save(Run(**{**run.__dict__, "key": "DE-0", "branch": "workshop/DE-0"}))
        run.below, run.below_head = "DE-0", "old"
        return run

    def test_a_delivered_stacked_branch_waits_and_you_are_told_once(self):
        run, before, bodies = self.stacked(), self.sent(), []
        self.tools.notify = lambda title, body: bodies.append(body)
        for _ in range(2):
            run = self.engine.restack(run)
        self.assertEqual((run.status, bodies, self.sent()), ("done", [WHY], before))
        self.tools.shadow = ""
        self.engine.restack(run)
        self.assertEqual(self.tools.forced, [run.branch])

    def test_a_stacked_branch_mid_run_parks_once(self):
        run = self.stacked()
        run.status, before = "running", self.sent()
        for _ in range(2):
            run = self.engine.restack(run)
        parked = [e for e in self.engine.store.events(run) if e["type"] == "parked"]
        self.assertEqual((run.status, len(parked), self.sent()), ("parked", 1, before))

    def test_a_command_under_way_ends_before_the_run_stops(self):
        step = {"id": "qa", "kind": "command"}
        pipeline = {"name": "x", "steps": [step, {"id": "tasks", "kind": "agent", "prompt": "tasks.md"}]}
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, commands={"qa": "make test"})
        self.assertEqual(run.command_pid, 4242)
        self.tools.shadow = WHY
        run = self.engine.advance(run)
        self.assertEqual((run.status, self.tools.stopped), ("running", []))
        (self.kept() / "qa.exit").write_text("0\n", encoding="utf-8")
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.reason, self.tools.prompts), ("parked", WHY, []))

    def test_a_stacked_run_looks_for_the_base_at_the_foot_of_the_stack(self):
        foot = self.engine.start("repo", "DE-0", self.root, "trunk", load("gated"), self.source)
        run = Run(**{**foot.__dict__, "key": "DE-1", "base": "workshop/DE-0", "below": "DE-0"})
        self.engine._look_alikes(run)
        self.assertIn("trunk", self.tools.looked)

    def test_the_lead_leaves_it_and_learn_sorts_it_as_safety(self):
        with self.assertRaises(tools.Shadowed) as found:
            git(self.root, "tag", "origin/main")
            Tools().look_alikes(self.root, "main")
        why = str(found.exception)
        self.assertTrue(any(word in why for word in lead.PERSON))
        self.assertEqual(learn._kind(why), "safety")


class Merges(test_land.Lands):
    def setUp(self):
        super().setUp()
        self.tools.shadow = WHY
        self.tools.approve, self.tools.update_branch, self.tools.mark_ready = mock.Mock(), mock.Mock(), mock.Mock()

    def untouched(self):
        calls = self.tools.approve.call_count, self.tools.update_branch.call_count, self.tools.mark_ready.call_count
        self.assertEqual((calls, self.merged), ((0, 0, 0), []))

    def test_workshop_merge_is_refused(self):
        with self.assertRaisesRegex(tools.Shadowed, "origin/main"):
            merge(self.engine, self.cfg(), test_land.URL)
        self.untouched()

    def test_merge_listed_is_refused_before_the_approval(self):
        listing = self.other("DE-5", status="waiting")
        folder = self.engine.store.files(listing)
        (folder / MERGES).write_text(f"{test_land.URL}\n", encoding="utf-8")
        (folder / MERGE_HEADS).write_text(json.dumps({test_land.URL: "a1"}), encoding="utf-8")
        self.engine.person = True
        with mock.patch.object(self.engine, "answer") as answered:
            merge_listed(self.engine, self.cfg(), listing)
        self.assertIn("origin/main", answered.call_args.args[1])
        self.untouched()

    def test_a_merge_the_tick_starts_is_given_up(self):
        for hold in (("", ""), ("wait", "later")):  # a hold that clears by itself must not swallow it
            with self.subTest(hold=hold):
                self.setUp()
                with mock.patch("workshop.features.land.hold_stack", side_effect=[("", ""), hold, hold]):
                    self.tick()
                self.assertIn("origin/main", self.engine.store.read(DROPPED)[test_land.URL]["why"])
                self.untouched()

    def test_a_merge_the_tick_waits_on_is_given_up_and_told(self):
        self.tools.shadow, self.tools.mark_ready = "", lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", test_land.RUNNING))
        self.tick()
        self.tools.shadow = WHY
        with contextlib.redirect_stdout(io.StringIO()):
            finish_merges(self.engine, self.cfg())
        self.assertIn("origin/main", self.engine.store.read(DROPPED)[test_land.URL]["why"])
        self.assertIn("Workshop: #9 wasn't merged", self.tools.notes)
        self.assertEqual(self.merged, [])

    def test_a_name_that_lands_after_the_first_look_gives_up_a_merge_the_hold_would_wait_on(self):
        self.tools.shadow, self.tools.mark_ready = "", lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", test_land.RUNNING))
        self.tick()
        self.tools.ci, self.now = test_land.GREEN, self.now + 200
        looks = mock.Mock(side_effect=[None, tools.Shadowed(WHY)])
        self.tools.look_alikes = looks
        with mock.patch("workshop.merging.hold", side_effect=[("", ""), ("wait", "later")]), contextlib.redirect_stdout(io.StringIO()):
            finish_merges(self.engine, self.cfg())
        self.assertEqual((looks.call_count, self.merged), (2, []))
        self.assertIn("origin/main", self.engine.store.read(DROPPED)[test_land.URL]["why"])

    def test_a_fault_from_github_on_the_way_to_the_look_keeps_the_go(self):
        self.tools.shadow, self.tools.mark_ready = "", lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", test_land.RUNNING))
        self.tick()
        self.tools.pr["baseRefName"], self.tools.stacked = "layer-1", ToolError("gh api failed: HTTP 502")
        with contextlib.redirect_stdout(io.StringIO()):
            finish_merges(self.engine, self.cfg())
        self.assertIn(test_land.URL, self.engine.store.read(MERGING))

    def test_the_look_covers_the_prs_base_the_stacks_foot_and_the_runs_branch(self):
        self.tools.pr["baseRefName"], self.tools.stacked, self.run_.branch = "layer-1", True, "feat"
        self.engine.save(self.run_)
        with self.assertRaises(tools.Shadowed):
            merge(self.engine, self.cfg(), test_land.URL)
        self.assertEqual(self.tools.looked, ["layer-1", "main", "feat"])


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(Merges, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
