"""Moves runs through their pipelines. It holds no state between calls: every decision
reads the run's file and an outside fact, so any process can take over from any point."""

import sys
import time
from collections.abc import Callable
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

from . import causes, features, hidden, work_item_copy, where, workstreams
from .cost import summary, total
from .engine_base import AFTER_BRANCH, AFTER_MERGE, AFTER_MERGE_STEP, AGENT_NAME, APPROVALS, BUDGET_NOTICE, CHANGED, CI_LIVE, CI_MINUTES, CI_NONE, CI_SETTLE, COMMITS, COPILOT_MINUTES, CUT_OFF, ENVIRONMENTS, FAILED_CHECKS, FIX_PR, LIVE_CHECK_STEP, MANUAL, MAY_PUSH, NO_COMMITS, NO_PUSH, NO_STEPS, OTHERS, PASSED_CHECKS, PROD_CHECK, PROMPT_MINUTES, PROPOSAL_FIELDS, PUSHES, QUEUE, QUIET_MINUTES, RED_CI, STALL_MINUTES, REFUSED, RESTACKS, RESTACK_STEP, RETRY_AFTER, REVIEW_CALL, SETTINGS, STEP_TIMEOUT, SWEEPS, SWEEP_EVERY, TEMPLATES, WAITING, WATCH, _agreed_as, _effort_and_ttl, _risk_line, _same_json, _sorts_findings, check_lines, ci_state, commit_rules, hooks_of, part, refused_note, unfinished  # noqa: F401  # imported from here elsewhere
from .engine_base import PREFIX, PR_TEXT, Park, STOPS, WORK_ITEM_CLOSED, at_rework_gate, outside_plan, pr_text, spoken, template_headings, gate_code, route_code
from .engine_finding_tests import FindingTests, RECORD as FINDING_TESTS, REPORT as FINDING_TESTS_REPORT
from .engine_interventions import Interventions
from .engine_keeping import Keeping
from .engine_landing import Landing
from .engine_planning import Planning
from .engine_proof import Proof
from .engine_premise import Premise
from .engine_reviews import Reviews
from .engine_rules import Rules
from .engine_safety import Safety
from .engine_steps import Steps
from .engine_together import Together
from .engine_writes import Writes
from .findings import FILE as FINDINGS, OLD_FAULTS
from .pipeline import PipelineError, prompt_text, prompts_of
from .publishers import PAGE, add_link, for_lead, links_of, name_of, publish, unposted
from .reason_codes import PUSHED_OVER, checked, code_of, is_cap
from .review import decisions, proposed_places
from .scanners import safe_name
from .shell import Limited, Offline, Unanswered, calling, github_held, limited_by
from .sources import Source, for_readers, owner, short_summary
from .stops import mark
from .store import FOCUS, Run, Store
from .throttle import Throttle
from .tools import CommitRefused, Shadowed, Tools, slug, tracking_ref


REPORT_ROOM = 60000  # of an analysis report folded into a comment, as GitHub refuses one over 65,536 characters

