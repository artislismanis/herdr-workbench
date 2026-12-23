"""`ai-review` and `security` read before either sends work back, so one round fixes both. See docs/reference/pipelines.md."""

from pathlib import Path
from typing import Any

from .review import findings
from .store import Run


class Together:
    """The part of the engine that decides what follows the two reviews."""

    def _paired(self, run: Run, step: dict[str, Any]) -> bool:
        return any(step["id"] == one["id"] for one in run.reviewers() or ())

    def _route_reviews(self, run: Run) -> None:
        """Puts the run where it goes next: a reviewer with something to read, a stop, one send-back, or the step after both."""
        pair = run.reviewers()
        assert pair is not None
        work = Path(run.worktree)
        now, fork = self.tools.snapshot(work), self.tools.fork_point(work, run.base)
        states = [(one, self._read_state(run, one, now, fork)) for one in pair]
        due, pending, behind = ([one for one, state in states if state == wanted] for wanted in ("due", "pending", "behind"))
        stops = [one for one in pending if self._stops(run, one)]
        # A reviewer left out of a round reads before a stop, or once nothing is left to send back.
        if reads := due or (behind if stops or not pending else []):
            reads = [one for one in reads if one == run.current] or reads  # as after `retry --to security`
            run.step, run.phase = run.index_of(reads[0]["id"]), ""
        elif pending:
            sends = stops[:1] or pending
            first, also = sends[0], [one["id"] for one in sends[1:]]
            verdict = run.reads[first["id"]][1]
            for one in sends:
                run.reads.pop(one["id"])  # it reads again, even where the fix changes no file
            for name in also:
                run.loops[name] = run.loops.get(name, 0) + 1
            run.step, run.phase = run.index_of(first["id"]), ""  # a stop belongs to the reviewer that caused it
            self._follow(run, first, first["then"][verdict], verdict, f"See {self._report(run, first)}.", also)
        else:
            run.step, run.phase = run.index_of(pair[1]["id"]) + 1, ""

    def _read_state(self, run: Run, step: dict[str, Any], now: str, fork: str) -> str:
        """`pending` has findings to act on. `current` passed these files. `behind` passed, and none of the files it reviewed has changed. `due` must read."""
        tree, verdict = run.reads.get(step["id"], ["", ""])
        if not verdict or not tree:  # never read, and git takes no empty tree
            return "due"
        if verdict in step.get("then", {}):
            return "pending"
        work = Path(run.worktree)
        changed = set() if tree == now else set(self.tools.touched(work, tree, now))
        if not changed:
            return "current"
        return "due" if changed & set(self.tools.touched(work, fork, tree)) else "behind"

    def _stops(self, run: Run, step: dict[str, Any]) -> bool:
        rule = step["then"][run.reads[step["id"]][1]]
        return "park" in rule or run.loops.get(step["id"], 0) >= rule.get("max", 0)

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
        return [run.pipeline["steps"][run.index_of(name)] for name in run.sent_by(run.sent_back)]

    def _also_sent(self, run: Run) -> str:
        """What the builder is told of every sender but the first, which its prompt names."""
        return "".join(
            f"\n\n`{one['id']}` asked for changes too. Its report is `{self._report(run, one)}`. Fix its `blocking` findings in the same way. Dispute one as `- F1 from {one['id']}: why`."
            for one in self._senders(run)[1:]
        )
