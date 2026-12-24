"""Stops a rule can clear: the run tries again and nobody hears of it."""

import sys
from pathlib import Path
from typing import Any

from .engine_base import STOPS
from .engine_base import NUDGE
from .reason_codes import UNKNOWN
from .rules import CI, GITHUB, GONE, QUIET, TIME, WATCH_MORE, Rule, match
from .shell import limited_by
from .store import Run
from .tools import KILL_GRACE


class Rules:
    """The part of the engine that applies rule retries to a stop."""

    def _stopped(self, run: Run, step: dict[str, Any], reason: str, code: str) -> None:
        """A stop a rule can clear is tried again, and nobody hears of it. Any other parks the run, unless GitHub's limit caused it."""
        if limit := limited_by(sys.exception()):
            self._wait_for_github(run, limit)
            return
        if rule := self._rule_for(run, step, reason, code):
            try:
                self._apply_rule(run, step, rule, reason)
                return
            except STOPS as failed:
                self.store.event(run, "check_failed", reason=f"{rule.name} rule: {failed}")
        self._park(run, reason, code)

    def _rule_for(self, run: Run, step: dict[str, Any], reason: str, code: str) -> Rule | None:
        if code == UNKNOWN:  # yours, whatever its text says
            return None
        rule = match(reason)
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
        # The run's own agent may still be working, so a new prompt would queue behind that. One that wrote its report would lose it.
        if rule == TIME and step["kind"] == "agent" and (not step.get("fresh") or self._report(run, step).exists()):
            return None
        if rule == GITHUB and not self._repeats_nothing(run, step):
            return None
        return rule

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
        if rule == TIME and step.get("fresh"):
            self._let_go_of_step(run)
        if step["kind"] == "agent" and run.prompted_with:
            self._as_before(run, step)  # after what can fail, or a stop would leave the earlier report to pass for this go's
        if rule == CI:
            run.watch_until = self.clock() + WATCH_MORE
        elif rule != GITHUB:  # that tries the same thing again, from where it was
            run.phase = ""
        # A stopped command may clean up until it's killed, which mustn't meet the next one.
        wait = 2 * KILL_GRACE if rule == TIME and step["kind"] == "command" else rule.wait
        run.wake_at = max(self.clock() + wait if wait else 0.0, run.resumes_at)
        self._end_wait(run)
        self._count_rule(run, step, rule.name)
        self.store.event(run, "rule_retried", step=step["id"], rule=rule.name, reason=reason, until=run.watch_until if rule == CI else run.wake_at)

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
