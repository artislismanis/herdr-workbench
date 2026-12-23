import isolation  # noqa: F401
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import launch, pack, workstreams  # noqa: E402
from workshop.engine_base import built_parts  # noqa: E402
from workshop.features import plan_check  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import Case  # noqa: E402
from test_plan_check import repo  # noqa: E402

BEFORE = {"a.py": "def one():\n    return 1\n\n\ndef two():\n    return 2\n"}
AFTER = {"a.py": "def one():\n    return 3\n\n\ndef two():\n    return 2\n"}
PIPELINE = {"name": "ticket", "steps": [{"id": "tasks"}, {"id": "implement"}, {"id": "qa"}]}
CODE = "class Run:\n    a: int = 0\n    b: int = 0\n\n\nEVENTS = {\n    \"x\": 1,\n    \"y\": 2,\n}\n\n\ndef one():\n    return 1\n"
FIELD, ROW = "    b: int = 0\n", "    \"y\": 2,\n"
HELD = "Waits for DE-0, which has changed `a.py#one` too, until its PR merges."


class BuiltParts(Case):
    """A run that has left implement is counted by what its branch changes, not by its plan."""

    def setUp(self):
        super().setUp()
        self.engine.overlap_waits_for = lambda run: "merge"

    def other(self, after=AFTER, step=2, plan=("a.py",), before=BEFORE, **fields):
        work = Path(self.root) / "other"
        repo(work, before, after)
        run = Run("repo", "DE-0", "/x", "main", PIPELINE, step=step, worktree=str(work), files_planned=list(plan), files_at=500.0, begun=500.0, **fields)
        self.engine.store.save(run)
        return run

    def tasks_ends(self, planned):
        return self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", f"FILES: {planned}\nVERDICT: READY\n")

    def reason_beside(self, before, after, planned):
        """Why a run with this plan waits beside a built run that turned `before` into `after`."""
        self.other(after={"s.py": after}, before={"s.py": before})
        run = self.start()
        repo(Path(run.worktree), {"s.py": before}, {"s.py": before})
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", f"FILES: {planned}\nVERDICT: READY\n")
        self.engine.store.path("repo", "DE-1").unlink()
        shutil.rmtree(Path(self.root) / "other")
        (self.engine.store.root / "built_parts.json").unlink()
        return run.reason

    def failures(self):
        return [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed" and e["reason"].startswith("built parts")]

    def test_a_built_run_holds_only_a_run_that_shares_what_it_changed(self):
        self.other()
        for planned, reason in (("a.py#two", ""), ("a.py#one", HELD)):
            with self.subTest(planned=planned):
                self.assertEqual(self.tasks_ends(planned).reason, reason)
                self.engine.store.path("repo", "DE-1").unlink()

    def test_a_built_run_that_only_adds_to_a_class_or_dict_holds_no_run_that_names_it(self):
        added, row = (FIELD, FIELD + "    new: int = 0\n"), (ROW, ROW + "    \"new\": 3,\n")
        for edits, planned, part in (
            ([added], "s.py#Run", ""),
            ([added], "s.py#Run.mine+", ""),
            ([row], "s.py#EVENTS", ""),
            ([row], "s.py#EVENTS.mine+", ""),
            ([added], "s.py#Run.new+", "s.py#Run.new"),
            ([row], "s.py#EVENTS.new+", "s.py#EVENTS.new"),
            ([added], "s.py#Run.mine", "s.py#Run.new"),
            ([added, ("a: int = 0", "a: int = 1")], "s.py#Run", "s.py#Run"),
            ([added, ("a: int = 0", "a: int = 1")], "s.py#Run.mine+", "s.py#Run"),
            ([("    a: int", "    c: int")], "s.py#Run.mine+", "s.py#Run"),
            ([(FIELD, "")], "s.py#Run.mine+", "s.py#Run"),
            ([row, ("\"x\": 1", "\"x\": 9")], "s.py#EVENTS.x", "s.py#EVENTS.x"),
            ([row, ("\"x\": 1", "\"x\": 9")], "s.py#EVENTS", "s.py#EVENTS.x"),
            ([(ROW, "")], "s.py#EVENTS.y", "s.py#EVENTS.y"),
            ([row, ("\"x\": 1", "\"x\": 9")], "s.py#EVENTS.y", ""),
            ([added, ("return 1", "return 2")], "s.py#Run s.py#one", "s.py#one"),
            ([added, ("return 1", "return 2")], "s.py", "s.py#one"),
        ):
            after = CODE
            for edit in edits:
                after = after.replace(*edit)
            with self.subTest(after=after, planned=planned):
                self.assertEqual(self.reason_beside(CODE, after, planned), part and f"Waits for DE-0, which has changed `{part}` too, until its PR merges.")

    def test_a_built_new_method_holds_what_its_planned_mark_did_and_an_old_one_still_holds(self):
        old = "    def old(self):\n        return 1\n"
        code = CODE.replace(FIELD, f"{FIELD}\n{old}")
        new = "\n    @cached\n    def new(self):\n        def inner():\n            return 2\n\n        return inner\n"
        added, changed = (old, old + new), ("        return 1\n", "        return 3\n")
        for edits, planned, part in (
            ([added], "s.py#Run", ""),
            ([added], "s.py#Run.old", ""),
            ([added], "s.py#Run.mine()+", ""),
            ([added], "s.py#Run.new()+", "s.py#Run.new"),
            ([added], "s.py#Run.new+", "s.py#Run.new"),
            ([added], "s.py", "s.py#Run.new"),
            ([changed], "s.py#Run", "s.py#Run.old"),
            ([changed], "s.py#Run.old()+", "s.py#Run.old"),
            ([added, changed], "s.py#Run", "s.py#Run"),
            ([added, changed], "s.py#Run.mine()+", "s.py#Run"),
            ([(old, "")], "s.py#Run", "s.py#Run.old"),
        ):
            after = code
            for edit in edits:
                after = after.replace(*edit, 1)
            with self.subTest(after=after, planned=planned):
                self.assertEqual(self.reason_beside(code, after, planned), part and f"Waits for DE-0, which has changed `{part}` too, until its PR merges.")

    def test_a_run_that_has_not_left_implement_counts_by_its_plan(self):
        self.other(step=1)
        self.assertEqual(self.tasks_ends("a.py#two").reason, "Waits for DE-0, which plans to change `a.py#two` too, until its PR merges.")

    def test_a_run_sent_back_to_implement_counts_by_its_diff(self):
        self.other(step=1, ran=["tasks", "implement"])
        self.assertEqual(self.tasks_ends("a.py#two").reason, "")

    def test_a_held_run_goes_on_once_the_diff_shares_nothing_with_it(self):
        other = self.other(step=1)
        run = self.tasks_ends("a.py#two")
        other.step = 2
        self.engine.store.save(other)
        self.now += 61
        run = self.engine.advance(run)
        self.assertEqual((run.reason, run.phase), ("", "prompted"))

    def test_a_waiting_run_counts_by_its_diff_at_the_priority_hold_and_at_pass(self):
        self.other(step=1, plan=("a.py#one",))
        self.source.labels = lambda key: ["priority"] if key == "DE-0" else []
        work = Path(self.root) / "mine"
        repo(work, BEFORE, AFTER)
        steps = [s | {"kind": "agent"} for s in PIPELINE["steps"]]
        run = Run("repo", "DE-1", "/x", "main", PIPELINE | {"steps": steps}, step=2, worktree=str(work), files_planned=["a.py#two"])
        self.assertTrue(self.engine._held_for_files(run))
        self.assertEqual(self.engine.accept(run).waived, ["DE-0"])

    def test_committed_parts_still_hold_beside_uncommitted_work(self):
        other = self.other(plan=("b.py",))
        (Path(other.worktree) / "new.py").write_text("x = 1\n", encoding="utf-8")
        self.tools.changes = lambda work: ["?? new.py"]
        self.assertIn("a.py#one", self.tasks_ends("a.py#one").reason)

    def test_a_later_commit_counts(self):
        other = self.other()
        self.assertEqual(built_parts(self.engine.store, self.tools, other), ["a.py#one"])
        repo(Path(other.worktree), {}, {"b.py": "x = 1\n"})
        self.tools.heads[0] = "moved"
        self.assertIn("b.py", built_parts(self.engine.store, self.tools, other))

    def test_a_branch_with_no_change_counts_by_its_plan(self):
        other = self.other(after=BEFORE, plan=("a.py#two",), branch="de-0")

        def git(*args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=other.worktree, check=True, capture_output=True)

        git("checkout", "-qb", "de-0")
        (Path(other.worktree) / "a.py").write_text(AFTER["a.py"], encoding="utf-8")
        git("stash")
        self.real_git()
        self.assertIsNone(built_parts(self.engine.store, self.tools, other))
        self.assertIn("plans to change `a.py#two`", self.tasks_ends("a.py#two").reason)

    def test_a_branch_that_changes_only_an_import_holds_nothing(self):
        other = self.other(after={"a.py": "import os\n\n\n" + BEFORE["a.py"]}, branch="de-0")
        subprocess.run(["git", "checkout", "-qb", "de-0"], cwd=other.worktree, check=True, capture_output=True)
        self.real_git()
        self.assertEqual(built_parts(self.engine.store, self.tools, other), [])
        self.assertEqual(self.tasks_ends("a.py").reason, "")

    def test_the_last_read_counts_once_the_checkout_has_gone(self):
        other = self.other()
        built_parts(self.engine.store, self.tools, other)
        other.worktree = ""
        self.assertEqual(built_parts(self.engine.store, self.tools, other), ["a.py#one"])

    def real_git(self):
        for name in ("checked_out", "current_branch", "head", "changes", "changed_parts", "changed_lines"):
            fake, real = getattr(self.tools, name), getattr(Tools, name).__get__(self.tools)
            setattr(self.tools, name, lambda work, *rest, fake=fake, real=real: (real if (Path(work) / ".git").exists() else fake)(work, *rest))

    def test_a_checkout_off_the_branch_of_the_run_counts_by_the_plan(self):
        other = self.other(plan=("a.py#two",), branch="de-0")

        def git(*args):
            subprocess.run(["git", *args], cwd=other.worktree, check=True, capture_output=True)

        git("checkout", "-qb", "de-0")
        self.real_git()
        for move in (("--detach", "origin/main"), ("-B", "elsewhere", "origin/main")):
            with self.subTest(move=move):
                git("checkout", "-q", *move)
                self.tools.begin_tick()
                self.assertIsNone(built_parts(self.engine.store, self.tools, other))
                self.assertIn("plans to change `a.py#two`", self.tasks_ends("a.py#two").reason)
                self.engine.store.path("repo", "DE-1").unlink()
        git("checkout", "-q", "de-0")
        self.tools.begin_tick()
        self.assertEqual(built_parts(self.engine.store, self.tools, other), ["a.py#one"])

    def test_a_hung_git_call_runs_into_a_limit(self):
        hung = Path(self.root) / "bin" / "git"
        hung.parent.mkdir()
        hung.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
        hung.chmod(0o755)
        tools, work = Tools(), Path(self.root)
        with mock.patch.dict(os.environ, {"PATH": f"{hung.parent}:{os.environ['PATH']}"}), mock.patch.object(pack, "SECONDS", 0.2):
            for read in (tools.head, tools.changes, tools.current_branch, lambda w: tools.ahead(w, "main")):
                with self.assertRaisesRegex(ToolError, "ran past"):
                    read(work)

    def test_a_failed_read_waits_for_the_next_tick(self):
        other, asked = self.other(), []

        def broken(work, base, ref):
            asked.append(ref)
            raise ToolError("no origin/main")

        self.tools.changed_parts = broken
        for reads in (1, 2):
            self.tools.begin_tick()
            for _ in range(3):
                self.assertIsNone(built_parts(self.engine.store, self.tools, other))
            self.assertEqual(len(asked), reads)
        self.assertEqual(self.failures(), ["built parts: ToolError('no origin/main')"])

    def test_a_damaged_file_of_kept_parts_reads_as_empty(self):
        self.other()
        cfg = {"repos": {"repo": {"overlap_waits_for": "merge"}}}
        workstreams.keep_one(self.engine.store, "repo", "DE-2", ["a.py#one"])
        for text in ("{", "[]", '{"repo/DE-0": 1}'):
            with self.subTest(text=text):
                (self.engine.store.root / "built_parts.json").write_text(text, encoding="utf-8")
                self.assertEqual(launch.overlap_held(self.engine, cfg, "repo", "DE-2", None), HELD)

    def test_an_unread_diff_leaves_the_plan_and_is_logged_once(self):
        self.other()

        def broken(work, base, ref):
            raise ToolError("no origin/main")

        self.tools.changed_parts = broken
        run = self.tasks_ends("a.py#two")
        self.assertIn("plans to change `a.py#two`", run.reason)
        self.now += 61
        self.engine.advance(run)
        self.assertEqual(self.failures(), ["built parts: ToolError('no origin/main')"])

    def test_a_queued_ticket_is_checked_against_the_diff(self):
        self.other()
        cfg = {"repos": {"repo": {"overlap_waits_for": "merge"}}}
        for listed, reason in (("a.py#two", ""), ("a.py#one", HELD)):
            with self.subTest(listed=listed):
                workstreams.keep_one(self.engine.store, "repo", "DE-2", [listed])
                self.assertEqual(launch.overlap_held(self.engine, cfg, "repo", "DE-2", None), reason)

    def test_plan_checked_still_compares_the_plan(self):
        other = self.other()
        built_parts(self.engine.store, self.tools, other)
        plan_check.pr_opened(self.engine, other, Path(other.worktree))
        [checked] = [e for e in self.engine.store.history() if e["type"] == "plan_checked"]
        self.assertEqual((checked["planned"], checked["changed"]), (["a.py"], ["a.py#one"]))

    def test_plan_checked_gives_a_new_field_with_no_mark(self):
        other = self.other(after={"s.py": CODE.replace(FIELD, FIELD + "    new: int = 0\n")}, before={"s.py": CODE})
        other.files_planned = ["s.py#Run.new+", "s.py#Run.later+"]
        plan_check.pr_opened(self.engine, other, Path(other.worktree))
        [checked] = [e for e in self.engine.store.history() if e["type"] == "plan_checked"]
        self.assertEqual((checked["planned"], checked["changed"], checked["missed"], checked["unused"]), (["s.py#Run.new", "s.py#Run.later"], ["s.py#Run.new"], [], ["s.py#Run.later"]))


if __name__ == "__main__":
    unittest.main()
