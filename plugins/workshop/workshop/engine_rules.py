"""Stops a rule can clear: the run tries again and nobody hears of it."""

import sys
from pathlib import Path
from typing import Any

from .engine_base import STOPS
from .engine_base import NUDGE
from .reason_codes import RETRIES
from .rules import CI, DIED, GITHUB, GONE, MISSING, QUIET, TIME, WATCH_MORE, Rule, match
from .shell import limited_by
from .store import Run
from .tools import KILL_GRACE


class Rules:
    """The part of the engine that applies rule retries to a stop."""

    def _stopped(self, run: Run, step: dict[str, Any], reason: str, code: str) -> None:
        """A stop a rule can clear is tried again, and nobody hears of it. Any other stops the run, unless GitHub's limit caused it."""
        if limit := limited_by(sys.exception()):
            self._wait_for_github(run, limit)
            return
        if run.restarted[:1] == [step["id"]] and isinstance(sys.exception(), STOPS):  # the restart itself failed, so the rule hasn't had its go
            _, name, first = run.restarted
            logged = run.ruled.pop(f"{step['id']}:{name}", None)
            self.store.event(run, "check_failed", reason=f"{name} rule: {reason}", rule=name if logged else "")
            reason, code = first, RETRIES[name][0]
        elif rule := self._rule_for(run, step, reason, code):
            try:
                self._apply_rule(run, step, rule, reason)
                return
            except STOPS as failed:
                self.store.event(run, "check_failed", reason=f"{rule.name} rule: {failed}")
        self._park(run, reason, code)

    def _rule_for(self, run: Run, step: dict[str, Any], reason: str, code: str) -> Rule | None:
        rule = match(reason, code)
        # A gate or a talk is yours, and closing a talk's agent is your choice. A talk frozen mid-turn is no one's choice.
        # A second check never carries on: features/second_check.md.
        if rule is None or run.check_of or step["kind"] == "gate" or step.get("interactive") and rule != QUIET or run.ruled.get(f"{step['id']}:{rule.name}", 0) >= rule.times:
            return None
        # A question is yours to answer, and left behind it would come back as the new agent's.
        if rule in (GONE, TIME) and self._asks(run):
            return None
        # A command may leave work half done when it's stopped, and only qa is checked for what it changed.
        if rule == TIME and step["kind"] == "command" and step["id"] != "qa":
            return None
        # The run's own agent may still be working, so a new prompt would queue behind that. One that wrote its report would lose it, but for a builder, whose next agent starts from it. One that was denied a call would meet the same refusal.
        if rule == TIME and step["kind"] == "agent" and (not step.get("fresh") or step["id"] != "build" and self._report(run, step).exists() or self._was_denied(run, step)):
            return None
        # A new agent would meet the same refusal, or the same usage limit.
        if rule == MISSING and (run.cut_step == step["id"] or self.tools.limited(Path(run.worktree), run.started_at) or self._was_denied(run, step)):
            return None
        if rule == GITHUB and not self._repeats_nothing(run, step):
            return None
        return rule

    def _was_denied(self, run: Run, step: dict[str, Any]) -> bool:
        """Whether a call was denied in this round. One still under way is asked afresh, as its denials are logged only as it ends."""
        return bool(getattr(sys.exception(), "denied", False) or run.denied_step.get(step["id"]) or run.phase == "prompted" and self.tools.denied_calls(Path(run.worktree), run.started_at, self.clock()))

    def _repeats_nothing(self, run: Run, step: dict[str, Any]) -> bool:
        # Copilot's replies are set aside before they post, so a second go would drop the rest.
        return step["kind"] in ("draft_pr", "ci") or step["kind"] == "copilot" and run.phase == "asked"

    def _apply_rule(self, run: Run, step: dict[str, Any], rule: Rule, reason: str) -> None:
        if rule == QUIET:
            self._nudge(run, step, rule, reason)
            return
        if step["kind"] == "agent" and run.phase == "prompted":
            self._log_spent(run, step)  # or the restarted step's cost would never count towards the budget
        if rule == GONE:
            self._pane_kept(run)
        if rule in (TIME, MISSING) and step.get("fresh"):
            self._let_go_of_step(run)
        elif rule == MISSING and self._pane_kept(run):
            self._retire_agent(run, always=True)  # now, so a late report of its own is there to be set aside
        if self._stops_unseen(run, put_back=True, why=reason):
            return
        if step["kind"] == "agent" and run.prompted_with:
            self._as_before(run, step)  # after what can fail, or a stop would leave the earlier report to pass for this go's
        if rule == CI:
            run.watch_until = self.clock() + WATCH_MORE
        elif rule != GITHUB:  # that tries the same thing again, from where it was
            run.phase = ""
        # A stopped command may clean up until it's killed, which mustn't meet the next one.
        wait = 2 * KILL_GRACE if rule == TIME and step["kind"] == "command" else rule.wait
        run.wake_at = max(self.clock() + wait if wait else 0.0, run.resumes_at)
        if run.resumes_at:  # an early reset ends this wait too
            self._cut(run)["wake"] = run.resumes_at
        self._end_wait(run)
        if rule in (TIME, DIED, MISSING):
            run.restarted = [step["id"], rule.name, reason]
            if not run.wake_at:
                return  # counted once it's under way, as it can still fail
        self._count_rule(run, step, rule.name)
        self.store.event(run, "rule_retried", step=step["id"], rule=rule.name, reason=reason, until=run.watch_until if rule == CI else run.wake_at)

    def _restart_under_way(self, run: Run) -> None:
        """Counts a restart a rule made at once. One it made after a wait was counted as the wait began."""
        (at, name, reason), run.restarted = run.restarted, []
        if run.phase and run.current["id"] == at and not run.ruled.get(f"{at}:{name}"):
            self._count_rule(run, run.current, name)
            self.store.event(run, "rule_retried", step=at, rule=name, reason=reason, until=0.0)

    def _restart_told(self, run: Run, step: dict[str, Any]) -> str:
        """What a new agent hears of the one a rule or the usage limit's menu replaced."""
        if run.limit_cut.get("replace") == step["id"]:
            return "\n\nThe usage limit cut off the last session on this step. Its commits and edits are in the worktree. Keep them and carry on from there."
        rule = run.restarted[1] if run.restarted[:1] == [step["id"]] else ""
        if rule == MISSING.name:
            return f"\n\nThe last agent on this step ended without writing its report. The missing file is `{self._report(run, step)}`. Write it before you end your turn."
        if rule == TIME.name and step["id"] == "build":
            return "\n\nThe last agent on this step ran out of time. Its commits and edits are in the worktree. Keep them, commit what is there and finish in small steps."
        return ""

    def _as_before(self, run: Run, step: dict[str, Any]) -> None:
        """Has the step prompted as it was before, or one sent back would lose the findings it was sent back with."""
        *saved, earlier = run.prompted_with
        if step["id"] != "restack":  # it was prompted with neither, and both still wait for the step after it
            run.next_prompt, run.sent_back = saved
        if earlier and not (report := self._report(run, step)).exists():
            Path(earlier).rename(report)  # where the new prompt finds the round before, as the first one did

    def _nudge(self, run: Run, step: dict[str, Any], rule: Rule, reason: str) -> None:
        """The same agent, in the same turn: Escape ends the frozen turn, and it carries on from what it has read."""
        agent = run.step_agent or run.agent
        pane = run.step_pane if run.step_agent else run.pane
        self._new_turn(run, agent, NUDGE, lambda name, text: self.tools.nudge(name, pane, text))
        if not step.get("interactive"):
            self._log_spent(run, step)
            run.started_at = self.clock()  # the cost so far is logged, so it isn't counted again
        run.moved_at = self.clock()
        self._count_rule(run, step, rule.name)
        self.store.event(run, "rule_retried", step=step["id"], rule=rule.name, reason=reason, until=0.0)

    def _count_rule(self, run: Run, step: dict[str, Any], name: str) -> None:
        # Not in loops, which every retry wipes, so a rule would never run out.
        key = f"{step['id']}:{name}"
        run.ruled[key] = run.ruled.get(key, 0) + 1
