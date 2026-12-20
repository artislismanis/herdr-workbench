"""After the PR: following it through merge and each environment to prod, checks after the merge, and tidying up."""

import json
import os
import re
from pathlib import Path
from typing import Any

from .checkouts import mark_merged
from .engine_base import AFTER_BRANCH, AFTER_MERGE, AFTER_MERGE_STEP, ENVIRONMENTS, FIX_PR, NO_STEPS, PROD_CHECK, Park, STOPS
from .review import section
from .shell import ToolError
from .store import Run, stamp


class Landing:
    """The part of the engine that lands a finished run."""

    def land(self, run: Run) -> Run:
        """Follow a finished run's PR, so the ticket shows where the review has got to."""
        if not self.prod_due(run):
            return run
        try:
            pr = self.tools.pr_state(run.pr)
            run.opened = run.opened or not pr["isDraft"]
            if run.opened or pr["state"] != "OPEN":
                self._cost_self_review(run)
            if pr["state"] != "OPEN":
                self._end_fixes(run.pr, pr["state"].lower())  # first, as a merge leaves through _merged, which removes the checkout
            if pr["state"] == "MERGED" and not run.on_a_pr:
                self._merged(run, pr)
                return run
            if pr["state"] != "OPEN":
                run.landed = pr["state"].lower()
                self.store.event(run, "landed", state=run.landed)
            if pr["state"] != "CLOSED":
                # A draft is still self-review, so the ticket stays in progress until the PR opens.
                self._move(run, "merged" if pr["state"] == "MERGED" else "working" if pr["isDraft"] else "approved" if pr["reviewDecision"] == "APPROVED" else "review")
            self.save(run)
            if run.landed:
                self._tidy(run, pr["headRefOid"])
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=str(failed))
        return run

    def follow_green(self, run: Run) -> Run:
        """A fix that went green says so until its PR merges or closes, which may happen with no delivery run to see it."""
        try:
            state = self.tools.pr_state(run.pr)["state"]
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=str(failed))
            return run
        if state != "OPEN":
            run.landed = state.lower()
            self.store.event(run, "landed", state=run.landed)
            self.save(run)
        return run

    def _end_fixes(self, url: str, how: str) -> None:
        """The PR is over, so nothing is left for a fix to do: whatever one is in the middle of stops."""
        for run in self.store.all():
            if not run.fixing or run.pr != url or run.landed:
                continue
            try:
                if run.command_pid:
                    self.tools.stop_command(run.command_pid)
                    run.command_pid = 0
                self._restore_proof(run)  # a delivery's checkout outlives its fix
                self._let_go(run, keep=False)
                self._end_wait(run)
                run.status, run.landed, run.reason, run.phase = "done", how, "", ""
                run.held, run.blocked_at, run.command_pid, run.preflighting = "", 0.0, 0, False
                self.store.event(run, "landed", state=how)
                self.save(run)
                self._release(run)
            except STOPS as failed:
                self.store.event(run, "check_failed", reason=str(failed))

    def _release(self, run: Run, landed_head: str = "") -> None:
        """A finished run on a PR loses its checkout, unless another run shares it, such as a delivery: that keeps it, with its workspace and agent, and only this run's panes close."""
        if run.worktree and self._shares_checkout(run):
            self._sweep_scratchpads(run)
            delivery = self._sharing(run)
            panes = [pane for pane in (run.step_pane, run.pane) if pane]
            run.worktree, run.pane, run.agent, run.step_pane, run.step_agent = "", "", "", "", ""
            self.save(run)
            for pane in panes:  # last, as one can be the pane this is running in
                self.tools.close_pane(pane)
            if delivery and self.tools.read_token:
                try:
                    self._keep_lead(delivery)  # this run's builder token is in the file, and the delivery's own agent may be read-only
                except STOPS as failed:
                    self.store.event(run, "check_failed", reason=str(failed))
        else:
            self._tidy(run, landed_head)

    def prod_due(self, run: Run) -> bool:
        return not (run.deployed == "preprod" and run.merged_by and not run.worktree and self.clock() - run.prod_checked < PROD_CHECK)

    def prod_branches(self, run: Run) -> list[str]:
        return [branch for branch, kind in (run.environments or ENVIRONMENTS).items() if kind == "prod"]

    def _merged(self, run: Run, pr: dict[str, Any]) -> None:
        """A branch is an environment. Only prod ends a run, so a ticket stays open while its work is in preprod."""
        if not run.merged_by:
            run.merged_by = (pr.get("mergedBy") or {}).get("login", "") or "someone"
            mark_merged(self.store, run.repo, self.clock())
            self.store.event(
                run, "merged", by=run.merged_by, approved=pr.get("reviewDecision") == "APPROVED", head=pr.get("headRefOid", ""),
                merged_at=stamp(pr["mergedAt"]) if pr.get("mergedAt") else None,
                ready_at=self._ready_at(run), commit=(pr.get("mergeCommit") or {}).get("oid", ""), changed=self._changed(run, pr),
            )
            self.save(run)
        kinds = run.environments or ENVIRONMENTS
        place = kinds.get(pr.get("baseRefName", run.base), "")
        if place == "preprod" and not run.deployed:
            self._reach(run, "preprod")
            self._move(run, "preprod")
            self.save(run)
        if run.worktree:
            # The checkout for the checks after the merge never held the PR's commits. wt still keeps it if it holds work.
            self._tidy(run, "" if run.branch.endswith(AFTER_BRANCH) else pr["headRefOid"])
        if self._check_after_merge(run, pr):
            return
        if place == "preprod":
            run.prod_checked = self.clock()
            self.save(run)
        if place == "preprod" and not self.tools.reached(Path(run.repo_path), run.pr, pr["mergeCommit"]["oid"], self.prod_branches(run)):
            return
        if place:
            self._reach(run, "prod")
        self.save(run)
        if place and not any(s["id"] == "release" for s in run.pipeline["steps"]) and (steps := self._release_steps(run, pr)):
            (self.store.files(run) / "release.md").write_text("\n".join(["# Release steps", "", *steps, ""]), encoding="utf-8")
            run.pipeline["steps"].append({"id": "release", "stage": "Deploy", "kind": "gate", "report": "release", "go": "They're done", "change": "Say what went wrong"})
            run.step = len(run.pipeline["steps"]) - 1
            self._wait(run, "It's in prod, and it has release steps to do by hand.")
            self.save(run)
            return
        self._landed(run)

    def _ready_at(self, run: Run) -> float | None:
        """From GitHub, as a PR marked ready there and merged straight away is never seen by a tick. A measurement never holds up a landing."""
        try:
            return max((stamp(e["created_at"]) for e in self.tools.timeline(run.pr) if e.get("event") == "ready_for_review"), default=None)
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"ready time: {failed}")
            return None

    def _changed(self, run: Run, pr: dict[str, Any]) -> int | None:
        """Lines changed between this claim's first handover and the merge, or None where that can't be told."""
        events = self.store.events(run)
        claimed = max((n for n, e in enumerate(events) if e["type"] == "claimed"), default=0)
        first = next((e for e in events[claimed:] if e["type"] == "finished"), {})
        commit, head = (pr.get("mergeCommit") or {}).get("oid"), pr.get("headRefOid")
        if not (first.get("head") and first.get("fork") and commit and head):
            return None
        try:
            return self.tools.changed_since(Path(run.repo_path), run.pr, pr.get("baseRefName", run.base), first["fork"], first["head"], commit, head)
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"changes since handover: {failed}")
            return None

    def _held_for_prod(self, run: Run, step: dict[str, Any]) -> bool:
        """Checks after the merge that still say LATER in preprod wait for prod, as a release can be weeks off. Its tries start again there."""
        later = AFTER_MERGE_STEP["then"]["LATER"]
        if step["id"] != AFTER_MERGE_STEP["id"] or run.deployed != "preprod" or run.loops.get(step["id"], 0) < later["max"]:
            return False
        try:
            pr = self.tools.pr_state(run.pr)
            if self.tools.reached(Path(run.repo_path), run.pr, pr["mergeCommit"]["oid"], self.prod_branches(run)):
                self._reach(run, "prod")
                run.loops[step["id"]] = 0
                return False
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"prod: {failed}")
        run.wake_at = self.clock() + later["wait"]
        return True

    def _check_after_merge(self, run: Run, pr: dict[str, Any]) -> bool:
        """Checks the PR lists for after the merge run on its first merge, as the base is where they take effect."""
        if any(s["id"] == "after-merge" for s in run.pipeline["steps"]) or not AFTER_MERGE.search(pr.get("body", "")):
            return False
        run.pipeline["steps"].append(dict(AFTER_MERGE_STEP))
        run.step, run.status, run.phase, run.landed = len(run.pipeline["steps"]) - 1, "running", "", ""
        self.store.event(run, "after_merge")
        self.save(run)
        return True

    def _release_steps(self, run: Run, pr: dict[str, Any]) -> list[str]:
        """What the PR and the signed-off design say must be done by hand."""
        ticket = self.source_for(run).get(run.key).body
        found = section(pr.get("body", ""), "release steps") + section(ticket, "release steps")
        # Agents write "None." under the heading, which isn't a step for anyone.
        return list(dict.fromkeys(line for line in found if line.strip(" -*+.").lower() not in NO_STEPS))

    def _landed(self, run: Run) -> None:
        run.status, run.landed = "done", "merged"
        self.store.event(run, "landed", state=run.landed)
        self._move(run, "merged")
        self.save(run)

    def tidy(self, run: Run) -> str:
        """Tries again to take away the checkout and workspace of a run that's over, and says why if they stay."""
        over = run.landed or run.merged_by
        # What drop keeps for you: not a checkout that's gone already, nor a prepare's or sweep's, which never holds work.
        held = run.landed == "dropped" and not (run.preparing or run.sweeping) and run.worktree and Path(run.worktree).is_dir()
        refused = (
            f"is {run.label}, not done" if run.status != "done"
            else "is waiting for you to finish it" if run.with_you
            else "was dropped, so its worktree is yours to keep or delete" if held
            else "has a PR still in review, which needs its checkout" if not (over or run.on_a_pr)
            else ""
        )
        if refused:
            raise ToolError(f"{run.key} {refused}.")
        if not run.worktree:
            return f"{run.key} has no worktree left to tidy."
        if other := next((r for r in self.store.all() if (r.repo, r.key) != (run.repo, run.key) and r.worktree == run.worktree), None):
            raise ToolError(f"{run.key} shares its worktree with {other.repo}/{other.key}, so it stays.")
        head, path = "", run.worktree
        # As when it landed: only a delivery's checkout holds the PR's commits. One removed by hand needs no answer from GitHub.
        if Path(path).is_dir() and run.pr and not run.on_a_pr and not run.branch.endswith(AFTER_BRANCH):
            head = self.tools.pr_state(run.pr)["headRefOid"]
        if kept := self._tidy(run, head):
            raise ToolError(f"Kept {path}: {kept}")
        return f"Tidied {run.key}: worktree removed and workspace closed."

    def _sweep_scratchpads(self, run: Run) -> None:
        """The run's agents are done, so their scratchpads go: builds and downloaded libraries, up to 300,000 files each, which fill /tmp. Only sessions given this run's folder count, so a fix on the same checkout or a session of yours keeps its own, and a scratchpad that another running session holds stays even when a stray transcript names it. The run's own agents may still be open. Never stops the run ending."""
        if not run.worktree:
            return
        try:
            found = self.tools.scratchpads(Path(run.worktree), self.store.files(run))
            kept = self.tools.scratchpads_in_use(self.store.files(run)) if found else set()
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"scratchpads not looked for, so they stay: {failed}")
            return
        for where in found:
            real = os.path.realpath(where)
            if any(real == k or real.startswith(k + os.sep) or k.startswith(real + os.sep) for k in kept):  # a stray transcript can name any, or a folder above or inside one, and a live session's own is not this run's to take
                self.store.event(run, "check_failed", reason=f"scratchpad stays: {where} belongs to a session running now that wasn't given this run's folder")
                continue
            try:
                self.tools.remove_scratchpad(where)
            except STOPS as failed:
                self.store.event(run, "check_failed", reason=f"scratchpad stays: {failed}")

    def _tidy(self, run: Run, landed_head: str = "") -> str:
        """A landed run's checkout goes, unless it holds work: wt refuses uncommitted changes, and a head the PR's head doesn't contain has commits nobody pushed. Says why it stayed, or nothing."""
        if not run.worktree:
            return ""
        self._sweep_scratchpads(run)  # first, as the transcripts that name them are found by the checkout
        try:
            if Path(run.worktree).is_dir():  # a checkout someone deleted by hand is tidied already
                if landed_head and not self.tools.on_pr(Path(run.worktree), run.pr, landed_head):
                    raise ToolError("it has commits that aren't on the PR")
                self.tools.remove_worktree(Path(run.repo_path), Path(run.worktree))
            self._forget_settings(run.worktree)
            pane = run.pane
            run.worktree, run.pane, run.agent, run.step_pane, run.step_agent = "", "", "", "", ""
            self.store.event(run, "tidied")
            self.save(run)
            self.tools.back_to_board(pane)
            self.tools.close_workspace(pane)  # last, as it can be the workspace this is running in
        except STOPS as failed:
            self.store.event(run, "kept_worktree", reason=str(failed))
            return str(failed)
        return ""

    def _open_fix_pr(self, run: Run, report: Path) -> None:
        """Opens the draft for a fix made after the merge, as the agent's token can't. The file is the agent's, so nothing in it is taken on trust."""
        asked = self.store.files(run) / FIX_PR
        if not asked.exists():
            return
        try:
            found = json.loads(asked.read_text(encoding="utf-8"))
            branch, title, body = (found[name].strip() for name in ("branch", "title", "body"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as bad:
            raise Park(f"{asked} needs branch, title and body, each as text, so no PR was opened.") from bad
        if not branch or not title or branch.removeprefix("refs/heads/") == run.base or branch.startswith("-") or ":" in branch:
            raise Park(f"{asked} needs a title and a branch of the fix's own, not {run.base}, so no PR was opened.")
        work = Path(run.worktree)
        url = self.tools.find_pr(work, branch) or self.tools.create_pr(work, branch, run.base, title, body)
        text = report.read_text(encoding="utf-8")
        if url not in text:
            at = list(re.finditer(r"^VERDICT: [A-Z_]+\s*$", text, re.MULTILINE))[-1].start()  # the verdict stays last
            report.write_text(f"{text[:at]}Draft PR for the fix: {url}\n\n{text[at:]}", encoding="utf-8")
