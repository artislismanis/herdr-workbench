"""After the PR: following it through merge and each environment to prod, checks after the merge, and tidying up."""

import itertools
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from . import cost, livecheck
from .checkouts import mark_merged
from .engine_base import AFTER_BRANCH, AFTER_MERGE, AFTER_MERGE_STEP, ENVIRONMENTS, FIX_PR, LIVE_CHECK_STEP, NO_STEPS, PROD_CHECK, Park, STOPS, WORK_ITEM_CLOSED, UNMERGED
from .review import section
from .shell import ToolError
from .store import Run, stamp


def _commits(count: int) -> str:
    return f"{count} commit{'' if count == 1 else 's'}"


def unpushed_line(count: int, branch: str) -> str:
    if count < 0:
        return f"Workshop can't count the unpushed commits on {branch}."
    return f"{_commits(count)} on {branch} {'is' if count == 1 else 'are'}n't pushed." if count else ""


class Landing:
    """The part of the engine that lands a finished run."""

    def land(self, run: Run) -> Run:
        """Follow a finished run's PR, so the work item shows where the review has got to."""
        if not self.prod_due(run):
            return run
        try:
            pr = self.tools.pr_state(run.pr)
            run.opened = run.opened or not pr["isDraft"]
            if run.opened or pr["state"] != "OPEN":
                self._cost_your_review(run)
            if pr["state"] != "OPEN":
                self._end_fixes(run.pr, pr["state"].lower())  # first, as a merge leaves through _merged, which removes the checkout
            if pr["state"] == "MERGED" and not run.on_a_pr:
                self._merged(run, pr)
                return run
            if pr["state"] != "OPEN":
                state = pr["state"].lower()
                self.store.event(run, "landed", state=state, **run.conclude(state))
            if pr["state"] != "CLOSED":
                # A draft is still your-review, so the work item stays in progress until the PR opens.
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
            self.store.event(run, "landed", state=state.lower(), **run.conclude(state.lower()))
            self.save(run)
        return run

    def _end_fixes(self, url: str, how: str) -> None:
        """The PR is over, so nothing is left for a fix to do: whatever one is in the middle of stops."""
        for run in self.store.all():
            if not run.fixing or run.pr != url or run.landed:
                continue
            self._end_with_pr(run, how)

    def _end_with_pr(self, run: Run, how: str) -> None:
        """Ends one run in whatever state it is. A failure is logged, and the next tick tries again."""
        try:
            if run.command_pid:
                self.tools.stop_command(run.command_pid)
                run.command_pid = 0
            self._restore_proof(run)  # a delivery's checkout outlives its fix
            self._let_go(run, keep=False)
            self._end_wait(run)
            if left := self._count_unpushed(run):
                self.tools.notify(f"Workshop: {run.key} {how}", f"{run.pr} {left}")
            run.reason, run.phase = "", ""
            self._end_github_wait(run)
            run.blocked_at, run.command_pid, run.preflighting = 0.0, 0, False
            self.store.event(run, "landed", state=how, **run.conclude(how))
            self.save(run)
            self._release(run)
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=str(failed))

    def _release(self, run: Run, landed_head: str = "") -> None:
        """A finished run on a PR loses its checkout, unless another run shares it, such as a delivery: that keeps it, with its workspace and agent, and only this run's panes close."""
        if run.worktree and self._shares_checkout(run):
            self._sweep_scratchpads(run)
            delivery = self._sharing(run)
            panes = [pane for pane in (run.step_pane, "" if self._shares_pane(run) else run.pane) if pane]
            run.tidied_from, run.worktree, run.pane, run.agent, run.step_pane, run.step_agent = run.worktree, "", "", "", "", ""
            self.save(run)
            for pane in panes:  # last, as one can be the pane this is running in
                self.tools.close_pane(pane)
            if delivery:
                try:
                    if self.tools.read_token or run.independent:
                        self._keep_lead(delivery)  # this run's token and its leave to write its report are in the file
                    self._lock_protected(delivery, delivery.stands != "finished")
                except STOPS as failed:
                    self.store.event(run, "check_failed", reason=str(failed))
        else:
            self._tidy(run, landed_head)

    def prod_due(self, run: Run) -> bool:
        return not (run.deployed == "preprod" and run.merged_by and (not run.worktree or self.kept_why(run)) and self.clock() - run.prod_checked < PROD_CHECK)

    def prod_branches(self, run: Run) -> list[str]:
        return [branch for branch, kind in (run.environments or ENVIRONMENTS).items() if kind == "prod"]

    def _merged(self, run: Run, pr: dict[str, Any]) -> None:
        """A branch is an environment. Only prod ends a run, so a work item stays open while its work is in preprod."""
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
        if run.worktree and not self._dropped(run):  # what a drop kept is yours until `workshop tidy`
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
        if place and not any(s["id"] == "release" for s in run.pipeline["steps"]) and (found := self._release_steps(run, pr))[0]:
            if (steps := self._live_check(run, pr, *found)) is None:
                return
            (self.store.files(run) / "release.md").write_text("\n".join(["# Release steps", "", *steps, ""]), encoding="utf-8")
            run.pipeline["steps"].append({"id": "release", "stage": "Deploy", "kind": "gate", "report": "release", "go": "They're done", "change": "Say what went wrong"})
            run.step = len(run.pipeline["steps"]) - 1
            self._wait(run, "It's in prod, and it has release steps to do by hand.", "gate")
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
        run.end_hold()
        return True

    def _check_after_merge(self, run: Run, pr: dict[str, Any]) -> bool:
        """Checks the PR lists for after the merge run on its first merge, as the base is where they take effect."""
        if any(s["id"] == "after-merge" for s in run.pipeline["steps"]) or not AFTER_MERGE.search(pr.get("body", "")):
            return False
        run.pipeline["steps"].append(dict(AFTER_MERGE_STEP))
        run.step, run.stands, run.phase = len(run.pipeline["steps"]) - 1, "working", ""
        run.reopen()
        self.store.event(run, "after_merge")
        self.save(run)
        return True

    def _release_steps(self, run: Run, pr: dict[str, Any]) -> tuple[list[str], set[str]]:
        """What the PR and the signed-off design say must be done by hand, and which of those lines the description of the work item holds."""
        work_item = self.source_for(run).get(run.key)
        # A live check spends money, so only the description can start one. Comments and attached files are anyone's words.
        mine = section(work_item.body if work_item.description is None else work_item.description, "release steps")
        found = section(pr.get("body", ""), "release steps") + section(work_item.body, "release steps")
        # Agents write "None." under the heading, which isn't a step for anyone.
        return list(dict.fromkeys(line for line in found if line.strip(" -*+.").lower() not in NO_STEPS)), set(mine)

    def _live_check(self, run: Run, pr: dict[str, Any], steps: list[str], mine: set[str]) -> list[str] | None:
        """The release lines left for a person. A live check among them runs first on its scratch repo, so the lines are None where the run went on to make it, or waits for the installed workshop to hold the merge."""
        cfg = livecheck.person_config()
        if cfg.get("live_check", {}).get("inside") or any(s["id"] == LIVE_CHECK_STEP["id"] for s in run.pipeline["steps"]):
            return steps  # a run inside a check never starts one, and a check that ended keeps what it said
        found, by_hand = livecheck.split(steps)
        checks = [c for c in found if c["line"] in mine]
        if not checks:
            return steps
        check, by_hand = checks[0], by_hand + [c["line"] for c in found if c is not checks[0]]  # one check a run, and a live-check line from outside the description is no check, so the rest wait for a person
        repo, commit = Path(run.repo_path), (pr.get("mergeCommit") or {}).get("oid", "")
        if why := livecheck.problem(cfg, check, self.tools.file_at(repo, commit, check["recipe"]) is not None):
            return [f"The live check did not start: {why} Nothing was spent.", *steps]
        if why := livecheck.behind_reason(repo, commit):
            run.reason = why  # the run stays as it is and lands again on a later tick
            self.save(run)
            return None
        where = livecheck.folder(self.store, run.repo, run.key)
        shutil.rmtree(where, ignore_errors=True)
        livecheck.write_config(where, check["repo"], cfg["repos"][check["repo"]], livecheck.overlay_of(check["overlay"]), cfg.get("github"))
        (where / "check.json").write_text(json.dumps({**check, "by_hand": by_hand, "commit": commit, "installed": livecheck.installed_commit()}), encoding="utf-8")
        run.pipeline["steps"].append(dict(LIVE_CHECK_STEP))
        run.step, run.stands, run.phase = len(run.pipeline["steps"]) - 1, "working", ""
        run.reopen()
        self.store.event(run, "live_check", scratch=check["repo"], recipe=check["recipe"], budget=check["budget"])
        self.save(run)
        return None

    def live_fills(self, run: Run) -> dict[str, str]:
        """What the prompt of a live check says of its recipe, its scratch repo and where its workshop keeps its own config and state."""
        where = livecheck.folder(self.store, run.repo, run.key)
        check = livecheck.read_check(where) or {"recipe": "", "repo": "", "budget": 0, "commit": ""}
        return {"{recipe}": check["recipe"], "{scratch}": check["repo"], "{budget}": f"{check['budget']:g}", "{commit}": check["commit"]}

    def live_spent(self, run: Run) -> float:
        """The agent of the check and each `spent` event of the check's own state. The limits of the person never count it."""
        where = livecheck.folder(self.store, run.repo, run.key)
        inside = sum(e.get("usd") or 0 for e in livecheck.inner(where).history() if e["type"] == "spent")
        agent = sum(e.get("usd") or 0 for e in self.store.events(run) if e["type"] == "spent" and e["step"] == LIVE_CHECK_STEP["id"])
        return round(inside + agent, 4)

    def live_tick(self, run: Run) -> Run:
        """Moves the runs inside a check with the config and state of the check, and stops them at the budget. The spend is read first, so no step starts past it. A run at any other step is left alone."""
        if (run.current or {}).get("id") != LIVE_CHECK_STEP["id"]:
            return run
        where = livecheck.folder(self.store, run.repo, run.key)
        inside = livecheck.inner(where)
        check = livecheck.read_check(where)
        if check is None:
            reason = "live check: check.json is missing or can't be read"
            since_start = itertools.takewhile(lambda e: e["type"] != "live_check", reversed(self.store.events(run)))
            if not any(e["type"] == "check_failed" and e.get("reason") == reason for e in since_start):  # once, as each tick would log it again
                self.store.event(run, "check_failed", reason=reason)
            return run
        if not (where / livecheck.OVER).exists() and self.live_spent(run) >= check["budget"]:
            (where / livecheck.OVER).write_text("", encoding="utf-8")
            for one in inside.all():
                if not one.landed and (one.stands == "working" or self._live_stopped(one)):  # one waiting at its draft PR has delivered
                    self._live_workshop(run, where, "drop", one.key)
        elif not (where / livecheck.OVER).exists() and not self.throttle.hold_steps():
            self._live_workshop(run, where, "tick")
        runs = inside.all()
        if (where / livecheck.OVER).exists() or runs and not any(r.stands == "working" for r in runs):
            self._live_done(run, run.current)
        return run

    def _live_workshop(self, run: Run, where: Path, *argv: str) -> None:
        try:
            self.tools.live_workshop(livecheck.env_of(where), *argv)
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"live check, workshop {' '.join(argv)}: {failed}")

    @staticmethod
    def _live_stopped(one: Run) -> bool:
        """A run inside that ended without delivering, or stopped to ask a person. One waiting at its draft PR has delivered."""
        return one.stands == "stop" or one.landed in ("dropped", "closed") or one.stands == "wait" and not one.pr

    def _live_done(self, run: Run, step: dict[str, Any]) -> None:
        """Ends the check: workshop reads the runs inside and decides the verdict, writes `live-check.md`, says it on the work item, and ends the run or keeps its `release` gate."""
        where = livecheck.folder(self.store, run.repo, run.key)
        check = livecheck.read_check(where)
        if check is None:
            self._wait(run, "The live check lost its `check.json`, so workshop can't read the runs inside.", "broken")
            self.save(run)
            return
        runs, spent = livecheck.inner(where).all(), self.live_spent(run)
        stopped = [r for r in runs if self._live_stopped(r)]
        for one in runs:
            if one.stands == "working" and not (where / livecheck.OVER).exists():
                self._live_workshop(run, where, "drop", one.key)
        verdict = "OVER_BUDGET" if (where / livecheck.OVER).exists() else "FAILED" if not runs or stopped or any(r.stands == "working" for r in runs) else "PASS"
        rows = [f"- `{r.key}`: {r.label}" + (f", {r.pr}" if r.pr else "") + (f", stopped: {r.reason}" if r in stopped and r.reason else "") for r in runs] or ["- no run was started"]
        report = self.store.files(run) / "live-check.md"
        said = report.read_text(encoding="utf-8") if report.exists() else ""
        said = "\n".join(line for line in said.splitlines() if not line.startswith("VERDICT:")).strip()
        text = "\n".join([
            f"# Live check: `{check['recipe']}` on `{check['repo']}`", "",
            f"Spent ${spent:.2f} of ${check['budget']:g}. Installed commit: `{check['installed']}`. State of the check: `{livecheck.state_home(where) / 'workshop'}`.", "",
            "## Runs", "", *rows, "", *([said, ""] if said else []), "## Findings", "", "None written." if verdict == "PASS" else f"The check ended as {verdict}. See the runs above.", "", f"VERDICT: {verdict}", "",
        ])
        report.write_text(text, encoding="utf-8")
        self._let_go(run, keep=False)
        self.store.event(run, "step", step=step["id"], state="done", verdict=verdict)
        self._post(run, f"Live check `{check['recipe']}` on `{check['repo']}`: {verdict}. Spent ${spent:.2f} of ${check['budget']:g}.\n" + "\n".join(rows))
        left = check["by_hand"]
        if verdict == "PASS" and not left:
            self._tidy(run)
            self._landed(run)
            return
        lines = left if verdict == "PASS" else [f"The live check ended as {verdict}. {report} has the runs and the spend.", *left, check["line"]]
        (self.store.files(run) / "release.md").write_text("\n".join(["# Release steps", "", *lines, ""]), encoding="utf-8")
        run.pipeline["steps"].append({"id": "release", "stage": "Deploy", "kind": "gate", "report": "release", "go": "They're done", "change": "Say what went wrong"})
        run.step = len(run.pipeline["steps"]) - 1
        self._tidy(run)
        self._wait(run, "The live check passed, and it has release steps to do by hand." if verdict == "PASS" else f"The live check ended as {verdict}.", "gate")
        self.save(run)

    def _landed(self, run: Run) -> None:
        self.store.event(run, "landed", state="merged", **run.conclude("merged"))
        self._move(run, "merged")
        self.save(run)

    def tidy(self, run: Run) -> str:
        """Tries again to take away the checkout and workspace of a run that's over, and says why if they stay."""
        over = run.landed or run.merged_by
        dropped = self._dropped(run)
        refused = (
            f"is {run.label}, not done" if run.stands != "finished"
            else "is waiting for you to finish it" if run.with_you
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
        if Path(path).is_dir() and run.pr and not (dropped or run.on_a_pr or run.branch.endswith(AFTER_BRANCH)):
            head = self.tools.pr_state(run.pr)["headRefOid"]
        if kept := self._tidy(run, head, dropped):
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

    def _check_clean(self, run: Run) -> None:
        """Raises where the checkout has edits, or where its HEAD isn't the branch of the run, which later checks take it to be."""
        work = Path(run.worktree)
        if run.proof_laid:  # it can look clean, with the change held only in a loose tree
            raise ToolError("the proof's base files may still be in it, in place of the change")
        if self.tools.changes(work):
            raise ToolError("it has uncommitted or untracked files")
        if (on := self.tools.current_branch(work)) != run.branch:
            raise ToolError(f"it's on {on or 'a detached HEAD'}, not {run.branch}")

    def _check_holds_nothing(self, run: Run) -> str:
        """Returns the commit it checked. Raises where a dropped run's checkout holds anything that is only on this machine. A check that fails raises too, so it never counts as clean."""
        work = Path(run.worktree)
        self._check_clean(run)
        checked = self.tools.head(work)
        if run.on_a_pr:
            pr = self.tools.pr_state(run.pr)
            if not self.tools.on_pr(work, run.pr, pr["headRefOid"]):
                raise ToolError(f"{run.branch} has commits that aren't on the PR")
            # A review commits nothing, and its HEAD moves as the PR does.
            if pr["state"] != "MERGED" and not run.reviewing:
                if not run.start:  # "..HEAD" counts nothing
                    raise ToolError(f"workshop didn't record where this run began, so it can't count its commits on {run.branch}")
                if count := self.tools.own_commits(work, run.start):
                    raise ToolError(f"{run.branch} has {_commits(count)} of this run's, on a PR that isn't merged")
            return checked
        self.tools.tip(work, run.base)  # fetched, as origin's copy here can be old
        if not (count := self.tools.ahead(work, run.base)):
            return checked
        if run.pr and (pr := self.tools.pr_state(run.pr))["state"] == "MERGED" and self.tools.on_pr(work, run.pr, pr["headRefOid"]):
            return checked
        raise ToolError(f"{run.branch} has {_commits(count)} that {'is' if count == 1 else 'are'}n't on {run.base} or in a merged PR")

    def _check_unseen(self, run: Run) -> None:
        """Raises, and tells you, where the checkout of a dropped, merged or closed run can hold work `git status` can't see."""
        if not self._owned(run):
            why = "workshop has no record that it made this worktree"
        else:
            try:
                why = self.tools.unseen_work(Path(run.worktree), Path(run.repo_path))
            except STOPS as failed:
                why = f"workshop couldn't check for work git status can't see: {failed}"
        if not why:
            return
        told = next((e for e in reversed(self.store.events(run)) if e["type"] in ("kept_notice", "claimed")), {})
        if why != told.get("reason"):  # a merged run that waits for prod is tidied on each tick
            try:
                self.tools.notify(f"Workshop: {run.key} kept its worktree", f"{run.worktree} stays: {why}")
                self.store.event(run, "kept_notice", reason=why)
            except STOPS as unsent:
                self.store.event(run, "check_failed", reason=f"notice: {unsent}")
        raise ToolError(why)

    def _clear_dropped(self, run: Run) -> None:
        """A dropped run's checkout goes where it holds no work. One that another run records stays: a run on a PR only gives up its claim."""
        try:
            if not run.worktree or not self._shares_checkout(run):
                self._tidy(run, dropped=True)
            elif run.on_a_pr:
                self._release(run)
            else:
                self._sweep_scratchpads(run)
                self.store.event(run, "kept_worktree", reason=f"another run, {self._sharing(run).key}, uses it too")
                self._lock_protected(run, False)
        except STOPS as failed:  # the run has ended, whatever stays behind
            self.store.event(run, "check_failed", reason=f"clean-up after the drop: {failed}")

    def tidy_closed(self, run: Run) -> None:
        """The work item is closed, so a stopped run ends, its worktree goes and its branch stays: features/leftovers.md. One stopped after its merge is left alone, as the merge closes the work item and work such as release steps is still to do."""
        stopped = run.stands in ("stop", "wait") and not run.merged_by
        if not stopped and not (run.stands == "finished" and (run.landed or run.merged_by)):
            return
        if not run.worktree or not Path(run.worktree).is_dir() or self._shares_checkout(run):
            return
        work, panes = Path(run.worktree), [pane for pane in (run.pane, run.step_pane) if pane]
        try:
            if any(self.tools.pane_agent_active(pane) for pane in panes):
                raise ToolError("its agent is at work")
            pr = self.tools.pr_state(run.pr) if run.pr else {}
            if pr.get("state") == "OPEN":
                raise ToolError("its PR is still open")
            if stopped and pr.get("state") == "MERGED" and not run.on_a_pr:
                raise ToolError("its PR has merged, and the run has still to land")
            self._check_clean(run)
            self._check_unseen(run)
            if lone := self.tools.lone_commit(work, run.pr, pr.get("headRefOid", "")):
                raise ToolError(f"it has {lone[:12]}, a commit found nowhere else")
            if held := self.tools.processes_in(work, panes):
                raise ToolError(f"a process still runs in it: {held[0]}")
            beside = bool(panes) and self.tools.panes_beside(panes)
            unmerged, tree = self._unmerged(run), run.checking or run.reviewed or self.tools.snapshot(work)
            if not self.source_for(run).closed(run.key):  # read before the lock, and opened again since
                return
            self.tools.remove_worktree(Path(run.repo_path), work, keep_branch=True)  # before the run ends, so a refusal leaves it as it is
        except STOPS as kept:
            if str(kept) != self.kept_why(run):  # each hour finds the same
                self.store.event(run, "kept_worktree", reason=str(kept))
            return
        run.kept_branch = unmerged
        if stopped:
            run.checking = tree  # the drop files the findings by it, and has no worktree to take it from
            self._drop(run, WORK_ITEM_CLOSED, person=False, clear=False)
        self._forget_checkout(run, beside)

    def _dropped(self, run: Run) -> bool:
        """Whether you dropped it since it last started. One dropped after its merge never says so in `landed`."""
        return run.landed == "dropped" or next((e["type"] for e in reversed(self.store.events(run)) if e["type"] in ("dropped", "claimed")), "") == "dropped"

    def _count_unpushed(self, run: Run) -> str:
        """What a reply or conflict run ends with that is only on this machine, as a line for you, or nothing."""
        if not (run.replying or run.resolving) or not run.worktree:
            return ""
        work, tip = (Path(run.worktree), "HEAD") if Path(run.worktree).is_dir() else (Path(run.repo_path), run.branch)
        try:
            run.left_unpushed = self.tools.unpushed(work, run.branch, tip)
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"unpushed commits: {failed}")
            run.left_unpushed = -1  # not known, which must not read as none
        return f"{unpushed_line(run.left_unpushed, run.branch)} {run.push_waits if run.left_unpushed else ''}".strip()

    def unpushed_left(self, run: Run) -> str:
        """The same line, counted again, as you may have pushed since. The count from the end stands where git can't say."""
        if not run.left_unpushed:
            return ""
        try:
            if not self.tools.has_branch(Path(run.repo_path), run.branch):
                return ""
            return unpushed_line(self.tools.unpushed(Path(run.repo_path), run.branch, run.branch), run.branch)
        except STOPS:  # status only reads, so it logs nothing and says what the run ended with
            if run.left_unpushed < 0:
                return unpushed_line(run.left_unpushed, run.branch)
            return f"ended with {_commits(run.left_unpushed)} on {run.branch} unpushed, and workshop can't check now."

    def kept_why(self, run: Run) -> str:
        """Why a finished run still has its checkout or a dropped one its branch, or nothing where it has neither or isn't finished with them."""
        if run.kept_branch and not run.worktree:
            try:
                gone = not self.tools.has_branch(Path(run.repo_path), run.branch) or run.kept_branch == UNMERGED and not self.tools.own_commits(Path(run.repo_path), f"origin/{run.base}", run.branch)
                return "" if gone else run.kept_branch
            except STOPS:
                return run.kept_branch
        if not run.worktree or not Path(run.worktree).is_dir():
            return ""
        if run.stands in ("stop", "wait"):  # such as one whose work item closed. A line from before this stop is old
            last = next((e for e in reversed(self.store.events(run)) if e.get("held_as", e["type"]) in ("kept_worktree", "stop", "wait")), {})
            return last["reason"] if last.get("type") == "kept_worktree" else ""
        if run.stands != "finished" or not (run.landed or run.merged_by):
            return ""
        said = next((e["reason"] for e in reversed(self.store.events(run)) if e["type"] == "kept_worktree"), "")
        return said or ("dropped before workshop recorded why" if run.landed == "dropped" else "")

    def _tidy(self, run: Run, landed_head: str = "", dropped: bool = False) -> str:
        """A finished run's checkout goes, unless it holds work: wt refuses uncommitted changes, and a head the PR's head doesn't contain has commits nobody pushed. A dropped run's is checked first, and its branch goes too. Says why it stayed, or nothing."""
        if not run.worktree:
            return ""
        self._sweep_scratchpads(run)  # first, as the transcripts that name them are found by the checkout
        over = dropped or run.merged_by or run.landed in ("merged", "closed")
        try:
            if run.check_of:  # a throwaway checkout of a commit the clone has, with nothing in it to keep
                if Path(run.worktree).is_dir():
                    self.tools.remove_checkout(Path(run.repo_path), Path(run.worktree))
            elif Path(run.worktree).is_dir():  # a checkout someone deleted by hand is tidied already
                self._lock_protected(run, False)  # ahead of the checks, as any of them can leave the checkout to you
                if dropped:
                    checked = self._check_holds_nothing(run)
                elif landed_head and not self.tools.on_pr(Path(run.worktree), run.pr, landed_head):
                    raise ToolError("it has commits that aren't on the PR")
                if over:
                    self._check_unseen(run)
                self.tools.remove_worktree(Path(run.repo_path), Path(run.worktree))
                if dropped:
                    self._delete_branch(run, checked)
            self._forget_checkout(run)
        except STOPS as failed:
            self.store.event(run, "kept_worktree", reason=str(failed))
            return str(failed)
        return ""

    def _forget_checkout(self, run: Run, beside: bool = False) -> None:
        """Forgets a checkout that has gone, and closes its workspace. Where another pane is `beside` those of the run, only those close."""
        self._forget_settings(run.worktree)
        pane, panes = run.pane, [pane for pane in (run.step_pane, run.pane) if pane]
        run.tidied_from, run.worktree, run.pane, run.agent, run.step_pane, run.step_agent = run.worktree, "", "", "", "", ""
        self.store.event(run, "tidied", path=run.tidied_from)
        self.save(run)
        if beside:
            for one in panes:
                self.tools.close_pane(one)
        else:
            self.tools.back_to_board(pane)
            self.tools.close_workspace(pane)  # last, as it can be the workspace this is running in

    def _unmerged(self, run: Run) -> str:
        """What `workshop status` says of a branch that outlives its worktree, or nothing where all of it is merged. A check that fails says so too, as `kept_why` counts again."""
        try:
            self._check_holds_nothing(run)
        except STOPS:
            return UNMERGED
        return ""

    def _delete_branch(self, run: Run, checked: str) -> None:
        """wt keeps a branch it can't see is merged, such as one squashed into another base. The check before has proved it."""
        try:
            if self.tools.has_branch(Path(run.repo_path), run.branch):
                self.tools.delete_branch(Path(run.repo_path), run.branch, checked)
        except STOPS as failed:  # the checkout has gone already, so the rest of the tidy goes on
            run.kept_branch = str(failed)
            self.store.event(run, "check_failed", reason=f"branch {run.branch} stays: {failed}")
            try:
                self.tools.notify(f"Workshop: {run.key} kept its branch", f"{run.branch} stays: {failed}")
            except STOPS as unsent:
                self.store.event(run, "check_failed", reason=f"notice: {unsent}")

    def _open_fix_pr(self, run: Run, report: Path) -> None:
        """Opens the draft for a fix made after the merge, as the agent's token can't. The file is the agent's, so nothing in it is taken on trust."""
        asked = self.store.files(run) / FIX_PR
        if not asked.exists():
            return
        try:
            found = json.loads(asked.read_text(encoding="utf-8"))
            branch, title, body = (found[name].strip() for name in ("branch", "title", "body"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as bad:
            raise Park(f"{asked} needs branch, title and body, each as text, so no PR was opened.", "report") from bad
        if not branch or not title or branch.removeprefix("refs/heads/") == run.base or branch.startswith("-") or ":" in branch:
            raise Park(f"{asked} needs a title and a branch of the fix's own, not {run.base}, so no PR was opened.", "report")
        work = Path(run.worktree)
        url = self.tools.find_pr(work, branch) or self.tools.create_pr(work, branch, run.base, title, body)
        text = report.read_text(encoding="utf-8")
        if url not in text:
            at = list(re.finditer(r"^VERDICT: [A-Z_]+\s*$", text, re.MULTILINE))[-1].start()  # the verdict stays last
            report.write_text(f"{text[:at]}Draft PR for the fix: {url}\n\n{text[at:]}", encoding="utf-8")
