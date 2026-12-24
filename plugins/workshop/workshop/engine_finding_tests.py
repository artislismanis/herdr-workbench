"""The tests a review writes for its blocking findings: red at the code it read, and green with the change before the next review.

The review writes each into `finding-tests/<id>/<path>` in the run's folder. What it handed on is kept in RECORD, so
neither a later round nor the builder changes what runs. The runs use the proof's machinery, inside the qa step.
"""

import difflib
import json
import shutil
from pathlib import Path
from typing import Any

from .engine_base import Park, _sorts_findings
from .pipeline import contract_text
from .proof import disputed, finding_tests
from .review import findings
from .store import Run

RECORD = "finding-tests.json"
REPORT = "finding-tests.md"  # what the re-review reads of the runs
COPIES = "finding-tests"
RETURN = "fix-finding-test.md"


class FindingTests:
    """The part of the engine that holds a rework to the tests its review wrote."""

    def _wants_tests(self, run: Run) -> bool:
        """Only where something will run them: a `test` command, and a qa step to do it. Not on someone else's PR."""
        return bool(not run.reviewing and run.commands.get("test") and any(s["id"] == "qa" for s in run.pipeline["steps"]))

    def _asked_tests(self, run: Run) -> str:
        if not self._wants_tests(run):
            return ""
        return "\n\n" + contract_text("finding-test.md").strip().replace("{test}", self._shown_test(run))

    def _shown_test(self, run: Run) -> str:
        command = run.commands["test"]
        return command if isinstance(command, str) else " && ".join(command)

    def _held_tests(self, run: Run) -> dict[str, Any]:
        """By finding id. Workshop writes this file, so a broken one raises rather than passing as none."""
        record = self.store.files(run) / RECORD
        return json.loads(record.read_text(encoding="utf-8")) if record.exists() else {}

    def _forget_copies(self, run: Run) -> None:
        """Finding ids start over, so a copy left behind would pass as a later review's."""
        if (copies := self.store.files(run) / COPIES).exists():
            shutil.rmtree(copies)

    def _forget_tests(self, run: Run) -> None:
        self._forget_copies(run)
        for name in (RECORD, REPORT):
            (self.store.files(run) / name).unlink(missing_ok=True)

    def _hand_on_tests(self, run: Run, step: dict[str, Any], verdict: str) -> None:
        """Keeps the tests of the blocking findings a review ends with, so a dropped or closed one hands on none. An open one keeps its last."""
        folder = self.store.files(run)
        if verdict == "PASS":  # the runs' report stays, as what showed the fix
            (folder / RECORD).unlink(missing_ok=True)
            self._forget_copies(run)
        if verdict != "CHANGES_NEEDED" or not self._wants_tests(run):
            return
        text = self._report(run, step).read_text(encoding="utf-8", errors="replace")
        if (found := findings(text)) is None:  # not the same as none left
            return
        (folder / REPORT).unlink(missing_ok=True)  # the last round's, which this review has read
        before, named, held, tree = self._held_tests(run), finding_tests(text), {}, ""
        for finding in found:
            fid = finding["id"]
            was = before.get(fid)
            if finding["kind"] != "blocking" or not (was or fid in named):
                continue
            if fid not in named:
                held[fid] = was
                continue
            test, paths = named[fid]
            outside = [p for p in paths if Path(p).is_absolute() or {"..", ".git"} & set(Path(p).parts)]
            copies = {p: None if p in outside else self.tools.read_file(folder / COPIES / fid / p) for p in paths}
            missing = [p for p, content in copies.items() if content is None]
            if was and was["test"] == test and (missing or was.get("files") == copies):
                held[fid] = was
                continue
            tree = tree or self.tools.proof_snapshot(Path(run.worktree))  # what the reviewer read
            old = [p for p in paths if p not in (was or {}).get("files", {}) and self.tools.file_at(Path(run.worktree), tree, p) is not None]
            if outside or missing:
                held[fid] = {"test": test, "problem": f"there's no readable copy for {', '.join(outside or missing)}, or it's outside the repo."}
            elif old:
                held[fid] = {"test": test, "problem": f"{', '.join(old)} is there already, and a finding's test is a new file."}
            else:
                held[fid] = {"test": test, "files": copies, "tree": tree}
        if not held:
            self._forget_tests(run)
            return
        self._forget_copies(run)  # only what's handed on stays
        for fid, entry in held.items():
            for path, content in entry.get("files", {}).items():  # as handed on, for the builder to land
                (folder / COPIES / fid / path).parent.mkdir(parents=True, exist_ok=True)
                (folder / COPIES / fid / path).write_text(content, encoding="utf-8")
        (folder / RECORD).write_text(json.dumps(held, indent=2), encoding="utf-8")

    def _told_tests(self, run: Run) -> str:
        folder = self.store.files(run) / COPIES
        listed = [f"- {fid}: put `{folder / fid / path}` at `{path}`, and make `TEST={entry['test']}` pass." for fid, entry in self._held_tests(run).items() for path in entry.get("files", {})]
        if not listed:
            return ""
        return "\n\n" + contract_text("fix-finding-tests.md").strip().replace("{test}", self._shown_test(run)).replace("{list}", "\n".join(listed))

    def _tests_due(self, run: Run) -> bool:
        return self._wants_tests(run) and (self.store.files(run) / RECORD).exists()

    def _finding_tests(self, run: Run, step: dict[str, Any]) -> None:
        self._guarded(run, lambda: self._finding_ran(run, step) if run.phase.startswith("proof-") else self._start_finding_tests(run, step))

    def _start_finding_tests(self, run: Run, step: dict[str, Any]) -> None:
        self._restore_proof(run)  # a tick that died partway may have left other files
        self._keep_earlier(self.store.files(run) / REPORT)
        held = self._held_tests(run)
        for entry in held.values():
            entry.pop("green", None)  # the change has moved since, unlike the code the review read
        (self.store.files(run) / RECORD).write_text(json.dumps(held, indent=2), encoding="utf-8")
        run.proof_tree = self.tools.proof_snapshot(Path(run.worktree))
        self._next_finding_test(run, step)

    def _next_finding_test(self, run: Run, step: dict[str, Any]) -> None:
        held, waived, work = self._held_tests(run), disputed(self._built(run), run.pipeline["steps"]), Path(run.worktree)
        for fid, entry in held.items():
            if "problem" in entry or fid in waived:
                continue
            if "red" not in entry:
                side, tree = f"red-{fid}", entry["tree"]
            elif entry["red"]["result"] != "0" and "green" not in entry:
                side, tree = f"green-{fid}", run.proof_tree
            else:
                continue
            laid = self.tools.with_files(work, tree, entry["files"])
            if kept := self.tools.in_the_way(work, run.proof_tree, laid):
                raise Park(f"A finding's test run would write over files that git doesn't hold for this change, such as ignored ones: {', '.join(kept)}. Move them out of {work}, then retry.", "changed")
            run.proof_base, run.proof_laid, run.proof_test = laid, True, entry["test"]
            self.save(run)  # before a file moves, so a tick killed here still puts them back
            self.tools.lay_tree(work, run.proof_tree, laid)
            self._run_test(run, step, side, run.proof_test)
            return
        self._finding_tests_done(run, step, held, waived)

    def _finding_ran(self, run: Run, step: dict[str, Any]) -> None:
        side = run.phase.removeprefix("proof-")
        if not (result := self._test_ended(run, step)):
            return
        colour, _, fid = side.partition("-")
        held = self._held_tests(run)
        title = f"{fid}, at the code the review read" if colour == "red" else f"{fid}, with the change"
        held[fid][colour] = {"result": result, "report": self._run_report(run, side, result, title)}
        (self.store.files(run) / RECORD).write_text(json.dumps(held, indent=2), encoding="utf-8")
        self._next_finding_test(run, step)

    def _finding_tests_done(self, run: Run, step: dict[str, Any], held: dict[str, Any], waived: set[str]) -> None:
        work, folder, problems, said = Path(run.worktree), self.store.files(run), [], []
        for fid, entry in held.items():
            if "problem" in entry:
                said.append(f"## {fid}\n\nNot run, so judge the finding as prose: {entry['problem']}")
            elif fid in waived:
                said.append(f"## {fid}\n\nNot run this round, as the builder disputes the finding.")
            elif entry["red"]["result"] == "0":
                said += [f"## {fid}\n\nThe test didn't fail at the code the review read, so it proves nothing: judge the finding as prose.", entry["red"]["report"]]
            else:
                said += [entry["red"]["report"], entry["green"]["report"]]
                for path, copy in entry["files"].items():
                    landed = self.tools.read_file(work / path)
                    if landed is None:
                        problems.append(f"{fid}: the test isn't at `{path}`. Put `{folder / COPIES / fid / path}` there.")
                    elif landed != copy:
                        diff = "".join(difflib.unified_diff(copy.splitlines(True), landed.splitlines(True), f"reviewer's {path}", f"landed {path}"))
                        said.append(f"## {fid}: the landed copy differs from the reviewer's, which is what ran\n\n~~~~\n{diff}\n~~~~")
                if (result := entry["green"]["result"]) != "0":
                    problems.append(f"{fid}: with the change the test " + ("ran past its time limit." if result == "timeout" else f"fails, with exit code {result}."))
        verdict = "FAILED" if problems else "PASS"
        listed = ["\n".join(f"- {problem}" for problem in problems)] if problems else []
        report = folder / REPORT
        report.write_text("\n\n".join(["# Finding tests", *listed, *said, f"VERDICT: {verdict}"]) + "\n", encoding="utf-8")
        self.store.event(run, "step", step=step["id"], state="done", verdict=verdict)
        if not problems:
            self._check_passed(run, step["id"])
            run.step += 1
        elif rule := step.get("then", {}).get("FAILED"):
            self._follow(run, step, rule | {"prompt": RETURN}, verdict, f"See {report}.")
        else:
            raise Park(f"{step['id']} failed. See {report}.", "failed")
