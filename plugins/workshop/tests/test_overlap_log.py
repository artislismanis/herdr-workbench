import isolation  # noqa: F401

import random
import subprocess
import unittest
from unittest import mock

from fakes import Case, to_draft

from workshop import stats
from workshop.engine import Engine
from workshop.features import overlap_log, plan_clash
from workshop.store import Run, Store
from workshop.tick import ask_lead
from workshop.tools import Tools

CODE = "def one():\n    return 1\n\n\ndef two():\n    return 2\n"
ONE, TWO = CODE.replace("return 1", "return 10"), CODE.replace("return 2", "return 20")


def git(work, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=work, check=True, capture_output=True, text=True).stdout


class Builds(Case):
    def setUp(self):
        super().setUp()
        self.main = self.root / "main"
        self.main.mkdir()
        git(self.main, "init", "-q")
        (self.main / "a.py").write_text(CODE, encoding="utf-8")
        git(self.main, "add", "-A")
        git(self.main, "commit", "-qm", "x")
        git(self.main, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.never = []
        self.engine = Engine(Tools(), Store(self.root / "state"), lambda run: self.source, self.throttle, lambda: self.now, never_holds_for=lambda run: self.never)

    def build(self, key, files=None, commit=True, **fields):
        work = self.root / key
        git(self.main, "worktree", "add", "-q", "-b", key, str(work), "origin/main")
        self.edit(work, files or {}, commit)
        pipeline = to_draft()
        step = next(n for n, s in enumerate(pipeline["steps"]) if s["id"] == "build")
        run = Run("repo", key, str(self.main), "main", pipeline, worktree=str(work), branch=key, step=step, **fields)
        self.engine.store.save(run)
        return run

    def edit(self, work, files, commit=False):
        for path, text in files.items():
            (work / path).write_text(text, encoding="utf-8")
        if commit and files:
            git(work, "add", "-A")
            git(work, "commit", "-qm", "y")

    def look(self):
        if found := overlap_log.consult(self.engine, {}):
            overlap_log.settle(self.engine, found)

    def logged(self, kind="overlap_found"):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def parts(self):
        return [e["parts"] for e in self.logged()]


class Look(Builds):
    def test_two_builds_of_one_function_log_one_event_once(self):
        self.build("DE-1", {"a.py": ONE})
        self.build("DE-2", {"a.py": ONE.replace("10", "11")})
        self.look()
        self.look()
        [found] = self.logged()
        self.assertEqual((found["key"], found["other"], found["parts"], found["step"], found["other_step"]), ("DE-1", "DE-2", ["a.py#one"], "build", "build"))

    def test_different_functions_of_one_file_log_nothing(self):
        self.build("DE-1", {"a.py": ONE})
        self.build("DE-2", {"a.py": TWO})
        self.look()
        self.assertEqual(self.logged(), [])

    def test_an_open_edit_and_a_new_file_count(self):
        self.build("DE-1", {"a.py": ONE, "new.py": "x = 1\n"}, commit=False)
        self.build("DE-2", {"a.py": ONE.replace("10", "11"), "new.py": "x = 2\n"}, commit=False)
        self.look()
        self.assertEqual(self.parts(), [["a.py#one", "new.py"]])

    def test_a_tick_looks(self):
        self.build("DE-1", {"a.py": ONE})
        self.build("DE-2", {"a.py": ONE})
        ask_lead(self.engine, {"repos": {}})
        self.assertEqual(self.parts(), [["a.py#one"]])

    def test_a_look_leaves_the_worktree_index_and_branch(self):
        runs = [self.build(key, {"a.py": ONE}) for key in ("DE-1", "DE-2")]
        work = self.root / "DE-1"
        self.edit(work, {"a.py": TWO})
        git(work, "add", "a.py")
        self.edit(work, {"a.py": ONE, "loose.py": "x = 1\n"})

        def state():
            return [git(work, *args) for args in (["status", "--porcelain"], ["diff", "--cached"], ["diff"], ["rev-parse", "HEAD", "--abbrev-ref", "HEAD"])]

        before = state()
        self.look()
        self.assertEqual(state(), before)
        self.assertEqual([self.engine.store.load("repo", r.key).stands for r in runs], ["working", "working"])
        self.assertEqual(self.source.sent, [])

    def test_a_half_written_python_file_is_skipped_for_that_look(self):
        self.build("DE-1", {"a.py": ONE})
        self.build("DE-2")
        self.edit(self.root / "DE-2", {"a.py": "def one(:\n"})
        self.look()
        self.assertEqual(self.logged(), [])
        self.edit(self.root / "DE-2", {"a.py": ONE})
        self.look()
        self.assertEqual(self.parts(), [["a.py#one"]])

    def test_a_build_with_a_pr_or_finished_or_dropped_logs_nothing(self):
        self.build("DE-1", {"a.py": ONE})
        self.build("DE-2", {"a.py": ONE}, pr="https://github.com/o/r/pull/1")
        self.build("DE-3", {"a.py": ONE}, stands="finished")
        self.build("DE-4", {"a.py": ONE}, outcome="dropped")
        self.look()
        self.assertEqual(self.logged(), [])

    def test_a_stopped_build_counts(self):
        self.build("DE-1", {"a.py": ONE})
        self.build("DE-2", {"a.py": ONE}, stands="stop")
        self.look()
        self.assertEqual(len(self.logged()), 1)

    def test_two_layers_of_one_stack_are_not_a_pair(self):
        self.build("DE-1", {"a.py": ONE})
        self.build("DE-2", {"a.py": ONE}, below="DE-1")
        self.look()
        self.assertEqual(self.logged(), [])

    def test_a_lagging_stack_layer_s_own_change_is_logged(self):
        self.build("DE-0", {"low.py": "x = 1\n"})
        git(self.main, "update-ref", "refs/remotes/origin/DE-0", "DE-0")
        layer = self.build("DE-1", below="DE-0")
        layer.base, layer.below_head = "DE-0", git(self.main, "rev-parse", "DE-0").strip()
        self.engine.store.save(layer)
        git(self.root / "DE-1", "reset", "-q", "--hard", "DE-0")
        self.edit(self.root / "DE-1", {"a.py": ONE}, commit=True)
        self.edit(self.root / "DE-0", {"low.py": "x = 2\n"}, commit=True)
        git(self.main, "update-ref", "refs/remotes/origin/DE-0", "DE-0")
        self.build("DE-9", {"a.py": ONE.replace("10", "11")})
        self.look()
        self.assertEqual(self.parts(), [["a.py#one"]])

    def test_a_path_on_never_holds_is_left_out(self):
        self.never = ["a.py"]
        self.build("DE-1", {"a.py": ONE})
        self.build("DE-2", {"a.py": ONE})
        self.look()
        self.assertEqual(self.logged(), [])

    def test_a_restart_can_log_again(self):
        self.build("DE-1", {"a.py": ONE})
        run = self.build("DE-2", {"a.py": ONE})
        self.look()
        run.begun = 5.0
        self.engine.store.save(run)
        self.look()
        self.assertEqual(len(self.logged()), 2)

    def test_a_pr_opened_during_the_look_logs_nothing(self):
        self.build("DE-1", {"a.py": ONE})
        run = self.build("DE-2", {"a.py": ONE})
        found = overlap_log.consult(self.engine, {})
        run.pr = "https://github.com/o/r/pull/1"
        self.engine.store.save(run)
        overlap_log.settle(self.engine, found)
        self.assertEqual(self.logged(), [])

    def test_an_unreadable_worktree_costs_only_its_own_pairs(self):
        self.build("DE-1", {"a.py": ONE})
        run = self.build("DE-2", {"a.py": ONE})
        self.build("DE-3", {"a.py": ONE})
        run.worktree = str(self.root / "gone")
        self.engine.store.save(run)
        self.look()
        self.look()
        self.assertEqual([(e["key"], e["other"]) for e in self.logged()], [("DE-1", "DE-3")])
        self.assertEqual([e["key"] for e in self.logged("check_failed")], ["DE-2"])

    def test_the_event_is_no_decision_of_the_person(self):
        self.assertIn("overlap_found", plan_clash.SETTLE_NOTHING)


class Twice(Builds):
    def test_a_second_look_adds_no_event_whatever_the_builds_change(self):
        made = random.Random(1195)
        names = ["a.py", "a.py#one", "a.py#two", "a.py#Run", "a.py#Run.x+", "b.py#one"]
        runs = [self.build(f"DE-{n}") for n in range(4)]
        for case in range(50):
            changes = {run.key: made.sample(names, made.randint(0, 3)) for run in runs}
            for run in runs:
                run.begun = float(case)
                self.engine.store.save(run)
            with mock.patch.object(overlap_log, "parts_of", lambda engine, run: changes[run.key]):
                self.look()
                first = self.logged()
                self.look()
            self.assertEqual(self.logged(), first, changes)


class Figures(unittest.TestCase):
    def event(self, minute, kind, key, **fields):
        return {"at": f"2026-12-25T10:{minute:02d}:00Z", "type": kind, "repo": "a", "key": key, **fields}

    def test_stats_gives_each_overlap_and_its_lead_time(self):
        events = [
            self.event(0, "overlap_found", "DE-1", other="DE-2", parts=["x.py#f"]),
            self.event(1, "overlap_found", "DE-3", other="DE-4", parts=["y.py"]),
            self.event(2, "claimed", "DE-3"),
            self.event(3, "step", "DE-3", step="open-pr", state="done", pr="u"),
            self.event(30, "step", "DE-2", step="open-pr", state="done", pr="u"),
        ]
        figures = overlap_log.stats_figures(events)
        self.assertEqual([one["lead_seconds"] for one in figures["overlaps"]["found"]], [1800, None])
        self.assertEqual(figures["overlaps"]["total"], 2)
        said = stats.stats(events)
        self.assertIn("Overlaps between live builds: 2", said)
        self.assertIn("a DE-1 and DE-2, x.py#f: seen 30 min before the first PR", said)
        self.assertIn("a DE-3 and DE-4, y.py: no PR yet", said)


if __name__ == "__main__":
    unittest.main()
