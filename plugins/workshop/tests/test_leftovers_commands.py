"""Every command that acts for the person, on a run whose worktree the hourly look took: features/leftovers.md."""

import isolation  # noqa: F401
import contextlib
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_leftovers as leftovers_tests  # noqa: E402
from test_engine_dropping import PR, git  # noqa: E402
from workshop import __main__ as cli, features  # noqa: E402
from workshop.boardview import edit_digest  # noqa: E402
from workshop.features import hold, note, protected_edit  # noqa: E402
from workshop.pipeline import ACTING, load  # noqa: E402

SETTINGS = ".claude/settings.json"
CHANGE = f"- `{SETTINGS}`: the step needs it\n\n--- a/{SETTINGS}\n+++ b/{SETTINGS}\n@@ -1 +1 @@\n-{{}}\n+{{\"a\": 1}}\n"
GATE = {"id": "sign", "stage": "review", "kind": "gate", "report": "implement", "ask": "Fine?"}
# These find a transcript or a scratchpad by the path of the worktree, and never look in the folder.
BY_PATH = {"spent", "timed_calls", "denied_calls", "denied_commands", "hidden_touched", "cut_off", "limited", "api_error", "model_refused", "background", "scratchpads"}
# Each of these acts on no stopped run, or only through a command in `ROWS`.
ELSEWHERE = {
    **dict.fromkeys(("merge", "merge-cancel", "rerequest", "pr", "reply", "fix-ci", "fix-conflict"), "names a PR, and one with a run starts it again as `start --restart` does"),
    **dict.fromkeys(("prepare", "sweep", "queue", "follow-ups", "reconcile", "workstream"), "names a ticket or a list, and no run"),
    **dict.fromkeys(("schedule", "update", "send-past", "decisions", "digest", "focus", "ask"), "names no run"),
    "finish": "runs in the worktree, so there is one",
    "merge-listed": "merges PRs on GitHub, then answers the run",
    "decide": "sends the command of the choice",
}


class Watched(leftovers_tests.RealGit):
    """Keeps the name of each call given the worktree while it's gone, and counts how often it's made."""

    def __getattribute__(self, name):
        found = super().__getattribute__(name)
        if name.startswith("_") or name in BY_PATH or not callable(found):
            return found

        def call(*args, **kwargs):
            if self.work in args and not self.work.exists():
                self.__dict__.setdefault("missed", []).append(name)
            return found(*args, **kwargs)

        return call

    def worktree(self, *args, **kwargs):
        self.worktrees += 1
        return super().worktree(*args, **kwargs)


