"""`ai-review` and `security` read before either sends work back, so one round fixes both. See docs/reference/pipelines.md."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .pipeline import is_security, moves_branch
from .review import findings
from .store import Run


class Together:
    """The part of the engine that decides what follows the two reviews."""

    def _route_reviews(self, run: Run) -> None:
        """Puts the run where it goes next: a reviewer with something to read, a stop, one send-back, or the step after both."""
        pair = run.reviewers()
        assert pair is not None
        if not self._act_on_reviews(run, pair):
            if run.base_tip and not run.fix_read:
                run.fix_read = True
                run.loops.pop("qa", None)
            run.step, run.phase = run.index_of(pair[1]["id"]) + 1, ""

    def _reviews_hold(self, run: Run, step: dict[str, Any] | None) -> bool:
        """Keeps a step after `security` from starting over a verdict on record. It reads the record alone, so it holds where the pairing fails."""
        steps = run.pipeline["steps"]
        last = next((at for at, one in enumerate(steps) if is_security(one)), len(steps))
        if run.step <= last or run.operating or (step and moves_branch(step)) or not Path(run.worktree).is_dir():
            return False
        held = [one for one in steps if one["id"] in run.reads and not moves_branch(one)]
        if not (held and self._act_on_reviews(run, held)):
            return False
        self._end_github_wait(run)
        return True

    def _act_on_reviews(self, run: Run, reviewers: Sequence[dict[str, Any]]) -> bool:
        """Puts the run at a read, a stop or one send-back. `False` where nothing keeps it from going on."""
        work = Path(run.worktree)
        now, fork = self.tools.snapshot(work), self.tools.fork_point(work, run.base)
        states = [(one, self._read_state(run, one, now, fork)) for one in reviewers]
        move, who = run.after_reviews(states)
        if move == "read":
            run.step, run.phase = run.index_of(who[0]["id"]), ""
        elif move == "on":
            return False
        else:
            first, also = who[0], [one["id"] for one in who[1:]]
            verdict = run.reads[first["id"]][1]
            for one in who:
                run.reads.pop(one["id"])  # it reads again, even where the fix changes no file
            for name in also:
                run.loops[name] = run.loops.get(name, 0) + 1
            run.step, run.phase = run.index_of(first["id"]), ""  # a stop belongs to the reviewer that caused it
            self._follow(run, first, first["then"][verdict], verdict, f"See {self._report(run, first)}.", also)
        return True

    def _read_state(self, run: Run, step: dict[str, Any], now: str, fork: str) -> str:
        """`pending` has findings to act on. `current` passed these files. `behind` passed, and none of the files it reviewed has changed. `due` must read."""
        if (state := run.read_state(step)) != "current":
            return state
        tree, work = run.reads[step["id"]][0], Path(run.worktree)
        changed = set() if tree == now else set(self.tools.touched(work, tree, now))
        if not changed:
            return "current"
        return "due" if changed & set(self.tools.touched(work, fork, tree)) else "behind"

    def _held_reviews(self, run: Run, step_id: str) -> list[dict[str, Any]]:
        """The other reviewer, where its findings haven't gone back yet."""
        return [one for one in run.reviewers() or () if one["id"] != step_id and run.reads.get(one["id"], ["", ""])[1] in one.get("then", {})]

    def _held_blocking(self, run: Run, step_id: str) -> list[dict[str, str]]:
        """Their blocking findings, each named as `F1 from security`, as both number from F1."""
        found = []
        for one in self._held_reviews(run, step_id):
            report = self._report(run, one)
            text = report.read_text(encoding="utf-8", errors="replace") if report.exists() else ""
            found += [f | {"id": f"{f['id']} from {one['id']}"} for f in findings(text) or [] if f["kind"] == "blocking"]
        return found

    def _senders(self, run: Run) -> list[dict[str, Any]]:
        ids = [s["id"] for s in run.pipeline["steps"]]
        return [run.pipeline["steps"][ids.index(name)] for name in run.sent_by(run.sent_back) if name in ids]  # a second check is no step

    def _also_sent(self, run: Run) -> str:
        """What the builder is told of every sender but the first, which its prompt names."""
        return "".join(
            f"\n\n`{one['id']}` asked for changes too. Its report is `{self._report(run, one)}`. Fix its `blocking` findings in the same way. Dispute one as `- F1 from {one['id']}: why`."
            for one in self._senders(run)[1:]
        )
