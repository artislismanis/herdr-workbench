"""The tests a review writes for its blocking findings: red at the code it read, and green with the change before the next review.

`ai-review` writes each into `finding-tests/<id>/<path>` in the run's folder, and `security` into `finding-tests/security/<id>/<path>`.
What they handed on is kept in RECORD, so neither a later round nor the builder changes what runs. The runs use the proof's
machinery, inside the qa step.
"""

import difflib
import json
import shutil
from pathlib import Path
from typing import Any

from .engine_base import Park, _sorts_findings
from .findings import key as finding_key
from .pipeline import contract_text, is_security
from .proof import disputed, finding_tests
from .review import findings
from .store import Run

RECORD = "finding-tests.json"
REPORT = "finding-tests.md"  # what the re-review reads of the runs
COPIES = "finding-tests"
RETURN = "fix-finding-test.md"


def record_key(step: dict[str, Any], id: str) -> str:
    """A finding's key in RECORD, as in the ledger: a bare id is `ai-review`'s."""
    return finding_key("security" if is_security(step) else "ai-review", id)


def side_of(key: str) -> str:
    """The key as a part of a file's name."""
    return key.replace(":", "-")


def _shown(key: str) -> str:
    """As the builder and the reviewers name it."""
    step, _, id = key.rpartition(":")
    return f"{id} from {step}" if step else id


