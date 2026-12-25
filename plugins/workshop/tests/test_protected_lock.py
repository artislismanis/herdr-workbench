"""A run's agents can't edit `.mcp.json` or a `.claude` folder while it works, and your own session in the worktree can once it doesn't."""

import isolation  # noqa: F401
import inspect
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fakes import OnAPr  # noqa: E402
from workshop.doctor import unguarded  # noqa: E402
from workshop.engine_base import SETTINGS  # noqa: E402
from workshop.pipeline import blocks, load  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import ToolError, Tools, agent_settings, keep_on_resume, launch_profile, protected_edits, worktree_edit  # noqa: E402

PROTECTED = (".mcp.json", ".claude/skills/x/SKILL.md", "packages/web/.mcp.json", "packages/web/.claude/skills/x/SKILL.md")
OPEN = ("src/app.py", "claude/skills/x/SKILL.md", "docs/mcp.json")


def repo() -> Path:
    work = Path(tempfile.mkdtemp())
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    return work


def denied(text: str) -> list[str]:
    return json.loads(text)["permissions"]["deny"]


def refused(work: Path, deny: list[str]) -> list[str]:
    """Which of the paths above the edit rules match, by git itself, as Claude Code's docs say these are gitignore patterns."""
    start = f"Edit(/{work}"
    ignore = Path(tempfile.mkdtemp()) / "ignore"
    ignore.write_text("".join(f"{rule[len(start):-1]}\n" for rule in deny if rule.startswith(start)))
    done = subprocess.run(["git", "-c", f"core.excludesFile={ignore}", "check-ignore", "--no-index", *PROTECTED, *OPEN], cwd=work, capture_output=True, text=True)
    return done.stdout.splitlines()


class Launched(unittest.TestCase):
    def start(self, step: str) -> tuple[Path, list[str], list[str]]:
        work, flag = repo(), Path(tempfile.mkdtemp()) / "agent-settings" / "a.json"
        with mock.patch("workshop.tools.run", side_effect=lambda *a, **k: str(work / ".git") if a[0] == "git" else ""):
            Tools().start_agent("a", "p1", Path("/runs/x"), work=work, launch=launch_profile(blocks()[step], work, skills=False), flag=flag)
        return work, denied(flag.read_text()), denied((work / ".claude" / "settings.local.json").read_text())

    def test_a_builder_is_refused_them_at_any_depth_and_nothing_else(self):
        work, *both = self.start("build")
        for deny in both:
            self.assertEqual(refused(work, deny), list(PROTECTED))

    def test_a_read_only_step_is_refused_them_too(self):
        work, *both = self.start("tasks")
        for deny in both:
            self.assertLessEqual(set(protected_edits(work)), set(deny))
            self.assertEqual(refused(work, deny), [*PROTECTED, *OPEN])

    def test_the_lead_tab_a_talk_and_a_one_off_call_are_not(self):
        work = repo()
        for how in ({}, {"lead": True}, {"changes_nothing": True}):
            self.assertEqual(refused(work, agent_settings(work, **how)["permissions"]["deny"]), [], how)


class HandedOver(unittest.TestCase):
    def test_each_handover_drops_the_rule_wherever_it_came_from(self):
        work = repo()
        plain = denied(keep_on_resume(work, "", ""))
        launch = launch_profile(blocks()["build"], work, skills=False)
        text = json.dumps({"permissions": {"deny": protected_edits(work)}})
        for _ in range(2):
            text = keep_on_resume(work, "", "", text, launch=launch)
            self.assertEqual(refused(work, denied(text)), list(PROTECTED))
            text = keep_on_resume(work, "", "", text, launch=launch.handed_over())
            self.assertEqual(sorted(denied(text)), sorted(plain))
        self.assertIn(f"Edit(/{work}/.claude/settings*.json)", denied(text))


class Doctor(unittest.TestCase):
    def gap(self, process: bool = True, local: bool = True) -> str:
        work = repo()
        launch = launch_profile(blocks()["build"], work, skills=False)
        flags = agent_settings(work, base="main")["permissions"]["deny"] + (protected_edits(work) if process else [])
        file = keep_on_resume(work, "", "", base="main", launch=launch if local else launch._replace(settings=launch.settings | {"permissions": {}}))
        with mock.patch("workshop.doctor.Tools") as fake, mock.patch("workshop.doctor.token_gap", return_value=""):
            fake().launched_settings.return_value = {"permissions": {"deny": flags}, "autoMemoryEnabled": False}
            fake().local_settings.return_value = file
            fake().offered_tools.return_value = []
            return unguarded(work, "p", 0, "main", launch=launch)

    def test_it_wants_the_rule_in_both_places(self):
        self.assertEqual(self.gap(), "")
        self.assertIn("the deny list is missing from its process", self.gap(process=False))
        self.assertIn("the deny list is missing from .claude/settings.local.json", self.gap(local=False))


