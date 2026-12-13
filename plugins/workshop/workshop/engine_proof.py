"""The proof step: holds the builder to its acceptance criteria table, and runs a bug's regression test at the base and with the change."""

from collections import deque
from pathlib import Path
from typing import Any

from .engine_base import CHANGED, STEP_TIMEOUT, STOPS, Park
from .proof import criteria, regression, table_problems
from .review import section, with_needs_you
from .shell import Offline
from .store import Run

EVIDENCE = "evidence.md"  # what the reviewer judges from: never the builder's own pass or fail
TAIL = 40  # lines of each run's output in the report
TEST_PROOF = "The test passes at the base, and a test that passes there proves nothing."


class Proof:
    """The part of the engine that checks the builder's evidence itself.

    A bug's test runs in the run's own worktree, which has the dependencies. Its files are swapped for the
    base's and put back, and `run.proof_laid` stays set until they are, so nothing reads or commits the base.
    """

    def _proof(self, run: Run, step: dict[str, Any]) -> None:
        try:
            if run.phase:
                self._proof_ran(run, step)
            else:
                self._start_proof(run, step)
        except (Park, Offline, *STOPS) as stop:
            # Back to the change's files before anyone is asked, as a pass or a drop would leave them as they are.
            try:
                if run.command_pid:
                    self.tools.stop_command(run.command_pid)
                    run.command_pid = 0
                run.phase = ""
                self._restore_proof(run)
            except STOPS as failed:
                raise Park(f"{stop}\n\nThe worktree still holds the base's files, as putting them back failed: {failed}. {self._how_to_restore(run)}") from failed
            raise

    def _restore_proof(self, run: Run) -> None:
        """Puts the change's files back where a base run left the base's."""
        # An empty path is the current folder to Path and git, and that's someone else's checkout.
        if not run.proof_laid or not run.worktree or not Path(run.worktree).is_dir():
            return
        self.tools.lay_tree(Path(run.worktree), run.proof_base, run.proof_tree)
        run.proof_laid = False
        self.save(run)

    def _how_to_restore(self, run: Run) -> str:
        return f"In {run.worktree}, `git checkout {run.proof_tree} -- .` puts the change's files back, and staging them too."

    def _built(self, run: Run) -> str:
        """The builder's report."""
        step = next((s for s in run.pipeline["steps"] if s["id"] == "implement"), {"id": "implement"})
        report = self._report(run, step)
        return report.read_text(encoding="utf-8", errors="replace") if report.exists() else ""

    def _start_proof(self, run: Run, step: dict[str, Any]) -> None:
        self._restore_proof(run)  # a tick that died partway may have left the base's files
        self._keep_earlier(self._report(run, step))
        (self.store.files(run) / EVIDENCE).unlink(missing_ok=True)
        text = self._built(run)
        problems = table_problems(criteria(text))
        if not run.bug:
            self._proof_done(run, step, problems, "the acceptance criteria table stands. The ticket isn't a bug, so no test was run.")
            return
        test = regression(text)
        if not test:
            self._proof_done(run, step, [*problems, "The ticket is a bug, and there's no `## Regression test` with a `Test:` line and a `Files:` line."], "")
            return
        work = Path(run.worktree)
        run.proof_tree = self.tools.proof_snapshot(work)
        run.proof_base, missing = self.tools.base_tree(work, self.tools.fork_point(work, run.base), run.proof_tree, test[1])
        problems += [f"`## Regression test` lists {name}, which isn't among the change's files." for name in missing]
        if problems:
            self._proof_done(run, step, problems, "")
        elif not run.commands.get("test"):
            self._proof_done(run, step, [], "unverified. The repo has no `test` command, so the regression test wasn't run.", skipped=True)
        elif kept := self.tools.in_the_way(work, run.proof_tree, run.proof_base):
            raise Park(f"The proof's base run would write over files that git doesn't hold for this change, such as ignored ones: {', '.join(kept)}. Move them out of {work}, then retry.")
        else:
            run.proof_laid = True
            self.save(run)  # before a file moves, so a tick killed here still puts them back
            self.tools.lay_tree(work, run.proof_tree, run.proof_base)
            self._run_test(run, step, "base", test[0])
            self.store.event(run, "step", step=step["id"], state="running")

    def _run_test(self, run: Run, step: dict[str, Any], side: str, test: str) -> None:
        files = self.store.files(run)
        finished = files / f"proof-{side}.exit"
        finished.unlink(missing_ok=True)
        # No bytecode, as a file swapped within a second can keep its size, and Python would run the old one.
        env = {"TEST": test, "PYTHONDONTWRITEBYTECODE": "1"}
        run.command_pid = self.tools.start_command(run.commands["test"], Path(run.worktree), files / f"proof-{side}.log", finished, "workshop advance", limit=self._proof_limit(run, step), env=env)
        run.phase, run.started_at = f"proof-{side}", self.clock()

    def _proof_limit(self, run: Run, step: dict[str, Any]) -> float:
        """In seconds, for each run."""
        return (step.get("minutes") or self.qa_minutes_for(run) or STEP_TIMEOUT / 60) * 60

    def _proof_ran(self, run: Run, step: dict[str, Any]) -> None:
        files, side = self.store.files(run), run.phase.removeprefix("proof-")
        finished = files / f"{run.phase}.exit"
        # Asked for twice, as it can end between the two looks.
        if not finished.exists() and not self.tools.running(run.command_pid) and not finished.exists():
            run.command_pid = 0
            raise Park(f"The proof's {side} run ended without an exit code, as after a restart of the machine, so it says nothing about the test. Retry to run it again.")
        if not finished.exists():
            if self.clock() - run.started_at <= self._proof_limit(run, step):
                return
            self.tools.stop_command(run.command_pid)
            finished.write_text("timeout\n", encoding="utf-8")
        run.command_pid, run.phase = 0, ""
        self._restore_proof(run)
        work = Path(run.worktree)
        now = self.tools.proof_snapshot(work)
        if now != run.proof_tree:
            touched = ", ".join(self.tools.touched(work, run.proof_tree, now))
            raise Park(
                f"The proof's {side} run {CHANGED}: {touched}. The files before it are tree {run.proof_tree}, and now {now}. "
                f"`git diff {run.proof_tree} {now}` shows the changes, `git show {run.proof_tree}:<path> > <path>` restores a file, and delete one that's new."
            )
        built = regression(self._built(run))
        if not built:
            raise Park("The builder's report no longer names its regression test.")
        if side == "base":
            self._run_test(run, step, "head", built[0])
            return
        results = {name: (files / f"proof-{name}.exit").read_text(encoding="utf-8").strip() for name in ("base", "head")}
        problems = [TEST_PROOF] if results["base"] == "0" else []
        if results["head"] != "0":
            problems.append("With the change the test " + ("ran past its time limit." if results["head"] == "timeout" else f"fails, with exit code {results['head']}."))
        red = "ran past its time limit at the base" if results["base"] == "timeout" else "red at the base"
        runs = [self._run_report(run, name, built[0], results[name]) for name in ("base", "head")]
        self._proof_done(run, step, problems, f"{red}, green with the change.", runs=runs, results=results)

    def _run_report(self, run: Run, side: str, test: str, result: str) -> str:
        log = self.store.files(run) / f"proof-{side}.log"
        with log.open(encoding="utf-8", errors="replace") if log.exists() else open("/dev/null", encoding="utf-8") as lines:
            tail = "".join(deque(lines, TAIL)).rstrip()
        ended = "stopped at its time limit" if result == "timeout" else f"exit code {result}"
        title = "Base: the change's test files over the base" if side == "base" else "Head: the change"
        command = run.commands["test"]
        return f"## {title}\n\n`{command}` with `TEST={test}`: {ended}. The full output is in `{log}`.\n\n~~~~\n{tail}\n~~~~"

    def _proof_done(self, run: Run, step: dict[str, Any], problems: list[str], passed: str, *, skipped: bool = False, runs: list[str] | None = None, results: dict[str, str] | None = None) -> None:
        report = self._report(run, step)
        verdict = "FAILED" if problems else "PASS"
        result = f"Result: {'the proof did not stand.' if problems else passed}"
        report.write_text("\n\n".join(["# Proof", result, "\n".join(f"- {p}" for p in problems), *(runs or []), f"VERDICT: {verdict}"]).replace("\n\n\n\n", "\n\n") + "\n", encoding="utf-8")
        rows = criteria(self._built(run))
        if rows:
            table = "\n".join(f"| {row['criterion']} | {row['evidence'] or 'none given'} |" for row in rows)
            evidence = ["# Evidence", "The builder's acceptance criteria and the evidence it gave for each. Judge each one yourself.", f"| Criterion | Evidence |\n|---|---|\n{table}", result, *(runs or [])]
            (self.store.files(run) / EVIDENCE).write_text("\n\n".join(evidence) + "\n", encoding="utf-8")
        unverified = sum(row["status"] == "unverified" for row in rows or [])
        self.store.event(run, "proof", bug=run.bug, unverified=unverified, skipped=skipped, base=(results or {}).get("base", ""), head=(results or {}).get("head", ""))
        self.store.event(run, "step", step=step["id"], state="done", verdict="UNVERIFIED" if skipped else verdict)
        if not problems:
            run.step += 1
        elif rule := step.get("then", {}).get("FAILED"):
            self._follow(run, step, rule, verdict, f"See {report}.")
        else:
            raise Park(f"{step['id']} failed. See {report}.")

    def _unverified(self, run: Run, events: list[dict[str, Any]]) -> list[str]:
        """A line for each criterion the builder couldn't check, and for a bug's proof that couldn't run."""
        lines = [f"- Unverified: {row['criterion']}" for row in criteria(self._built(run)) or [] if row["status"] == "unverified"]
        if next((e["skipped"] for e in reversed(events) if e["type"] == "proof"), False):
            lines.append("- Unverified: the bug's red-to-green proof didn't run, as the repo has no `test` command.")
        return lines

    def _say_unverified(self, run: Run, step: dict[str, Any]) -> None:
        """Adds what nobody checked to the review you're shown. It sends nothing back."""
        report = self._report(run, step)
        if step.get("prompt") != "ai-review.md" or not report.exists():
            return
        lines = self._unverified(run, self.store.events(run))
        text = report.read_text(encoding="utf-8", errors="replace")
        said = section(text, "needs you")
        if added := [line for line in lines if line not in said]:
            report.write_text(with_needs_you(text, added), encoding="utf-8")