# Each part of the engine is a module of its own, engine_<part>.py. This one holds a run's core moves: start, advance, finish and stop.
class Engine(Steps, Rules, Interventions, Landing, Keeping, Planning, Reviews, Safety, Writes, Premise, Proof, FindingTests, Together):
    def __init__(self, tools: Tools, store: Store, source_for: Callable[[Run], Source], throttle: Throttle, clock: Callable[[], float] = time.time, prefix: str = PREFIX, budget_for: Callable[[Run], float] = lambda run: 0, budget_stops: Callable[[Run], bool] = lambda run: True, qa_minutes_for: Callable[[Run], int] = lambda run: 0, flaky_for: Callable[[Run], list[str]] = lambda run: [], quiet_minutes: int = QUIET_MINUTES, prompt_minutes: int = PROMPT_MINUTES, stall_minutes: int = STALL_MINUTES, quarantine_after: Callable[[Run], int] = lambda run: 0, keeps_adrs: Callable[[Run], bool] = lambda run: False, publishers: dict[str, dict[str, Any]] | None = None, auto_approve_for: Callable[[Run], list[str]] = lambda run: [], overlap_waits_for: Callable[[Run], str] = lambda run: "pr", never_holds_for: Callable[[Run], list[str]] = lambda run: [], risk_for: Callable[[Run], str] = lambda run: "", note_rounds: int = 2, needs_labels_for: Callable[[Run], bool] = lambda run: False, off_list_for: Callable[[Run, list[str]], str] = lambda run, keys: "workshop has no list of what it may queue") -> None:
        self.tools, self.store, self.throttle, self.clock = tools, store, throttle, clock
        self.holds: dict[str, str] = {}  # what this tick holds from landing, by PR URL
        self.verdicts: dict[str, dict[str, str]] = {}  # what this tick makes of each PR it looked at, by PR URL
        self.source_for: Callable[[Run], Source] = lambda run: self.outlet(run, source_for(run))
        store.clean = self._cleaned  # the one way out for the event log
        self.off_list_for = off_list_for  # why `without_me.queue` leaves out one of these work items, or nothing
        self.risk_for = risk_for  # the highest risk the run's work item is labelled with now, or none
        self.needs_labels_for = needs_labels_for  # whether a work item filed beside the run's own must have a size and a risk label
        self.auto_approve_for = auto_approve_for  # the sources your own config.toml switches on for the run's repo
        self.publishers = publishers or {}  # where an approved analysis report can go besides its work item, by name
        self.keeps_adrs = keeps_adrs  # the repo's `decisions` key: a glossary and ADRs, not workflow.md's standing decisions
        self.budget_for = budget_for  # dollars a run may spend before it stops for you, 0 for no limit
        self.quarantine_after = quarantine_after  # failed runs in a row before a work item is quarantined, 0 for never
        self.budget_stops = budget_stops  # false when the budget only warns
        self.qa_minutes_for = qa_minutes_for  # the repo's time limit for qa, 0 for the step's own
        self.overlap_waits_for = overlap_waits_for  # `merge` or `pr`: how long a run that shares a file with an earlier one waits after tasks
        self.never_holds_for = never_holds_for
        self.flaky_for = flaky_for  # the repo's checks that get one rerun before the builder looks for a cause
        self.quiet_minutes = quiet_minutes  # how long a working agent's pane may hold still before it's told to carry on
        self.prompt_minutes = prompt_minutes  # how long an agent may sit at a prompt in its pane before the run stops for you
        self.note_rounds = note_rounds  # the send-backs by one step before the builder writes a design note
        self.stall_minutes = stall_minutes  # how long a working agent may go with no new commit before the board marks the run stalled
        self.full: Callable[[], bool] = lambda: False  # whether max_active is reached, set from the config by the command line and the tick
        self.check_waits: Callable[[Run], str] = lambda run: ""  # what the run's second check waits for, set where `full` is
        self.mark = prefix + " "
        self.command = "/" + prefix.strip("[]")  # [ai] gives /ai
        self.wait: Callable[[float], None] = time.sleep  # for the few seconds a step can't leave to the next tick
        self.person = False  # a person gave this command, set by the command line. features/without_me.md
        self.via = ""  # `board` where a key there gave this command, set by the command line
        self.principal = False  # the words of this command are the Principal's own, set by the command line
        self.deciding = False  # `decide` runs another command, which holds what the person said
        self.expected: str | None = None  # the stop the board drew its card from, set by the command line
        self.comment = False  # the answer being acted on came as a work item comment
        self.acts: frozenset[str] = frozenset()  # `[lead] act`, set from the config by the command line and the tick

    def start(self, repo: str, key: str, repo_path: Path, base: str, pipeline: dict[str, Any], source: Source, override: bool = False, restart: bool = False, commands: dict[str, str | list[str]] | None = None, pr: str = "", claimed: bool = False, replying: bool = False, preparing: bool = False, at: int = 0, until: int = 0, environments: dict[str, str] | None = None, sweeping: str = "", fixing: bool = False, below: str = "", resolving: bool = False, budget: float = 0.0, cell: str = "", independent: bool = False, review_findings: str = "", tag_cell: str = "", check_of: str = "", commit: str = "", settings: dict[str, Any] | None = None, ladder: list[str] | None = None) -> Run:
        if self.store.exists(repo, key) and not restart:
            raise Park(f"{key} already has a run. Use workshop resume {repo}/{key}, or start it with --restart to redo it from the top.")
        if not self.tools.identity_ok(repo_path):
            raise Park("Set git user.name and user.email first: the agents and workshop commit with them.")
        reason = "" if override else source.guard(key, below) if below else source.guard(key)  # type: ignore[call-arg]  # only work item sources stack
        if reason:
            raise Park(f"{key}: {reason}")
        if restart and self.store.exists(repo, key):
            mid = self.store.load(repo, key)
            if mid.edit_digest and mid.edit_write:
                raise Park(f"{key} was cut off as it applied the diff you said yes to, so that edit may be half in place. Run `workshop apply-edit {repo}/{key}` to finish it, send a note, or drop the run first.")
        if restart and self.store.exists(repo, key) and (left := self.store.load(repo, key)).proof_laid:
            self._restore_proof(left)  # the new run keeps the worktree
        for name in prompts_of(pipeline):  # before the claim, so a missing prompt costs nothing
            try:
                prompt_text(name, repo_path, repo)
            except PipelineError as missing:
                raise Park(str(missing)) from missing
        from .features.versions import digest, parts_of  # here, as `workshop update` loads no feature file

        made = pipeline, cell, settings or {}, repo_path, repo  # what the run starts with: features/versions.md
        version, parts = digest(*made), parts_of(*made)
        kinds = {s["id"]: s["kind"] for s in pipeline["steps"]}
        if (commands or {}).get("touched") and not pr and "qa" in kinds and "ci" not in list(kinds.values())[list(kinds).index("qa") :]:
            raise Park(f"{repo} sets `touched`, so qa leaves the full suite to CI, and pipeline {pipeline['name']} has no `ci` step after `qa` to wait for it. Add one, or take `touched` out.")
        # Read now, as origin's base moving on while the fix is checked mustn't stop it.
        base_tip = self.tools.tip(repo_path, base) if resolving else ""
        old = self.store.load(repo, key) if restart and self.store.exists(repo, key) else None
        if old:
            self._clear_branch(old, base, below)
        below_head = self._onto_new_base(old, base, below) if old and below else ""
        if replying or fixing:
            self._end_review(repo, pr)
        # Asked before the claim, which takes the label off.
        queued_at = None if pr or replying or fixing or preparing or sweeping else self._queued_at(repo, key, source)
        read = work_item_copy.live(source, key) if old else None  # before anything changes, so a work item that can't be read leaves the run as it was
        source.claim(key)
        run = Run(repo=repo, key=key, repo_path=str(repo_path), base=base, pipeline=pipeline, commands=commands or {}, pr=pr, reviewing=bool(pr or check_of) and not replying and not fixing, replying=replying, fixing=fixing, begun=self.clock(), claimed=claimed, preparing=preparing, step=at, until=until, environments=environments or {}, sweeping=sweeping, below=below, resolving=resolving, base_tip=base_tip, cell_usd=budget, cell=cell, independent=independent, review_findings=review_findings, check_of=check_of, start=commit, together=True, tag_cell=tag_cell, ladder=ladder or [])
        if old:
            self._end_github_wait(old)  # the new run starts with none of it
            # Same worktree, workspace and agent, so a redo leaves nothing behind.
            run.below_head = below_head
            run.held_theirs = old.held_theirs
            if not (run.on_a_pr or run.preparing or run.sweeping):  # those restart themselves
                self._cut_off_attempt(old, run)
                run.guidance = [one | {"planned": False} for one in old.guidance if not one["read"]]
                run.replan = True
            run.work_item_changed = old.work_item_changed  # work sent back reads the work item again
            run.old_reports = [path.stat().st_mtime_ns for path in self.store.files(run).glob("*") if path.is_file()]
            run.bug = old.bug  # a redo from later on never reads the tasks
            if run.analysing:  # its cell has no risk, and its PR can still be open: features/second_check.md
                run.risk = old.risk if old.analysing else old.risk or old.cell.partition("-")[2]
            run.hidden_laid = old.hidden_laid  # the copies are still in the worktree
            run.worktree, run.branch, run.pane, run.agent = old.worktree, old.branch, old.pane, old.agent
            if check_of:  # its checkout was for the commit before
                run.worktree, run.pane, run.agent = "", "", ""
            run.talk_pane, run.agent_kind = old.talk_pane, old.agent_kind  # the pane is still open, and the agent still holds its token
            run.step_pane, run.step_agent = old.step_pane, old.step_agent  # still open if nothing was posted, for the next fresh step to let go of
            run.loops = {step: used for step, used in old.loops.items() if step.endswith("#")}
            if run.fixing:  # a new red or a new conflict, so nothing said or found about the last one counts
                for name in ("answers.md", "feedback.md", "qa.md", "ci.md"):
                    self._keep_earlier(self.store.files(run) / name)
            if run.reviewing and not check_of:  # a check starts its clock and its commit afresh
                if run.worktree:
                    self._catch_up(run, old.reviewed)
                else:  # it went when the last review was posted, and a new one is made below
                    run.reviewed = old.reviewed
                run.begun, run.claimed, run.noticed = old.begun, old.claimed or claimed, old.noticed
        if read:
            work_item_copy.save(self.store, run, read)
        else:
            (self.store.files(run) / work_item_copy.FILE).unlink(missing_ok=True)  # left by a run whose state file someone removed
        self.save(run)
        carried = run.resolving and "merge" in self.acts
        if carried:
            self._carry_go(run)
        else:
            self._lose_go(run, "has a new run on it")
        if old and not (carried and old.pr == run.pr):
            self._lose_go(old, "was restarted")
        if below:
            workstreams.stacked(self.store, run)  # before its first `work-item.md`
        self._close_findings(run, "the run was restarted")
        self._keep_earlier(self.store.files(run) / FINDINGS)  # a new claim settles nothing from the last
        self._keep_earlier(self.store.files(run) / OLD_FAULTS)
        self._keep_earlier(self.store.files(run) / FINDING_TESTS)  # nor holds it to the last one's tests
        self._keep_earlier(self.store.files(run) / FINDING_TESTS_REPORT)
        self._forget_copies(run)
        if old:
            if run.replying:
                self._keep_earlier(self.store.files(run) / "work-item.md")  # what people said last time, for the learn sweep
            self._keep_earlier(self.store.files(run) / "context.md")  # so a stranger's words from last time don't carry over
            if run.worktree:  # a new checkout gets its `work-item.md` when it's made
                self._write_work_item(run)
        self.store.event(run, "claimed", override=override, restart=restart, queued_at=queued_at, version=version, parts=parts)
        if override:
            self._intervened(run, "over-cap", "")
        if restart and not (run.on_a_pr or run.preparing or run.sweeping):  # those restart themselves
            self._intervened(run, "restart", "")
        self._move(run, "working")
        self._post(run, "Started an analysis. The report comes here when it's done." if run.analysing else f"Started, on branch workshop/{slug(key)}" + (f", on top of the PR for {below}." if below else "."))
        return self.advance(run)

    def github_meter(self) -> Any:
        """The wait for GitHub's limit, on this store and clock. A run can be moved with no command line to set one up."""
        from .features import github_limit  # here, as `workshop update` loads no feature file

        return github_limit.attach(self.store.root, self.clock)

    @calling("step")
    def advance(self, run: Run) -> Run:
        """Move a run as far as it can go now. On hold and finished runs stay put."""
        self.github_meter()
        from .features import note as guidance  # here, as `workshop update` loads no feature file

        while run.stands == "working":
            if run.check_of and run.stopped_at:  # a check that stopped never carries on: features/second_check.md
                return self._check_again(run)
            if run.wake_at > self.clock() and run.limit_cut.get("wake") == run.wake_at and not self.throttle.hold_steps() and self.throttle.fallen(run.limit_cut):
                run.wake_at = 0.0  # a restart that waited on the limit, which was reset early
            if run.queued_at or run.wake_at > self.clock() or run.github_until > self.clock() and github_held():
                break
            run.wake_at = 0.0
            if run.github_until:
                run.github_until = 0.0
                run.hold_back("")
                self.store.event(run, "limit", reason="", reason_code="")
            # A proof that stopped partway may have left the base's files, so they go back before anything reads them.
            if run.proof_laid and not run.phase.startswith("proof-") and run.worktree and Path(run.worktree).is_dir():
                try:
                    self._restore_proof(run)
                except STOPS as stop:
                    self._park(run, f"Putting the change's files back after the proof failed: {stop}. {self._how_to_restore(run)}", "broken")
                    self.save(run)
                    break
            step = run.current
            if step is None:
                try:
                    if self._reviews_hold(run, step) or guidance.back_to_build(self, run, step):
                        self.save(run)
                        continue
                    self._finish(run)
                except (Park, *STOPS) as stop:
                    if limit := limited_by(stop):
                        self._wait_for_github(run, limit)
                    else:
                        self._park(run, str(stop), code_of(stop))
                    self.save(run)
                break
            if run.underway != run.step:
                run.underway = -1  # or a send-back to that step would pass as a restart of it
            if run.phase == "" and (self._held_for_prod(run, step) or self._held_for_files(run)):
                self.save(run)
                break
            if run.phase == "" and run.open_checked != run.step and self._work_item_closed(run):
                try:
                    self._drop(run, WORK_ITEM_CLOSED, person=False)
                except STOPS as stop:
                    self._stopped(run, step, f"{step['id']} failed: {stop}", code_of(stop))
                    self.save(run)
                break
            if run.below and run.phase == "" and run.worktree and step["kind"] != "gate" and step["id"] != "restack":
                self.restack(run)  # between steps nothing works in the checkout, so a stacked branch catches up
                if run.stands != "working":
                    break
                step = run.current
            if step["id"] == "restack" and run.phase == "" and not (self.store.files(run) / "onto.md").exists():
                run.step += 1  # its move is done, and a rework round comes back past it
                self.save(run)
                continue
            if run.phase == "" and run.leaves_out(step):
                run.step += 1
                self.save(run)
                continue
            before = (run.step, run.phase)
            try:
                if step["kind"] != "gate":  # nothing works in the checkout at a gate, and a sweep's has gone
                    self._prepare(run)
                if run.phase == "" and (self._rewritten(run) or self._reviews_hold(run, step) or guidance.back_to_build(self, run, step)):
                    pass  # the run is at a proof, a review or a build again, or stopped on one
                elif step["kind"] == "agent":
                    self._agent(run, step)
                elif step["kind"] == "command":
                    self._command(run, step)
                elif step["kind"] == "proof":
                    self._proof(run, step)
                elif step["kind"] == "ci":
                    self._ci(run, step)
                elif step["kind"] == "copilot":
                    self._copilot(run, step)
                elif step.get("proposals"):
                    self._settle(run, step)
                elif step["kind"] == "gate" and run.analysing:
                    self._report_gate(run)
                elif step["kind"] == "gate":
                    if not (run.on_a_pr or run.preparing or run.sweeping or run.merged_by) and step["id"] != "release":
                        self._shadow(run, step["id"])
                    ask = step.get("ask") or f"{step['report']} needs your approval."
                    if not at_rework_gate(run):
                        self._wait(run, ask, gate_code(step))
                    else:
                        from .features import own_rework  # here, as `workshop update` loads no feature file

                        if why := own_rework.starts(self, run):
                            self._wait(run, f"{ask}\nWorkshop didn't start it: {why}.", gate_code(step))
                else:
                    self._draft_pr(run)
            except Park as stop:
                self._stopped(run, step, str(stop), code_of(stop))
            except Unanswered as stop:  # herdr gave no answer, which isn't a death: the run stays as it was, and the next tick asks again
                self.store.event(run, "unanswered", step=step["id"], reason=str(stop))
                break
            except Offline as stop:
                if self._repeats_nothing(run, step) and not isinstance(stop, Limited):
                    self.store.event(run, "offline", step=step["id"], reason=str(stop))  # the next tick tries again
                else:
                    self._stopped(run, step, f"{step['id']} failed: {stop}", code_of(stop))
            except STOPS as stop:
                self._stopped(run, step, self._prompt_failed(run, step, stop), code_of(stop))
            if run.restarted and (run.phase or run.step != before[0]):
                self._restart_under_way(run)
            if before[1] or run.phase not in ("", "unsent"):
                run.underway = before[0]  # not for a start the usage limits held or that failed, so a priority run can still hold it
            if (run.step, run.phase) != before or run.stands != "working":
                run.open_checked = -1  # a step that starts again asks again
            self.save(run)
            if (run.step, run.phase) == before or run.github_until:  # a wait set just now ends this pass
                break
        return run

    def _work_item_closed(self, run: Run) -> bool:
        """Asked once as a step is about to start, so a closed work item never gets a PR. A failed ask lets the run carry on."""
        if run.on_a_pr or run.merged_by or run.sweeping:
            return False
        run.open_checked = run.step  # set first, so a failed ask is still one ask
        try:
            if not self.source_for(run).closed(run.key):
                return False
            return not (run.pr and self.tools.pr_state(run.pr)["state"] == "MERGED")  # a merged PR closes its own work item, and that run has still to land
        except STOPS as failed:
            if isinstance(failed, Limited):
                run.open_checked = -1  # or the step would go on after the wait without this check
            self.store.event(run, "check_failed", reason=str(failed))
            return False

    def save(self, run: Run) -> None:
        """Every change goes through here, so herdr's sidebar shows the run's state as it changes."""
        if not run.takes_word:
            run.blocked_at = 0.0
        if not self.holdable(run):
            run.hold_reason = ""  # features/hold.md
        self.store.save(run)
        try:
            where.write(self.store.files(run), run)  # a convenience copy: the state file above is the record
        except STOPS as failed:
            try:
                self.store.event(run, "check_failed", reason=f"where.md: {failed}")
            except STOPS as unlogged:  # the same fault can stop the log, and the save still finishes
                print(f"workshop: where.md: {failed}; and the log: {unlogged}", file=sys.stderr)
        self.show(run)

    def show(self, run: Run, word: str = "") -> None:
        """`word` is what the sidebar says of the run, once what's settled or put aside is known. A save knows only the run's own word."""
        word = word or run.label
        if run.pane:
            spent = 0 if run.landed else total(self.store.events(run))
            self.tools.mark(run.pane, "" if run.landed else f"{word} ${spent:.2f}" if spent else word)
        # An idle agent looks like it wants input, but workshop never reads what's typed there.
        title = "answer on the board: a on Now" if run.stands in ("wait", "stop") and not run.your_turn else "your-review: talk here" if self.reviewable(run) else ""
        for pane in (run.pane, run.step_pane):
            if pane:
                self.tools.title(pane, title)

    def delivered(self, run: Run) -> bool:
        return run.stands == "finished" and bool(run.pr) and not run.landed and not run.on_a_pr

    def holdable(self, run: Run) -> bool:
        """Stopped, or finished with its PR open and not merged."""
        return run.stands in ("stop", "wait") or self.delivered(run) and not run.merged_by

    def reviewable(self, run: Run) -> bool:
        return self.delivered(run) and not run.opened

    def stop_mark(self, key: str) -> str:
        """Which stop a run is at on disk: stops.mark."""
        run = self.store.find(key)
        return mark(run, self.store.events(run))

    def review_ready(self, run: Run) -> bool:
        return self.reviewable(run) or (run.on_a_pr and run.stands == "finished" and not run.landed)

    def _last_report(self, run: Run) -> Path:
        return self._report(run, [s for s in run.pipeline["steps"] if s["kind"] == "agent"][-1])

    def _commit(self, run: Run, work: Path, message: str) -> None:
        if run.proof_laid:
            raise Park(f"The worktree may hold the base's files from the proof, so nothing is committed. {self._how_to_restore(run)}", "broken")
        self._restore_settings(run)
        self._note_commits(run, work, self.tools.commit_all(work, message) or [])

    def _note_commits(self, run: Run, work: Path, held: list[str]) -> None:
        """What the handover says about the branch's files. Noted now, as the board reads the handover and does no git work."""
        self.store.event(run, "committed", rules=self.tools.rule_changes(work, run.base), checks=self.tools.check_changes(work, run.base), held=held, secrets=self.tools.branch_secrets(work, run.base))

    def _note(self, run: Run, name: str, text: str) -> None:
        with (self.store.files(run) / name).open("a", encoding="utf-8") as notes:
            notes.write(f"{text}\n\n")

    def _regrow(self, run: Run) -> None:
        """Someone removed the checkout under the run, so it's made again as it was first made. Not where its branch went too, taking commits nobody pushed."""
        writes = not (run.reviewing or run.preparing or run.operating or run.merged_by) and any(s["kind"] == "agent" and not s.get("read_only") for s in run.pipeline["steps"][: run.step + 1])
        if writes and not self.tools.has_branch(Path(run.repo_path), run.branch):
            raise Park(f"{run.worktree} has gone, and {run.branch} with it, so its commits are lost. Drop the run, or start it again with --restart.", "changed")
        self.store.event(run, "worktree_gone", path=run.worktree)
        self._let_go_of_step(run, keep=False)
        changed = self._changed_unseen(run, run.current)
        if run.pane and not self._shares_pane(run):
            self.tools.close_pane(run.pane)  # its agent works in a folder that's gone
        run.worktree, run.pane = "", ""
        run.proof_laid = False  # the base's files went with the folder
        if run.phase.startswith("proof-"):  # the test runs in a folder that's gone
            if run.command_pid:
                self.tools.stop_command(run.command_pid)
            run.command_pid, run.phase = 0, ""
        if run.phase in ("prompted", "unsent"):  # what its agent did went with the folder, but for its commits
            run.phase = ""
        if changed:
            raise Park(f"{run.current['id']} is read-only but changed files. Its checkout has gone, so look at the commits on {run.branch}.", "rule")

    def _follow(self, run: Run, step: dict[str, Any], rule: dict[str, Any], verdict: str, where: str, also: list[str] | None = None) -> None:
        if "park" in rule:
            raise Park(f"{rule['park']} {where}", route_code(step, verdict))
        if "hand" in rule:  # no agent can do what is left, so it waits on your list
            run.pipeline["steps"].append({"id": f"{step['id']}-by-hand", "stage": step["stage"], "kind": "gate", "report": step["id"], "go": "They hold", "change": "Say what failed", "ask": rule["hand"]})
            run.step, run.phase = len(run.pipeline["steps"]) - 1, ""
            self._tidy(run)
            return
        if "wait" in rule:
            run.loops[step["id"]] = used = run.loops.get(step["id"], 0) + 1
            if used > rule["max"]:
                raise Park(f"{step['id']} still says {verdict} after {rule['max']} tries. {where}", "rounds")
            run.wake_at, run.phase = self.clock() + rule["wait"], ""
            self.store.event(run, "later", step=step["id"], until=run.wake_at)
            self._tidy(run)  # the wait can last until a release to prod
            return
        if "last" in rule:  # this route ends there, and the steps after it don't run
            run.until = run.index_of(rule["last"]) + 1
            if "goto" not in rule:
                run.step, run.phase = run.step + 1, ""
                return
        target = run.index_of(rule["goto"])
        if target <= run.step:  # going on regardless isn't another round
            run.loops[step["id"]] = used = run.loops.get(step["id"], 0) + 1
            if used > rule["max"]:
                self._say_tried(run, step)
                raise Park(f"{step['id']} still says {verdict} after {rule['max']} rounds. {where}", "rounds")
        back = target < run.step  # by place, as a clash fix adds a second `qa`
        run.step, run.phase = target, ""
        run.sent_to(target)
        if back:
            from .features import ladder  # here, as `workshop update` loads no feature file

            ladder.back(run, target, step["id"])
            run.senders = [step["id"], *(also or [])]
            run.hidden_red = []  # a stop before the next proof starts would let a pass take them
            for name, module in features.having("sent_back").items():
                self._feature_hook(run, name, "sent_back", partial(module.sent_back, self, run, step, run.pipeline["steps"][target], verdict))
            no = verdict == "REJECTED"  # a person's or the Principal's, and no check's
            self._take_back(run, self._by() if no else "", rule["goto"], self.answered_by() if no else "check", step["id"], verdict)
            if step["kind"] == "copilot":
                self.store.event(run, "send_back_cause", source="copilot", causes=["other"])
            elif step["id"] == "ai-review":
                self.store.event(run, "send_back_cause", source="ai-review", causes=causes.from_findings(self.store.files(run) / FINDINGS, "ai-review"))
            run.rounds += 1
            run.reworking = [step["id"], rule["goto"], str(run.loops.get(step["id"], 0))]
        # Sent back, the step is told who sent it and where its findings are, unless the rule names its own prompt.
        run.next_prompt, run.sent_back = rule.get("prompt") or ("fix.md" if back else ""), step["id"] if back else ""

    def _draft_pr(self, run: Run) -> None:
        if run.on_a_pr:
            raise Park("This run works on a PR that exists, so it never opens one, whatever its pipeline says.", "broken")
        work = Path(run.worktree)
        work_item, _ = self._work_item(run)
        title, body = f"{work_item.key}: {work_item.title}", ""
        if "pr-text" in [s["id"] for s in run.pipeline["steps"]]:
            title, body, problem = pr_text(self.store.files(run) / PR_TEXT, work_item.key, template_headings(work), self._built(run), self._gaps(run))
            if problem:
                step = run.current
                report = self._fail_step(run, step, problem)
                self._follow(run, step, {"goto": "pr-text", "max": 1, "prompt": "fix-pr-text.md"}, "FAILED", f"See {report}.")
                return
        try:
            self._commit(run, work, title)
        except CommitRefused as refused:
            if "build" not in [s["id"] for s in run.pipeline["steps"]]:
                raise
            # A check in the repo's commit hooks is the builder's to fix, like a failed qa.
            step = run.current
            report = self._fail_step(run, step, str(refused))
            self._follow(run, step, {"goto": "build", "max": 2, "prompt": "fix-commit.md"}, "FAILED", f"See {report}.")
            return
        if run.below:  # the work is committed now, so the branch can move before its PR names a base
            self.restack(run)
            if run.stands != "working" or run.current["id"] == "restack":
                return
        if self.tools.ahead(work, run.base) == 0:
            raise Park("The agents changed nothing, so there is no PR to open.", "failed")
        self._push(run, work)
        if run.base_tip and not run.resolving:  # the builder has had the branch since, so `ci` looks afresh
            self._drop_clash_fix(run)
            run.clash_head = ""
        run.pr = self.tools.find_pr(work, run.branch)
        from .features import protected_edit, second_check  # here, as `workshop update` loads no feature file

        if run.pr and body:  # a round after rework rewrites the text too
            self.tools.edit_pr(work, run.pr, title, second_check.with_notes(self, run, protected_edit.with_files(self, run, body)))
        elif run.pr:
            protected_edit.list_files(self, run)
        else:
            reports = [self._report(run, s) for s in run.pipeline["steps"] if s.get("publish") == "pr"]
            body = body or (reports[0].read_text(encoding="utf-8") if reports and reports[0].exists() else f"Delivers {work_item.key}.")
            run.pr = self.tools.create_pr(work, run.branch, run.base, title, second_check.with_notes(self, run, protected_edit.with_files(self, run, body)))
        if run.pr != run.counted_pr:  # a round of rework keeps its PR, a closed one is replaced by a new one
            self._count_outside_plan(run, work)
            for name, module in features.having("pr_opened").items():
                self._feature_hook(run, name, "pr_opened", partial(module.pr_opened, self, run, work))
            run.counted_pr = run.pr
        self.store.event(run, "step", step=run.current["id"], state="done", pr=run.pr)
        run.step, run.phase = run.step + 1, ""

    def _count_outside_plan(self, run: Run, work: Path) -> None:
        """For a split's part, how many files its PR changes beyond the ones its design talk gave it. Only a measure, so a failure never stops the PR."""
        try:
            if (owned := workstreams.planned(self.store, run.repo, run.key)) is None:
                return
            outside = outside_plan([path for path, _, _ in self.tools.changed_lines(work, run.base)], owned)
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=f"files outside the plan: {failed}")
            return
        self.store.event(run, "files_outside_plan", outside=outside)

    def _push(self, run: Run, work: Path) -> None:
        """A round of rework may move the branch onto its base to clear a conflict. Workshop then replaces the branch, only while it's workshop's own and holds a push of workshop's or of an agent here."""
        self._park_look_alikes(run)
        self._park_off_branch(run, work)
        tip = self.tools.remote_tip(work, run.branch) if self._owned(run) else ""  # an agent can push before there's a PR
        if self._overwrites(run, work, tip):
            self._park_lost(run, work, tip)
            self.tools.force_push(work, run.branch, tip)
        else:
            self.tools.push(work, run.branch)
        run.pushed = self.tools.head(work)

    def _park_off_branch(self, run: Run, work: Path) -> None:
        if (on := self.tools.current_branch(work)) and on != run.branch:
            raise Park(f"The worktree is on {on}, not {run.branch}, so a push would leave out the commits on {on}. Move {run.branch} to that work, check it out, then retry.", "changed")

    def _park_lost(self, run: Run, work: Path, tip: str) -> None:
        """The last look before each force push over `tip`: it stops where the branch lacks a change of someone else."""
        known = [run.below_head, *(tracking_ref(base) for base in (run.base, self._root_base(run)))]
        if not tip:
            return
        # An agent may have pushed before a move, so origin can hold old commits of the layers it sat on.
        on_branch = [r for r in self.store.all() if (r.repo, r.branch) == (run.repo, run.branch)]
        sat = [*known, *(r.below_head for r in on_branch), *(e[k] for r in on_branch for e in self.store.events(r) if e["type"] == "restacked" for k in ("was", "now") if e.get(k))]
        if not run.held_theirs:
            if not any(r.held_theirs for r in on_branch) and not self.tools.made_elsewhere(work, run.branch, tip, sat):
                return
            run.held_theirs = True
            self.save(run)
        if self.tools.lost_work(work, run.branch, tip, known) and (lost := self.tools.lost_work(work, run.branch, tip, sat)):
            named = ", ".join(f"{one.commit} by `{safe_name(one.author)[:40]}`" for one in lost)
            back = " && ".join(one.back for one in lost)
            raise Park(f"{PUSHED_OVER} {run.branch}, and a push from here would drop work that isn't clearly this run's: {named}. Nothing was pushed. Run {back} in {work}, then retry. A run that hasn't stopped tries again by itself. To leave that work out, push the branch by hand.", "changed")

    def _overwrites(self, run: Run, work: Path, tip: str) -> bool:
        """Whether a push from here drops `tip`, the commit on origin. It stops where someone else pushed that."""
        if not tip:
            return False
        if self.tools.contains(work, tip):
            run.origin_held = tip  # kept, as a rebase rewrites the commits you merged: docs/reference/safety.md
            return False
        if tip not in (run.pushed, run.origin_held) and not self.tools.made_here(work, tip):
            raise Park(f"{PUSHED_OVER} {run.branch}, so workshop won't replace it. Look before going on.", "changed")
        return True

    def _owned(self, run: Run) -> bool:
        return not run.on_a_pr or run.branch.startswith("workshop/")

    def _finish(self, run: Run) -> None:
        if run.independent:
            self._finish_independent(run)
            return
        if run.pr and run.pipeline["steps"][-1]["id"] == "restack" and not run.reworked:  # a rework round is handed over as any other
            run.stands, run.turn_at = "finished", self.clock()  # delivered before, so it goes back to waiting on its PR
            self.save(run)
            try:
                if not run.on_a_pr:
                    self._keep_lead(run)  # the restack agent's settings are still in the file
                self._lock_protected(run, False)
            except STOPS as failed:
                self.store.event(run, "check_failed", reason=str(failed))
            return
        if run.merged_by and run.pipeline["steps"][-1]["id"].startswith("after-merge"):
            run.stands = "finished"  # the next tick follows the PR on to prod, as before the checks
            self.save(run)
            return
        if run.deployed:
            self._landed(run)
            return
        if run.preparing:
            left_as = run.landed_as or next((s["label"] for s in reversed(run.pipeline["steps"][: run.step]) if "label" in s), "prepared")
            self.store.event(run, "prepared", **run.conclude(left_as))
            self.save(run)
            said = {"queued": "It's in the queue.", "designed": "It's designed, and out of the queue. Q on its card on the Backlog queues it."}.get(run.landed_as, "It's on the work item. p on the Backlog with its number starts the next stage.")
            self.tools.notify(f"Workshop: {run.key} {run.landed}", run.unqueued or said)
            self._tidy(run)
            return
        if run.fixing:
            run.stands, run.landed = "finished", "green"  # its PR is still open, so it has no outcome yet
            self.store.event(run, "green")
            self.save(run)
            left = self._count_unpushed(run)
            self.save(run)
            self.tools.notify(f"Workshop: {run.key} green", f"{run.pr} passes its checks. {left}".strip())
            self._release(run)
            return
        if run.sweeping:
            self.store.event(run, "swept", **run.conclude("swept"))
            self.save(run)
            if run.left_alone:
                self._notify(run, f"left {len(run.left_alone)} alone", " ".join(run.left_alone))
            self._tidy(run)
            return
        if run.analysing:
            if not self._post_report(run):
                self.save(run)
                return
            self.store.event(run, "finished", pr="", pipeline="analysis", **run.conclude("done"))
            self.save(run)
            self.tools.notify(f"Workshop: {run.key} done", "The report is on the work item.")
            self._tidy(run)
            return
        if not run.on_a_pr:
            self._guard_hooks(run)  # before anything is posted, as the Operator starts here
        elif run.replying and run.worktree:
            self._push_reply(run, Path(run.worktree))
        elif run.reviewing and run.worktree:
            try:
                self._note_commits(run, Path(run.worktree), [])  # it's someone's PR: you read the handover first
            except STOPS as failed:
                self.store.event(run, "check_failed", reason=str(failed))
        if run.replying:
            run.left_drafts = run.holds_drafts  # now, as any agent can empty the file later
        verdict = self._shadow(run, "handover") if not run.on_a_pr else ""  # before the post, as the handover shows its percentile
        self._post(run, "\n\n".join(part for part in (f"Draft PR ready: {run.pr}", self.handover(run), summary(self.store.events(run))) if part))
        self.source_for(run).finish(run.key)
        run.stands, run.self_reviewed = "finished", False
        left = self._count_unpushed(run)
        auto = self._auto_approves(run, verdict)
        run.handed_at = 0.0 if run.on_a_pr else self.clock()
        head = fork = ""
        if not run.on_a_pr:
            try:
                head, fork = self.tools.head(Path(run.worktree)), self.tools.fork_point(Path(run.worktree), run.base)
            except STOPS as failed:
                self.store.event(run, "check_failed", reason=f"handover commit: {failed}")
        elif run.reviewing:
            try:
                run.reviewed = self.tools.head(Path(run.worktree))
            except STOPS as failed:
                run.posted = ""  # you posted the round before this draft: docs/reference/run-files.md
                self.store.event(run, "check_failed", reason=f"reviewed commit: {failed}")
        self.store.event(run, "finished", pr=run.pr, head=head, fork=fork, pipeline=run.pipeline.get("name", ""), **run.conclude())
        self._maybe_quarantine(run)
        self.save(run)
        try:
            self._lock_protected(run, False)  # here, as a review or reply has no lead to brief, and neither has a draft marked ready for you
        except STOPS as failed:
            self.store.event(run, "check_failed", reason=str(failed))
        if auto and self._auto_ready(run, auto):
            return
        try:
            self.review(run, run.on_a_pr or bool(run.loops.get("rework#")))
            if not run.on_a_pr:
                self._brief_lead(run)
            self._notify(run, "ready", f"{run.pr} It's open in hunk: g on the board goes there, and prefix+shift+u there {'posts' if run.on_a_pr else 'finishes'} it. {left}".strip())
        except (Park, *STOPS) as failed:  # the PR is delivered either way, and g tries again
            self.store.event(run, "review_failed", reason=str(failed))
            why = f"{failed} " if isinstance(failed, Shadowed) else ""
            self._notify(run, "ready", f"{run.pr} hunk didn't open: {why}g on the board tries again. {left}".strip())

    def _report_gate(self, run: Run) -> None:
        """Your go on an analysis report: the work item hears only that it waits, and the board shows the summary and the places it proposes."""
        report = self.store.files(run) / "report.md"
        text = report.read_text(encoding="utf-8") if report.exists() else ""
        work_item = self._work_item(run)[0].url
        places = "\n".join(f"- {place}" for place in proposed_places(text)) or "- the work item alone"
        self._wait(run, f"The report needs your go: {report}" + (f"\nWork item: {work_item}" if work_item else ""), "gate")
        run.reason += f"\n\n{short_summary(text)}\n\nWhere it goes:\n{places}\n\nApprove posts it there. To post it elsewhere, type `places:` then the places, split by `;`. Anything else you type sends it back to write-up."

    def _post_report(self, run: Run) -> bool:
        """An analysis run's report on its work item: the summary as a comment, the whole report attached on Jira and folded under it elsewhere. Then the work item is done. False where it waits for the Principal to publish first."""
        report = self.store.files(run) / "report.md"
        if not report.exists():
            raise Park(f"{report} is missing, so there is nothing to post. Retry the last step to write it.", "report")
        text = for_readers(self._scrub(run, report.read_text(encoding="utf-8")))
        summary = short_summary(text)
        links, missed = self._publish(run, text)
        if left := for_lead(unposted(self.store.files(run)), self.publishers):
            page, command = self.store.files(run) / PAGE / "index.html", f'workshop published {run.repo}/{run.key} {name_of(left[0])} "<link>"'
            self._wait(run, f"Publish `{left[0]}` from the Principal?\nOn your go, the Principal publishes {page} and the files beside it as a private artifact.\nIt then runs `{command}`, and the run goes on. If you drop the run, the work item never gets the report.", "gate")
            return False
        posted = "".join(f"\n- {found['place']}: {found['link']}" for found in links) + "".join(f"\n- {place}: not posted, as no publisher is called {place.partition(':')[0].strip()}" for place in missed)
        summary += f"\n\nPosted to:{posted}" if posted else ""
        source, work_item = owner(self.source_for(run), run.key)
        if attach := getattr(source, "attach", None):  # Jira's, as a comment there can't fold text away
            try:
                attach(work_item, report.name, text)
            except STOPS as failed:
                raise Park(f"Attaching {report.name} to {run.key} failed: {failed}. Retry posts it again.", "broken") from failed
            body = f"{summary}\n\nThe whole report is in the attachment {report.name}."
        else:
            folded = text if len(text) <= REPORT_ROOM else f"{text[:REPORT_ROOM]}\n\n_Cut short here: the whole report is {report}._"
            body = f"{summary}\n\n<details>\n<summary>The whole report</summary>\n\n{folded.strip()}\n\n</details>"
        self._post(run, body)
        self._move(run, "done")
        self.source_for(run).finish(run.key)
        return True

    def _publish(self, run: Run, text: str) -> tuple[list[dict[str, str]], list[str]]:
        """Each place you confirmed, through the publisher it names, as `<publisher>: <where>`. links.json keeps what went, so a retry posts only the rest. A place for the Principal is left for it."""
        files = self.store.files(run)
        report = files / "published.md"  # the report as readers get it
        report.write_text(text, encoding="utf-8")
        missed = []
        for place in unposted(files):
            name, where = name_of(place), place.partition(":")[2]
            if (publisher := self.publishers.get(name)) is None:
                missed.append(place)
                continue
            if "lead" in publisher:
                continue
            try:
                link = publish(self.tools, publisher, report, where.strip(), lambda reply: self.store.event(run, "spent", step="publish", **{k: v for k, v in reply.items() if k != "result"}), {"repo": run.repo, "ticket": run.key, "step": "publish"})
            except STOPS as failed:
                raise Park(f"Publishing to {place} failed: {failed}. Retry tries it again, and what went out stays out.", "broken") from failed
            add_link(files, place, link)
            self.store.event(run, "published", place=place, publisher=name, link=link)
        return links_of(files), missed

    def _wait_for_github(self, run: Run, limit: Limited) -> None:
        """The run stays `working` in its phase, and holds its slot."""
        run.github_until = max(limit.until, self.clock())
        run.hold_back(f"GitHub's hourly limit holds it, until {datetime.fromtimestamp(run.github_until):%H:%M} at the latest.", "github")
        self.store.event(run, "limit", reason=run.held, reason_code=run.reason_code)

    def _end_github_wait(self, run: Run) -> None:
        """Ends the whole wait, as each way off a step must. A stop keeps the owed ci command: features/github_limit.md."""
        if run.held or run.github_until:  # or `status` would give the wait over why it stopped
            run.github_until = 0.0
            run.hold_back("")
            self.store.event(run, "limit", reason="", reason_code="")
        run.head_owed, run.ci_owed = "", False

    def _park(self, run: Run, reason: str, code: str, yours: bool = False) -> None:
        checked(code)  # before anything changes
        # Reported once: a held run waits for a person, it never retries by itself.
        self._end_wait(run)
        owed = run.ci_owed
        self._end_github_wait(run)
        run.ci_owed = owed  # its push is out, so your retry still runs it: features/github_limit.md
        run.stands, run.reason, run.deadline_from, run.stalled, run.your_turn = "stop", reason, 0.0, False, False
        run.restarted = []  # so your retry is never taken for the rule's: docs/reference/operator.md
        run.stopped_by(code)
        run.stopped_at = self.clock()
        run.said_outside = self._outward(run)
        self.store.event(run, "stop", reason=spoken(run.said_outside) or reason, reason_code=code, round_cap=is_cap(reason, code), yours=yours)  # a rule can hold the command it denied
        self._tell(run, f"Workshop stopped: {spoken(run.said_outside) or reason}")
        self._block(run)
        self._maybe_quarantine(run)

    def _wait(self, run: Run, reason: str, code: str) -> None:
        run.stopped_by(code)
        run.stands, run.reason, run.deadline_from, run.stopped_at = "wait", reason, 0.0, self.clock()
        run.said_outside = self._outward(run)
        self.store.event(run, "wait", reason=spoken(run.said_outside) or reason, reason_code=code)
        asks = [item["Ask"] for item in decisions(reason)[1] if "Ask" in item]  # the brief is for the card, and the work item keeps the record
        self._tell(run, spoken(run.said_outside) or ("Workshop needs a decision: " + " ".join(asks) if asks else f"Workshop is waiting: {reason}"))

    def ask_again(self, run: Run, brief: str, code: str) -> None:
        """A question workshop puts itself, such as after a refused merge. It waits as an agent's does, and the agent isn't resumed."""
        self._ask_file(run).write_text(f"{brief}\n", encoding="utf-8")
        self._wait(run, brief, code)
        self.save(run)

    def _block(self, run: Run) -> None:
        run.blocked_at = self.clock()
        self._move(run, "blocked")

    def _notify(self, run: Run, what: str, text: str) -> None:
        self.store.write(FOCUS, {"ref": [run.repo, run.key], "at": self.clock()})
        self.tools.notify(f"Workshop: {run.key} {what}", self._scrub(run, text))

    def _tell(self, run: Run, text: str) -> None:
        self._notify(run, "needs you", text)
        self._post(run, self._for_builder(run, text))

    def _for_builder(self, run: Run, text: str) -> str:
        # Here, so no stop or question has to know about hidden tests. `run.reason` stays whole, as other code reads it.
        return hidden.withhold(self.store.files(run) / hidden.FOLDER, text, run.hidden_entries)

    def _post(self, run: Run, text: str) -> None:
        self._send(run, "comment", self.mark + text)

    def _move(self, run: Run, move: str) -> None:
        if move == run.moved:
            return
        # The latest move asked for: pending.json says whether it has landed. A failure here never stops a run.
        run.moved = move
        self._send(run, "move", move)
