"""What keeps a run in bounds: hooks nobody vouches for, local settings put back, secrets in commits, the run's budget, and a work item that keeps failing."""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .cost import breakdown, total
from .engine_base import BUDGET_NOTICE, COMMITTED_SECRET, RULED, Park, SETTINGS, STOPS, _same_json, hooks_of
from .quarantine import label_for, latest, outcomes, standing, streak
from .shell import write_private
from .sources import owner
from .store import Run
from .tools import SHARED_SETTINGS, Shadowed, protected_edits


class Safety:
    """The part of the engine that guards a run."""

    def budget(self, run: Run, events: list[dict[str, Any]] | None = None) -> tuple[float, float] | None:
        """What the run has spent and where it stops, if it has a budget. The board passes the events it holds, as reading the log again on each redraw is slow."""
        limit = self.budget_for(run)
        return (total(self.store.events(run) if events is None else events), run.budget_from + limit) if limit else None

    def _over_budget(self, run: Run, step: dict[str, Any], verdict: str) -> bool:
        """Looked at as a step finishes, before its verdict is acted on, so every answer still has a step to apply to. Says whether the run stopped."""
        if not (limit := self.budget_for(run)):
            return False
        events = self.store.events(run)
        spent = total(events)
        share = (spent - run.budget_from) / limit
        # In a talk you're there and have just agreed, and after the last step there's nothing left to stop.
        rule = step.get("then", {}).get(verdict)
        if rule and ("goto" in rule or "last" not in rule):
            goes_on = True
        else:  # as in _follow, a rule with only `last` moves the end of the route
            end = run.index_of(rule["last"]) + 1 if rule else run.until or len(run.pipeline["steps"])
            goes_on = run.step + 1 < end
        stoppable = not step.get("interactive") and goes_on
        stops = self.budget_stops(run)
        if share >= 1 and stoppable and stops:
            run.phase, run.over_budget = "finished", True
            self._wait(run, f"It has spent ${spent:.2f} of its ${run.budget_from + limit:.2f} budget: {breakdown(events)}.", "budget")
            self._block(run)
            return True
        if share >= 1 and not stops and not run.budget_spent_told:
            run.budget_told = run.budget_spent_told = True  # a jump past both marks gets the one notice
            self.store.event(run, "budget", spent=spent, limit=run.budget_from + limit)
            self._notify(run, "past its budget", breakdown(events))
        if share >= BUDGET_NOTICE and not run.budget_told:
            run.budget_told = True
            self.store.event(run, "budget", spent=spent, limit=run.budget_from + limit)
            self._notify(run, "past 80% of its budget", breakdown(events))
        return False

    def _rearm(self, run: Run) -> None:
        """Any go on a budget stop buys another budget's worth, or it would stop again after every step."""
        if run.over_budget:
            run.budget_from, run.over_budget, run.budget_told, run.budget_spent_told = total(self.store.events(run)), False, False, False

    def _maybe_quarantine(self, run: Run) -> None:
        """Looked at as a work item's run stops, is dropped or finishes. A failure is only logged, as it mustn't stop what the run is doing."""
        if run.on_a_pr or run.preparing or run.sweeping:
            return
        try:
            events = self.store.events(run)
            if (run.repo, run.key) in standing(events):
                self._release_quarantine(run, latest(events, run.repo, run.key))
                return
            limit, found = self.quarantine_after(run), outcomes(events, run.repo, run.key)
            reasons = streak(found)
            if not limit or not found or found[-1][0] != "failed" or len(reasons) < limit:
                return
            label = getattr(owner(self.source_for(run), run.key)[0], "label", "")  # a folder of intent files has none
            if label:
                self.source_for(run).tag(run.key, label_for(label))
            self.store.event(run, "quarantined", runs=len(reasons), reasons=reasons)
            release = f"Remove the {label_for(label)} label to let it run again." if label else "Its file stays claimed, so it won't run again by itself."
            stops = "\n".join(f"- {reason.strip().partition(chr(10))[0]}" for reason in reasons)
            self._notify(run, "quarantined", f"{len(reasons)} runs in a row failed:\n{stops}\n{release}")
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"quarantine: {failed}")

    def _release_quarantine(self, run: Run, outcome: str) -> None:
        """The run that tripped it no longer counts, as you dropped it or it finished after all."""
        if outcome not in ("success", "skip"):
            return
        source = self.source_for(run)
        if label := getattr(owner(source, run.key)[0], "label", ""):
            if label_for(label) not in source.labels(run.key):
                return  # you took it off, which already started the count again
            source.untag(run.key, label_for(label))
        self.store.event(run, "released", reason="The run finished." if outcome == "success" else "You dropped the run.")

    def _look_alikes(self, run: Run) -> None:
        """Raises Shadowed where git would misread a short name this run uses."""
        self.tools.look_alikes(Path(run.repo_path), run.base, self._root_base(run), run.branch)

    def _park_look_alikes(self, run: Run) -> None:
        try:
            self._look_alikes(run)
        except Shadowed as found:
            raise Park(str(found), found.reason_code) from found  # the bare reason, which the lead and learn read from its start

    def _check_secrets(self, run: Run, step: dict[str, Any], told: str = "") -> None:
        """An agent's own commits get past what workshop leaves out of its own, so they're looked at as the step ends. A look that fails raises, unless you were `told` of that failure and passed the step again."""
        since = run.unchecked
        if not since:
            return
        try:
            found = self.tools.secrets_committed(Path(run.worktree), since, run.base)
        except STOPS as failed:
            if str(failed) != told:
                raise
            found = []
        run.unchecked = ""  # told once: a retry or pass goes on
        if found:
            raise Park(
                f"{step['id']} {COMMITTED_SECRET}: {', '.join(found)}. To take it out, rewrite the commits in {run.worktree}, "
                f"such as with git reset --soft {since}, then commit again without the secret. Then retry. A retry or pass without that keeps it. "
                "If the agent already pushed it, workshop can only report it: rewriting here doesn't take it back, so change the secret.", "rule"
            )

    def _check_rules(self, run: Run, step: dict[str, Any], passing: bool = False, quiet: bool = False) -> bool:
        """Whether a rule of the repo now holds the run for your yes. A rule that refuses stops it, as does any new hit where you pass the step. `quiet` logs no hit."""
        from .features import diff_rules  # here, as `workshop update` loads no feature file

        if not (hits := diff_rules.find(self, run, step, quiet)):
            if not step.get("read_only") or run.rules_from[2:3] == [step["id"]]:
                run.rules_from = []
            if not step.get("read_only") or run.unvetted == step["id"]:
                run.unvetted = ""
            return False
        if passing or diff_rules.outcome(hit.rule for hit in hits) == "refuse":
            raise Park(f"{step['id']} went against {RULED}:\n{diff_rules.told(hits)}\nUndo it in {run.worktree} or say so in a retry. A pass takes it as it is.", "rule")
        diff_rules.hold(self, run, step, hits)
        return True

    def _untrusted_hooks(self, run: Run) -> dict[str, list[str]]:
        """Hooks in the checkout's shared settings, on disk or committed, that nobody vouches for: each one's fingerprint, and where it is. Hooks run outside the deny list."""
        work, repo = Path(run.worktree), Path(run.repo_path)
        # The file itself, not git status, so an ignored one can't slip past.
        found = {SHARED_SETTINGS: self.tools.read_file(work / SHARED_SETTINGS), f"{SHARED_SETTINGS} in HEAD": self.tools.file_at(work, "HEAD", SHARED_SETTINGS)}
        found = {where: hooks for where, text in found.items() if text is not None and (hooks := hooks_of(text))}
        if not found:
            return {}
        refs = [self.tools.fork_point(work, run.base), f"origin/{run.base}", *([f"origin/{run.branch}"] if run.on_a_pr else [])]
        # The main checkout's covers an ignored file that a new worktree gets a copy of.
        texts = [self.tools.read_file(repo / SHARED_SETTINGS), *(self.tools.file_at(work, ref, SHARED_SETTINGS) for ref in refs)]
        trusted = {hooks_of(text) for text in texts if text is not None}
        untrusted: dict[str, list[str]] = {}
        for where, hooks in found.items():
            mark = hashlib.sha256(hooks.encode()).hexdigest()
            if hooks not in trusted and mark not in run.hooks_accepted:
                untrusted.setdefault(mark, []).append(where)
        return untrusted

    def _guard_hooks(self, run: Run) -> None:
        """Stops the run before an agent starts in a checkout whose hooks changed."""
        try:
            untrusted = self._untrusted_hooks(run)
        except STOPS as failed:
            raise Park(f"The hooks in {run.worktree} couldn't be checked: {failed}", "rule") from failed
        unseen = run.hooks_pending and set(untrusted) - set(run.hooks_pending)
        run.hooks_changed = bool(untrusted) and bool(run.hooks_changed or unseen)
        run.hooks_pending = list(untrusted)
        if untrusted:
            since = "The hooks changed since the last stop. " if run.hooks_changed else ""
            marks = "; ".join(f"{mark[:32]} for {' and '.join(places)}" for mark, places in untrusted.items())
            where = ", ".join(sorted({place for places in untrusted.values() for place in places}))
            raise Park(
                f"{where} adds or changes hooks, which run outside the deny list. {since}Short hash: {marks}. Restore the file in {run.worktree} and retry, "
                "or retry as it is to accept these hooks. Only the person's own retry accepts them, on the board or in their own terminal. The Principal must ask them to retry.", "rule"
            )

    def _accept_hooks(self, run: Run) -> None:
        """Only what you were told about and is still there: hooks that changed since stop it again, and that stop says so."""
        try:
            found = self._untrusted_hooks(run)
        except STOPS:
            return  # the guard says why when the step starts
        if accepted := [mark for mark in found if mark in run.hooks_pending]:
            self._log_answer(run, "hooks_accepted")
            run.hooks_accepted += accepted
            self.store.event(run, "hooks_accepted", hooks=accepted)
        run.hooks_changed = True  # whatever the guard finds after this is news to you, even a swap during this retry
        run.hooks_pending = []

    def _hooks_in_doubt(self, run: Run) -> bool:
        try:
            return bool(run.hooks_pending or self._untrusted_hooks(run))
        except STOPS:
            return True

    def _restore_settings(self, run: Run) -> None:
        """Settings reload while an agent runs, and git never shows this file, so workshop puts back what it wrote."""
        kept = self.store.read(SETTINGS).get(run.worktree)
        if not kept or kept["wrote"] is None:
            return
        work = Path(run.worktree)
        found = self.tools.local_settings(work)
        if _same_json(found, kept["wrote"]):
            return
        copy = ""
        if found is not None:
            path = self.store.files(run) / "settings.local.changed.json"
            write_private(path, self.tools.redacted(found))
            copy = str(path)
        self.tools.restore_settings(work, kept["wrote"])
        self.store.event(run, "settings_restored", copy=copy)

    def _lock_protected(self, run: Run, works: bool) -> None:
        """Puts the deny on protected files in the worktree's local settings where this run or another still works there, and takes it out where none does, as it would bind your own session."""
        kept = self.store.read(SETTINGS).get(run.worktree)
        if not kept or kept["wrote"] is None:
            return
        works = works or any(r.worktree == run.worktree and r.stands != "finished" and (r.repo, r.key) != (run.repo, run.key) for r in self.store.all())
        settings, rules = json.loads(kept["wrote"]), protected_edits(Path(run.worktree))
        held = settings.get("permissions", {}).get("deny", [])
        deny = [rule for rule in held if rule not in rules] + (rules if works else [])
        if set(deny) == set(held):
            return
        self._restore_settings(run)
        _, wrote = self._keeping(run)
        text = json.dumps(settings | {"permissions": settings.get("permissions", {}) | {"deny": deny}}, indent=2) + "\n"
        self.tools.restore_settings(Path(run.worktree), text)
        wrote(text)

    def _keeping(self, run: Run) -> tuple[str | None, Callable[[str], None]]:
        """What the worktree's local settings held before any agent, and where to record what workshop writes over it."""
        all_kept = self.store.read(SETTINGS)
        # Saved ahead of the write, which can fail: the next try mustn't take workshop's own file for what was there.
        kept = all_kept.get(run.worktree) or {"before": self.tools.local_settings(Path(run.worktree)), "wrote": None}
        self.store.write(SETTINGS, all_kept | {run.worktree: kept})

        def wrote(text: str) -> None:
            self.store.write(SETTINGS, self.store.read(SETTINGS) | {run.worktree: kept | {"wrote": text}})

        return kept["before"], wrote

    def _forget_settings(self, worktree: str) -> None:
        if worktree in (kept := self.store.read(SETTINGS)):
            self.store.write(SETTINGS, {path: found for path, found in kept.items() if path != worktree})