class EveryCommand(leftovers_tests.ClosedTickets):
    TOOLS = Watched
    locals().update(dict.fromkeys((name for name in dir(leftovers_tests.ClosedTickets) if name.startswith("test_"))))  # its tests run in their own file

    def rows(self):
        """Each command with the state of the run, the call, how often it makes the worktree, and whether an agent then goes to work there."""
        engine, at_ci = self.engine, {"step": "ci", "phase": "pushed", "pr": PR}
        gate, end = {"step": "sign", "status": "waiting", "pr": PR}, {"step": "", "pr": PR}
        edit = {"step": "implement", "status": "waiting", "edit": True}
        return [
            ("answer", {}, lambda run: engine.answer(run, "go"), 1, True),
            ("answer", at_ci, lambda run: engine.answer(run, "watch again"), 1, False),
            ("answer", edit | {"edit_write": True}, lambda run: engine.answer(run, "not that one"), 1, True),
            ("retry", {}, engine.retry, 1, True),
            ("retry", {}, lambda run: engine.retry(run, "again", to="tasks"), 1, True),
            ("retry", end, engine.retry, 1, False),
            ("pass", {}, engine.accept, 1, True),
            ("rethink", {"built": False}, engine.rethink, 1, True),
            ("resume", {}, engine.resume, 1, True),
            ("resume", end, engine.resume, 1, False),
            ("drop", {}, engine.drop, 1, False),
            ("approve", gate, engine.approve, 1, False),
            ("approve", at_ci | {"status": "waiting"}, engine.approve, 1, False),
            ("reject", gate, lambda run: engine.reject(run, "no", to="implement"), 1, True),
            ("reject", at_ci | {"status": "waiting"}, lambda run: engine.reject(run, "no"), 1, True),
            ("review", {}, engine.review, 1, False),
            ("apply-edit", edit, lambda run: self.assertEqual(protected_edit.apply(engine, run, run.edit_digest), ""), 1, True),
            ("start", {}, lambda run: engine.start("r", "7", self.repo, "main", load("ticket"), self.source, restart=True), 1, True),
            ("talk", {}, engine.talk, 0, False),  # it opens in the main checkout
            ("claim", {"reviewing": True}, engine.claim, 0, False),
            ("cause", {}, lambda run: self.refused(engine.cause, run, "flaky"), 0, False),
            ("tidy", {}, lambda run: self.refused(engine.tidy, run), 0, False),
            ("keep", {}, lambda run: cli.keep(engine, run, "always"), 0, False),
            ("merge-after", {}, lambda run: cli.merge_after(engine, run, "the build"), 0, False),
            ("hold", {}, lambda run: hold.hold(engine, ["hold", "r/7", "later"]), 0, False),
            ("note", {}, lambda run: note.note(engine, ["note", "r/7", "smaller", "--no-done-line"]), 0, False),
        ]

    @contextlib.contextmanager
    def watched(self):
        """Adds each file looked for in the missing folder, as a feature can read one without `Tools`."""
        real = Path.stat

        def stat(path, **how):
            if self.work in path.parents and not os.path.isdir(self.work):
                self.tools.missed.append(str(path.relative_to(self.work)))
            return real(path, **how)

        with mock.patch.object(Path, "stat", stat):
            yield

    def refused(self, command, *args):
        with self.assertRaises((KeyError, cli.ToolError)):
            command(*args)

    def taken(self, step="implement", edit=False, built=True, **fields):
        """A run whose worktree the look took, on a ticket that has since opened again. Without a step, it had finished them all."""
        pipeline = load("ticket")
        pipeline["steps"].append(GATE)
        if built:
            self.commit("a")
        self.tools.pr = {"state": "CLOSED", "headRefOid": git(self.work, "rev-parse", "HEAD"), "isDraft": True}
        if edit:
            (self.work / ".claude").mkdir()
            (self.work / SETTINGS).write_text("{}\n")
            git(self.work, "add", "-f", SETTINGS)
            git(self.work, "commit", "-q", "-m", "settings")
            record = protected_edit._record(self.engine, None, protected_edit.check(self.work, CHANGE.encode()))
            fields |= {"edit_shown": record, "edit_digest": edit_digest(record)}
        run = self.cleared_at(step or "ci", pipeline, **fields)
        run.step = run.step if step else len(pipeline["steps"])
        self.engine.save(run)
        files = self.engine.store.files(run)
        files.mkdir(parents=True, exist_ok=True)
        for name, text in {"tasks.md": "the plan", "protected-edit.md": CHANGE if edit else ""}.items():
            if text:
                (files / name).write_text(text)
        self.source.is_closed, self.engine.person, self.tools.missed, self.tools.worktrees, self.tools.hooked = False, True, [], 0, []
        self.tools.checks = lambda url: (git(self.repo, "rev-parse", "workshop/7"), [])
        return run

    def each(self, closed):
        """Runs each command on a run of its own, and says what it's to do."""
        for at, (name, *_) in enumerate(self.rows()):
            self.doCleanups()
            self.setUp()
            _, state, command, made, works = self.rows()[at]
            with self.subTest(name, **state):
                run = self.taken(**state)
                self.source.is_closed = closed
                with self.watched():
                    command(run)
                yield name, made, works

    def test_none_reads_the_missing_folder_and_only_work_runs_the_setup_hook(self):
        for _, made, works in self.each(closed=False):
            self.assertEqual((self.tools.missed, self.tools.worktrees, any(self.tools.hooked)), ([], made, works))

    def test_none_runs_the_setup_hook_on_a_closed_ticket(self):
        for name, *_ in self.each(closed=True):
            self.assertEqual((self.tools.missed, any(self.tools.hooked)), ([], False), name)

    def test_an_answer_never_says_a_missing_folder_holds_part_of_a_diff(self):
        run = self.engine.answer(self.taken(status="waiting", edit=True, edit_write=True), "not that one")
        said = (self.engine.store.files(run) / "answers.md").read_text()
        self.assertEqual(("was not applied" in said, "may hold part" in said), (True, False))

    def test_a_new_command_must_be_put_in_a_list(self):
        added = features.gather("COMMANDS", cli.COMMANDS, "__main__.py")
        acting = set(ACTING) | {name for name, one in added.items() if not one.reads}
        tried = {name for name, *_ in self.rows()}
        self.assertEqual((acting, tried & set(ELSEWHERE)), (tried | set(ELSEWHERE), set()), "put a new command in `rows`, or in `ELSEWHERE` with the reason")


if __name__ == "__main__":
    unittest.main()