class Ends(OnAPr):
    """The engine, with local settings that hold the deny rules of each launch, as the real ones do."""

    def setUp(self):
        super().setUp()
        self.tools.work.mkdir()
        for name in ("start_agent", "keep_settings"):
            self.hold_rules(name)

    def hold_rules(self, name: str) -> None:
        real = getattr(self.tools, name)

        def called(*args, **kwargs):
            given = inspect.signature(real).bind(*args, **kwargs).arguments
            launch = given["launch"].handed_over() if given.get("handover") else given["launch"]
            deny = ["Bash(old)", *launch.settings.get("permissions", {}).get("deny", [])]
            self.tools._local = lambda *_: json.dumps({"permissions": {"deny": deny}})
            return real(*args, **kwargs)

        setattr(self.tools, name, called)

    def rules(self, work: Path | None = None) -> list[str]:
        """The rules in the local settings, which must be those workshop puts back."""
        work = work or self.tools.work
        self.assertEqual(json.loads(self.engine.store.read(SETTINGS)[str(work)]["wrote"]), json.loads(self.tools.local))
        held = denied(self.tools.local)
        self.assertIn("Bash(old)", held)
        return [rule for rule in held if rule in protected_edits(work)]

    def assert_locked(self, work: Path | None = None) -> None:
        self.assertEqual(self.rules(work), protected_edits(work or self.tools.work))

    def answer(self, run: Run, step: str, text: str) -> Run:
        (self.engine.store.files(run) / f"{step}.md").write_text(text)
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def deliver(self) -> Run:
        self.tools.pr = ""
        steps = [{"id": "build", "kind": "agent", "prompt": "build.md"}, {"id": "open-pr", "kind": "draft_pr"}]
        run = self.engine.start("r", "7", self.root, "main", {"name": "x", "steps": steps}, self.source)
        self.assert_locked()
        return self.answer(run, "build", "Done\n")

    def fix(self) -> tuple[Run, Path]:
        """A CI fix at work in the checkout of a delivery."""
        work = self.root / "delivered"
        work.mkdir()
        self.engine.store.save(Run(repo="r", key="7", repo_path=str(self.root), base="main", pipeline=load("ticket"), worktree=str(work), branch="workshop/7", pane="p1", pr=self.URL, stands="finished"))
        run = self.engine.start("r", "ci-7", self.root, "main", load("fix-ci"), self.source, pr=self.URL, fixing=True)
        self.assert_locked(work)
        return run, work

    def test_a_fix_that_ends_leaves_the_delivery_without_the_rule(self):
        self.assertFalse(self.tools.read_token)
        _, work = self.fix()
        self.engine._end_fixes(self.URL, "merged")
        self.assertEqual(self.rules(work), [])

    def test_the_rule_stays_while_another_run_works_in_the_checkout(self):
        for token in ("", "t"):
            with self.subTest(token=token):
                self.setUp()
                _, work = self.fix()
                other = Run(repo="r", key="reply-7", repo_path=str(self.root), base="main", pipeline=load("reply"), worktree=str(work), pr=self.URL, replying=True, stands="finished")
                self.engine.store.save(other)
                self.tools.read_token = token
                self.engine._release(other)
                self.assert_locked(work)

    def test_a_reply_that_ends_leaves_none(self):
        self.tools.pr = {"isDraft": False}
        run = self.engine.start("r", "reply-7", self.root, "main", load("reply"), self.source, pr=self.URL, replying=True)
        self.assert_locked()
        (self.engine.store.files(run) / "replies.json").write_text("[]")
        run = self.answer(run, "reply", "## Decision\nAsk: post them?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nVERDICT: REPLIED\n")
        self.assertEqual((run.stands, run.worktree, self.rules()), ("finished", str(self.tools.work), []))

    def test_a_review_that_ends_leaves_none(self):
        run = self.engine.start("r", "pr-7", self.root, "main", load("review"), self.source, pr=self.URL)
        self.assert_locked()
        run = self.answer(run, "ai-review", "VERDICT: COMMENT\n")
        self.assertEqual((run.stands, run.worktree, self.rules()), ("finished", str(self.tools.work), []))

    def test_a_finished_checkout_that_cant_go_is_left_without_it(self):
        run = self.engine.start("r", "ci-7", self.root, "main", load("fix-ci"), self.source, pr=self.URL, fixing=True)
        self.assert_locked()
        self.tools.remove_worktree = mock.Mock(side_effect=ToolError("it has uncommitted changes"))
        self.engine._end_fixes(self.URL, "closed")
        self.assertEqual((self.engine.store.load("r", run.key).worktree, self.rules()), (str(self.tools.work), []))

    def test_a_delivery_leaves_none_however_it_reaches_you(self):
        def fails(*args, **kwargs):
            raise ToolError("hunk didn't open a review.")

        for way in ("hunk", "no hunk", "marked ready"):
            with self.subTest(way):
                self.setUp()
                if way == "no hunk":
                    self.tools.open_review = fails
                self.engine._auto_approves = lambda *_, way=way: "ticket" if way == "marked ready" else ""
                run = self.deliver()
                self.assertEqual((run.stands, run.opened, self.rules()), ("finished", way == "marked ready", []))

    def handed_over_beside(self, status: str, lead: str, starts: bool = True) -> Run:
        """A rework that ends while a fix of the same PR is at work in the checkout."""
        run = self.deliver()
        (self.engine.store.files(run) / "rework.md").write_text("Rename x to y.")
        self.tools.pr = {"isDraft": True, "state": "OPEN"}
        run = self.engine.rework(run)
        self.engine.store.save(Run(repo="r", key="ci-7", repo_path=str(self.root), base="main", pipeline=load("fix-ci"), worktree=run.worktree, pr=self.URL, fixing=True, stands=status))
        self.tools.pr = run.pr
        real = self.engine.review

        def review(*args):
            real(*args)
            self.tools.statuses[run.agent] = lead
            self.tools.start_fails = not starts

        self.engine.review = review
        return self.answer(run, "build", "Done\n")

    def test_a_handover_leaves_it_for_a_fix_still_at_work(self):
        for status in ("working", "stop"):
            for lead in ("idle", "gone"):
                with self.subTest(stands=status, lead=lead):
                    self.setUp()
                    run = self.handed_over_beside(status, lead)
                    self.assertEqual((run.stands, self.tools.handovers[-1]), ("finished", lead == "gone"))
                    self.assert_locked()

    def test_a_lead_that_fails_to_start_leaves_it_for_the_fix_too(self):
        run = self.handed_over_beside("working", "gone", starts=False)
        self.assertEqual((run.stands, self.engine.store.events(run)[-1]["type"]), ("finished", "review_failed"))
        self.assert_locked()

    def test_a_restack_that_ends_drops_it_unless_a_fix_is_at_work(self):
        for on_a_pr in (False, True):
            for busy in (False, True):
                with self.subTest(on_a_pr=on_a_pr, busy=busy):
                    self.setUp()
                    run = self.deliver()
                    run.pr, run.replying = self.URL, on_a_pr
                    run.pipeline["steps"].append({"id": "restack", "kind": "agent"})
                    self.engine._lock_protected(run, True)
                    self.assert_locked()
                    if busy:
                        self.engine.store.save(Run(repo="r", key="ci-7", repo_path=str(self.root), base="main", pipeline=load("fix-ci"), worktree=run.worktree, pr=self.URL, fixing=True, stands="working"))
                    self.engine._finish(run)
                    self.assertEqual((run.stands, self.rules()), ("finished", protected_edits(self.tools.work) if busy else []))

    def test_settings_that_cant_be_written_dont_stop_a_handover(self):
        self.tools.restore_settings = mock.Mock(side_effect=OSError("No space left on device"))
        run = self.deliver()
        self.assertEqual(run.stands, "finished")
        self.assertIn("No space left on device", [e.get("reason") for e in self.engine.store.events(run) if e["type"] == "check_failed"])

    def test_settings_that_cant_be_written_dont_stop_a_restack(self):
        for on_a_pr in (False, True):
            with self.subTest(on_a_pr=on_a_pr):
                self.setUp()
                run = self.deliver()
                run.pr, run.replying = self.URL, on_a_pr
                run.pipeline["steps"].append({"id": "restack", "kind": "agent"})
                self.engine._lock_protected(run, True)
                self.engine.store.save(Run(repo="r", key="ci-7", repo_path=str(self.root), base="main", pipeline=load("fix-ci"), worktree=run.worktree, pr=self.URL, fixing=True, stands="finished" if on_a_pr else "running"))
                run.stands, run.step = "working", len(run.pipeline["steps"])
                self.tools.restore_settings = mock.Mock(side_effect=OSError("No space left on device"))
                run = self.engine.advance(run)
                self.assertEqual(run.stands, "finished")
                self.assertIn("No space left on device", [e.get("reason") for e in self.engine.store.events(run) if e["type"] == "check_failed"])

    def test_a_rework_puts_it_back_for_the_same_agent_and_the_next_handover_drops_it(self):
        run = self.deliver()
        started = len(self.tools.started)
        (self.engine.store.files(run) / "rework.md").write_text("Rename x to y.")
        self.tools.pr = {"isDraft": True, "state": "OPEN"}
        run = self.engine.rework(run)
        self.assertEqual((run.stands, len(self.tools.started)), ("working", started))
        self.assert_locked()
        self.tools.pr = run.pr
        run = self.answer(run, "build", "Done\n")
        self.assertEqual((run.stands, self.rules()), ("finished", []))

    def test_settings_an_agent_changed_come_back_with_the_rule(self):
        run, work = self.fix()
        self.tools.local = "{}"
        self.engine._restore_settings(run)
        self.assert_locked(work)


if __name__ == "__main__":
    unittest.main()