class FindingTests:
    """The part of the engine that holds a rework to the tests its review wrote."""

    def _wants_tests(self, run: Run) -> bool:
        """Only where something will run them: a `test` command, and a qa step to do it. Not on someone else's PR."""
        return bool(not run.reviewing and run.commands.get("test") and any(s["id"] == "qa" for s in run.pipeline["steps"]))

    def _asked_tests(self, run: Run, step: dict[str, Any]) -> str:
        if not self._wants_tests(run):
            return ""
        kinds, folder = ("`pre-existing`", "security/") if is_security(step) else ("`blocking` or `pre-existing`", "")
        return "\n\n" + contract_text("finding-test.md").strip().replace("{kinds}", kinds).replace("{folder}", folder).replace("{test}", self._shown_test(run))

    def _shown_test(self, run: Run) -> str:
        command = run.commands["test"]
        return command if isinstance(command, str) else " && ".join(command)

    def _held_tests(self, run: Run) -> dict[str, Any]:
        """By `record_key`. Workshop writes this file, so a broken one raises rather than passing as none."""
        record = self.store.files(run) / RECORD
        return json.loads(record.read_text(encoding="utf-8")) if record.exists() else {}

    def _copy_folder(self, run: Run, key: str) -> Path:
        return self.store.files(run) / COPIES / key.replace(":", "/")

    def _copies(self, run: Run, key: str, paths: list[str]) -> tuple[dict[str, str | None], str]:
        """Each file of a finding's test as its reviewer wrote it, and why they can't be used, if so."""
        outside = [p for p in paths if Path(p).is_absolute() or {"..", ".git"} & set(Path(p).parts)]
        copies = {p: None if p in outside else self.tools.read_file(self._copy_folder(run, key) / p) for p in paths}
        missing = outside or [p for p, content in copies.items() if content is None]
        return copies, f"there's no readable copy for {', '.join(missing)}, or it's outside the repo." if missing else ""

    def _forget_copies(self, run: Run) -> None:
        """Finding ids start over, so a copy left behind would pass as a later review's."""
        if (copies := self.store.files(run) / COPIES).exists():
            shutil.rmtree(copies)

    def _forget_own_copies(self, run: Run, step: dict[str, Any]) -> None:
        """This reviewer's alone, less those of its findings still `pre-existing`, as an open one keeps its test."""
        report = self._report(run, step)
        found = findings(report.read_text(encoding="utf-8", errors="replace")) if report.exists() else None
        still = {finding["id"] for finding in found or [] if finding["kind"] == "pre-existing"}
        own = self._copy_folder(run, record_key(step, "F1")).parent
        for copy in own.glob("F*"):
            if copy.name not in still:
                shutil.rmtree(copy)
        for folder in (own, self.store.files(run) / COPIES):
            if folder.exists() and not any(folder.iterdir()):
                folder.rmdir()

    def _forget_tests(self, run: Run, step: dict[str, Any] | None = None) -> None:
        """All of them, or with `step` that reviewer's."""
        if step:
            self._keep_tests(run, step, {})
        else:
            self._forget_copies(run)
            (self.store.files(run) / RECORD).unlink(missing_ok=True)
        if not (self.store.files(run) / RECORD).exists():
            (self.store.files(run) / REPORT).unlink(missing_ok=True)

    def _keep_tests(self, run: Run, step: dict[str, Any], held: dict[str, Any]) -> None:
        """Puts these in place of what this reviewer handed on before. The other's stay."""
        record = self.store.files(run) / RECORD
        kept = {key: entry for key, entry in self._held_tests(run).items() if (":" in key) != is_security(step)} | held
        self._forget_own_copies(run, step)
        for key, entry in kept.items():
            for path, content in entry.get("files", {}).items():  # as handed on, for the builder to land
                copy = self._copy_folder(run, key) / path
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_text(content, encoding="utf-8")
        if kept:
            record.write_text(json.dumps(kept, indent=2), encoding="utf-8")
        else:
            record.unlink(missing_ok=True)

    def _hand_on_tests(self, run: Run, step: dict[str, Any], verdict: str) -> None:
        """Keeps the tests of the blocking findings a review ends with, so a dropped or closed one hands on none. An open one keeps its last."""
        if verdict == "PASS":  # the runs' report stays, as what showed the fix
            self._keep_tests(run, step, {})
        if verdict != "CHANGES_NEEDED" or not self._wants_tests(run):
            return
        text = self._report(run, step).read_text(encoding="utf-8", errors="replace")
        if (found := findings(text)) is None:  # not the same as none left
            return
        before, named, held, tree = self._held_tests(run), finding_tests(text), {}, ""
        for finding in found:
            fid, key = finding["id"], record_key(step, finding["id"])
            was = before.get(key)
            if finding["kind"] != "blocking" or not (was or fid in named):
                continue
            if fid not in named:
                held[key] = was
                continue
            test, paths = named[fid]
            copies, problem = self._copies(run, key, paths)
            if was and was["test"] == test and (problem or was.get("files") == copies):
                held[key] = was
                continue
            tree = tree or self.tools.proof_snapshot(Path(run.worktree))  # what the reviewer read
            old = [p for p in paths if p not in (was or {}).get("files", {}) and self.tools.file_at(Path(run.worktree), tree, p) is not None]
            if problem:
                held[key] = {"test": test, "problem": problem}
            elif old:
                held[key] = {"test": test, "problem": f"{', '.join(old)} is there already, and a finding's test is a new file."}
            else:
                held[key] = {"test": test, "files": copies, "tree": tree}
        self._keep_tests(run, step, held)

    def _told_tests(self, run: Run) -> str:
        """What the builder is told of the tests, once each review has read the runs of the last round."""
        (self.store.files(run) / REPORT).unlink(missing_ok=True)
        listed = [f"- {_shown(key)}: put `{self._copy_folder(run, key) / path}` at `{path}`, and make `TEST={entry['test']}` pass." for key, entry in self._held_tests(run).items() for path in entry.get("files", {})]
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
                side, tree = f"red-{side_of(fid)}", entry["tree"]
            elif entry["red"]["result"] != "0" and "green" not in entry:
                side, tree = f"green-{side_of(fid)}", run.proof_tree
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
        colour, _, name = side.partition("-")
        held = self._held_tests(run)
        fid = next(key for key in held if side_of(key) == name)
        title = f"{_shown(fid)}, at the code the review read" if colour == "red" else f"{_shown(fid)}, with the change"
        held[fid][colour] = {"result": result, "report": self._run_report(run, side, result, title)}
        (self.store.files(run) / RECORD).write_text(json.dumps(held, indent=2), encoding="utf-8")
        self._next_finding_test(run, step)

    def _finding_tests_done(self, run: Run, step: dict[str, Any], held: dict[str, Any], waived: set[str]) -> None:
        work, folder, problems, said = Path(run.worktree), self.store.files(run), [], []
        for key, entry in held.items():
            fid = _shown(key)
            if "problem" in entry:
                said.append(f"## {fid}\n\nNot run, so judge the finding as prose: {entry['problem']}")
            elif key in waived:
                said.append(f"## {fid}\n\nNot run this round, as the builder disputes the finding.")
            elif entry["red"]["result"] == "0":
                said += [f"## {fid}\n\nThe test didn't fail at the code the review read, so it proves nothing: judge the finding as prose.", entry["red"]["report"]]
            else:
                said += [entry["red"]["report"], entry["green"]["report"]]
                for path, copy in entry["files"].items():
                    landed = self.tools.read_file(work / path)
                    if landed is None:
                        problems.append(f"{fid}: the test isn't at `{path}`. Put `{self._copy_folder(run, key) / path}` there.")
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
