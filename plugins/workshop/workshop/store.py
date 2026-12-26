"""Everything a run knows lives in one JSON file, so any process can pick it up."""

import contextlib
import json
import os
import re
import sys
import tempfile
from dataclasses import InitVar, asdict, dataclass, field, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Iterator

from . import saved_names
from .events import STOPS, check, logged_as
from .pipeline import move_old_steps, moves_branch, read_together
from .reason_codes import ON_HOLD, UNKNOWN, checked, listed
from .review import read_agent_file
from .shell import ToolError

FORMAT = 2  # when to raise it: docs/reference/run-files.md
ACTIVE = ("working", "stop")
SNAPSHOT = "board.json"  # what was last seen on the backlog and PRs
SIZING = "sizes.json"  # the size suggested for each work item you asked to prepare, until it's used
FOCUS = "focus.json"  # what the last notification was about, so the board opens on it
HERDR = "herdr.json"  # why herdr gave no answer in the last tick that asked, empty when it did
LABELS = "priority.json"  # what each work item last answered, and when it was asked, until its run lands
ENDINGS = {  # by `landed`, the outcome and what it says in plain words
    "merged": ("merged", "Its PR merged."),
    "closed": ("dropped", "Its PR closed without a merge."),
    "reviewed": ("reviewed", "Its reviewer gave a verdict."),
    "swept": ("swept", "The sweep ended."),
    "done": ("analysed", "Its report is on the work item."),
}


@dataclass
class Run:
    repo: str
    key: str
    repo_path: str
    base: str
    pipeline: dict[str, Any]  # copied in, so editing the file can't change a run in flight
    commands: dict[str, Any] = field(default_factory=dict)  # the repo's, by step id, and preflight and touched
    step: int = 0
    phase: str = ""  # "" before a step starts, "prompted" while an agent or command works on it, "unsent" where a read-only step's prompt failed to go
    state: str = "working"  # working, held or finished
    stands: InitVar[str] = ""  # `state` and `held_as` in one word, as the property of this name has them
    held_as: str = ""  # what stopped it: `wait` for a person, as planned, or `stop`
    reason: str = ""
    held: str = ""  # why the throttle is keeping the next step back
    hold_reason: str = ""  # why `workshop hold` keeps the tick off this run
    reason_code: str = ""  # one word for why it's stopped or held, else empty: docs/reference/run-files.md
    code_before_hold: str = ""  # the code `workshop hold` set aside, which `hold off` gives back
    cleared: bool = False  # `workshop drop` took this finished talk off `status`, and its files stay
    merge_after: str = ""  # an order you set: its PR merges only once this is true
    worktree: str = ""
    branch: str = ""
    pane: str = ""
    agent: str = ""
    agent_kind: str = ""  # the token the run's agent started with, "read" or "build", or "stale" once the local settings hold another's. "" with no read-only key
    talk_pane: str = ""  # a talk in the worktree, which a resume would give the local settings' token
    step_pane: str = ""
    step_agent: str = ""
    command_pid: int = 0
    preflighting: bool = False  # the command running is preflight, which goes before qa
    qa_tree: str = ""  # the worktree as it was before qa, which has to leave it that way
    qa_failed_tree: str = ""  # the files qa last failed on, as a fix that changes none would fail the same way
    started_at: float = 0.0
    launched_at: float = 0.0  # when an agent started that no spent line has counted yet, so its first turn is told from a resumed one's
    baseline: list[str] = field(default_factory=list)
    read_head: str = ""  # the commit a read-only step started on, as a commit of its own leaves the status as it was
    unchecked: str = ""  # the commit an agent started on, until what it committed since is checked for secrets
    unvetted: str = ""  # the step whose agent started, until the looks for secrets and the diff rules let it go on, so its branch stays put
    hooks_pending: list[str] = field(default_factory=list)  # fingerprints of the untrusted hooks the run last held on
    hooks_changed: bool = False  # they differ from what an earlier stop had, which each stop says until you accept them or they go
    edit_shown: dict[str, Any] = field(default_factory=dict)  # all that a yes to a diff to a protected file covers, as `_record` in features/protected_edit.py gives it
    edit_digest: str = ""  # the SHA-256 of `edit_shown`, while it waits for your yes
    edit_told: str = ""  # what became of the last such diff, which each prompt says until the step's agent is done
    edit_write: bool = False  # you said yes to that diff, and the write may have been cut off
    edit_rounds: int = 2  # how often a step's bad diff goes back to its agent, from the rounds of its profile cell
    rules_from: list[Any] = field(default_factory=list)  # the worktree, the time, the step and the commit as it began, for the diff rules
    rules_hit: dict[str, bool] = field(default_factory=dict)  # what a diff rule matched, and whether you accepted it
    hooks_accepted: list[str] = field(default_factory=list)  # those you retried as they were, so they no longer stop it
    next_prompt: str = ""
    work_item_changed: bool = False  # `work-item.md` changed, by a sibling's merge or a move onto its base, which the next prompt says
    sent_back: str = ""  # the step that sent the work back, so the next prompt can point at its findings
    together: bool = False  # `security` reads before `ai-review` sends anything back. False for a run begun before that
    reads: dict[str, list[str]] = field(default_factory=dict)  # by reviewer's step id, the [tree, verdict] of its last read, until the findings go back
    senders: list[str] = field(default_factory=list)  # the steps the last send-back came from, the one in `sent_back` first
    heed_note: bool = False  # you sent the work back to a step you chose, so prompts point at your note until an agent's step passes
    sent_back_by: str = ""  # who sent the work back last, set in `_take_back` alone: features/note.md
    loops: dict[str, int] = field(default_factory=dict)
    arms: dict[str, dict[str, Any]] = field(default_factory=dict)  # by step id, the arm, model and share of its trial
    model_refused: dict[str, str] = field(default_factory=dict)  # by step id, Claude Code's words where it can't use the trial model
    panel: dict[str, Any] = field(default_factory=dict)  # the extra reviewers of a high-risk change: features/panel.md
    off_trial: dict[str, int] = field(default_factory=dict)  # by step id, the rounds on the trial prompt before the run left for good
    last: list[str] = field(default_factory=list)  # the [step, verdict] that last finished, for where.md, so a save needn't read the log
    ran: list[str] = field(default_factory=list)  # the steps that have ended at least once, for where.md
    reworking: list[str] = field(default_factory=list)  # the [sender, step, round] of a send-back, until that step ends, for where.md
    denied_step: dict[str, list[str]] = field(default_factory=dict)  # by step id, the program and rule of each call denied it. Never the command
    tidied_from: str = ""  # the worktree it had, as its transcripts are still found by that path
    said_outside: str = ""  # what the last stop sent in place of the reason, after a denial
    denied_seen: list[str] = field(default_factory=list)  # ids of the denied calls already logged, so none is logged twice
    pr: str = ""
    blocked_at: float = 0.0  # set while a comment on the work item can unblock it
    stopped_at: float = 0.0  # when it last stopped for the person
    left_out: list[dict[str, str]] = field(default_factory=list)  # each shared path that held nothing: the other run, and why
    landed: str = ""  # what became of the PR
    outcome: str = ""  # how the run ended, or empty until it has. Set by `conclude`, or `fill_outcome` for an older file: docs/reference/run-files.md
    outcome_text: str = ""  # the same in plain words
    moved: str = ""  # where the work item last moved to
    opened: bool = False  # the PR has left draft
    reviewing: bool = False  # someone's PR under review, not a delivery, so workshop only reads it
    replying: bool = False  # comments on your own PR: replies wait for your go, and so do fixes unless it's a draft
    replied: bool = False  # those went out
    posted: str = ""  # the commit whose review went out
    landed_as: str = ""  # where the queue talk left its work item, if it moved it
    unqueued: str = ""  # the notice where its `QUEUE:` line was refused
    until: int = 0  # the step to stop before, for a run that does one stage of its pipeline
    sent: int = 0  # how many replies have, should a send stop halfway
    reviewed: str = ""  # what the last review looked at, a commit on a PR, otherwise a snapshot
    checking: str = ""  # the snapshot this review is looking at
    packs: dict[str, str] = field(default_factory=dict)  # each review pack's hash by file name, as an agent can write to the run's folder
    seen_by: dict[str, str] = field(default_factory=dict)  # by step id, the snapshot that step last looked at, so a reviewer's next round starts from its own
    passed: dict[str, list[str]] = field(default_factory=dict)  # by step id, the [tree, head] it last returned PASS on, or READY for a step that can only say READY
    seen: str = ""  # the snapshot the running read-only step was prompted on
    begun: float = 0.0
    claimed: bool = False  # others can see this review is yours
    noticed: list[str] = field(default_factory=list)  # what others did on the PR, once told
    preparing: bool = False  # a talk about a work item, so it delivers nothing and writes only on your go
    your_turn: bool = False  # an interactive step's agent is waiting for you, as planned
    turn_at: float = 0.0  # when that turn began, or a restack handed a draft back
    on_data: bool = False  # its release steps or after-merge checks wait on data, so it waits with people until you answer
    told: str = ""  # the interactive step you've been told about
    environments: dict[str, str] = field(default_factory=dict)  # the repo's, branch to environment, if it names its own
    deployed: str = ""  # the furthest environment its PR has reached
    merged_by: str = ""  # who merged its PR, logged once
    prod_checked: float = 0.0  # when workshop last looked for its merge in prod
    wake_at: float = 0.0  # a step that said LATER runs again from then
    queued_at: float = 0.0  # when you answered with every slot full: the run takes no slot until a tick resumes it
    queued_prompt: str = ""  # what its agent is told when it resumes
    queued_question: str = ""  # what that answer settles, as new words sent before then settle it too
    stalled: bool = False  # a working agent with no new commit for stall_minutes
    stall_head: str = ""  # the commit the stall clock last saw
    stall_since: float = 0.0  # when that commit was first seen
    open_checked: int = -1  # the step the work item was last asked about, so a step held back asks its source once
    sweeping: str = ""  # which scheduled look at the repo this is
    fixing: bool = False  # your PR's failing CI, which it fixes and watches until it passes
    began_level: bool = False  # a reply's checkout was clean and at GitHub's head when it began, so its fixes may go out early
    push_waits: str = ""  # why a reply's fixes weren't pushed when it ended
    left_drafts: bool = False  # a reply run ended with an answer or PR text for your go, held here as an agent can write in the run folder
    left_unpushed: int = 0  # commits a reply or conflict run ended with that weren't on origin, or -1 where git couldn't count them
    kept_branch: str = ""  # why a drop left the branch
    resolving: bool = False  # a fix for your PR's conflict with its base, rather than for its CI
    base_tip: str = ""  # the base's commit when a conflict fix started, which has to be merged in before anything is pushed
    clashes: int = 0  # conflicts with the base that `ci` started a fix for, and conflicts in a restack that an agent was given
    restack_clashes: int = 0  # the restacks among `clashes`, which the limit on fixes at `ci` leaves out
    clash_head: str = ""  # the branch's head when the last of those started
    fix_read: bool = False  # both reviewers have read this conflict fix, so the run skips its steps
    below: str = ""  # the work item whose open PR this branch sits on, until that PR merges
    below_head: str = ""  # the commit of that PR this branch last moved onto
    counted_pr: str = ""  # the PR whose files outside the plan were counted, so a stop between finding a PR and counting it can't skip it
    pushed: str = ""  # the head workshop last pushed, so it only ever replaces its own push
    origin_held: str = ""  # the last commit on origin it saw the checkout hold, which a push may replace too
    held_theirs: bool = False  # a check before a force push saw a commit made elsewhere on its branch. Each run on that branch goes by it. Never cleared, as git's log forgets: docs/reference/safety.md
    start: str = ""  # the commit its checkout held when it began, which a go on its PR must have seen
    your_reviewed: bool = False  # your look at this handover is counted
    handed_at: float = 0.0  # when a draft came to you: your talk with its agent runs outside any step, so it's costed when the draft leaves you
    reworked: bool = False  # a rework round is building, and the your-review agent hasn't heard how it ended
    decided: dict[str, str] = field(default_factory=dict)  # your answer to each proposal: do, skip or guide
    revised: bool = False  # the agent has acted on your guidance
    applied: list[int] = field(default_factory=list)  # proposals done, should a failure stop it halfway
    cell: str = ""  # the profile cell it was sized into, for telemetry tags
    tag_cell: str = ""  # on a run from a PR, the size and risk of its work item. Only its telemetry tags read it
    rounds: int = 0  # times the work went back, which a person stepping in does not clear
    ladder: list[str] = field(default_factory=list)  # the rungs a build climbs as it comes back: features/ladder.md
    rungs: dict[str, dict[str, Any]] = field(default_factory=dict)  # by build step id, where it is on that ladder: features/ladder.py
    cell_usd: float = 0.0  # the budget its profile cell gives it, where the repo and config set none
    wants_review: bool = False  # a delivery whose cell asks for a second AI review
    reviewed_by: str = ""  # the key of that review run, once it has started
    review_head: str = ""  # the PR's head when that review started, so each head gets one
    of_reply: bool = False  # that review is for a head a reply run pushed, past the one the cell asks for
    independent: bool = False  # a second AI review of a delivery's draft PR, which reads the work item and the diff alone
    risk: str = ""  # a delivery's risk as it started, where the repo sets `second_check`, or that of the delivery an analysis took over from
    check_of: str = ""  # a second check: the key of the run whose commit it reads
    judged_at: int = 0  # the change time, in ns, of a second AI review's report as its verdict was taken
    folder_ino: int = 0  # the inode of the run folder, as an agent was last given a step
    check_due: bool = False  # a merge found its PR needs a second check, which its start didn't show
    check_tried: str = ""  # the commit its last second check started on, so each gets one
    offered: bool = False  # its clean verdict was put to you as a merge offer
    found_late: bool = False  # a second AI review whose findings are on a card, as its PR merged before anything could act on them
    handed: bool = False  # its blocking finding went to a reply run
    own_rework: str = ""  # why a reply run built its rework with no yes, which `explain` says
    review_findings: str = ""  # on a reply run, the whole text of each finding of the review it answers, as that review's own report is written over
    over_budget: bool = False  # stopped for what it has spent, until you answer
    budget_from: float = 0.0  # what it had spent when you last let it carry on
    budget_told: bool = False  # you've had this allowance's 80% notice
    budget_spent_told: bool = False  # you've had this allowance's 100% notice, where the budget only warns
    resumes_at: float = 0.0  # set while a step the usage limit cut off waits for the reset
    limit_cut: dict[str, Any] = field(default_factory=dict)  # that cut-off: its window and figure, to tell an early reset by. `wake` and `replace` mark a restart it owes
    signed: str = ""  # the sign-off last commented on the work item, so it isn't commented twice
    github_until: float = 0.0  # set while a step waits for GitHub's hourly limit: features/github_limit.md
    unlinked: str = ""  # a part of a split whose issue exists and whose links aren't made yet
    head_owed: str = ""  # the PR's head at a retry the limit held, until it's carried out
    ci_owed: bool = False  # a push is out and its ci command waits for that limit
    cut_step: str = ""  # the step that has had its one retry after a cut-off
    adr_note: str = ""  # what the builder is told once workshop has committed the agreed glossary and ADRs, which it does once
    pane_mark: str = ""  # a fingerprint of the agent's pane and branch head, last read while herdr said it was working
    moved_at: float = 0.0  # when that fingerprint last changed, or the agent was last told to carry on
    agent_seen: str = ""  # the status herdr last gave the step's agent
    seen_since: float = 0.0  # when it first gave it, or a blocked pane last moved
    deadline_from: float = 0.0  # when the step was first prompted, less any usage limit's wait and any wait in line. Twice its time limit after, it stops
    line_seen: float = 0.0  # the time up to which its waits in line for a full suite are taken off that deadline
    soft_spent: float = 0.0  # seconds its agent has worked on the step, which the soft limit counts
    soft_seen: float = 0.0  # when the last look found its agent working on the step, or 0
    soft_told: bool = False  # its agent has been told it passed the soft limit
    send_backs: dict[str, int] = field(default_factory=dict)  # by sending step, its send-backs in this attempt, which a retry keeps
    note: dict[str, Any] = field(default_factory=dict)  # the design note the builder owes: features/design_note.md
    noted: dict[str, Any] = field(default_factory=dict)  # the latest design note written, for `explain`
    big_diff: dict[str, Any] = field(default_factory=dict)  # what the last build counted over the size target: features/big_diff.md
    guidance: list[dict[str, Any]] = field(default_factory=list)  # each note you left while it ran, and who has read it: features/note.md
    old_reports: list[int] = field(default_factory=list)  # the write times of files set aside at a restart
    premises: dict[str, list[dict[str, str]]] = field(default_factory=dict)  # by fixing step, each finished fix not yet passed: the step that sent it and what it believed was wrong
    diagnosis: dict[str, str] = field(default_factory=dict)  # by fixing step, its one forced diagnostic: asked, then passed
    premise_base: list[str] = field(default_factory=list)  # the [head, tree] a diagnostic started on, which it mustn't change
    premise_round: list[str] = field(default_factory=list)  # the [prompt, sender] of the fix that diagnostic holds back, so it's asked again however the step restarts
    ruled: dict[str, int] = field(default_factory=dict)  # tries each retry rule has had, by step id and rule
    restarted: list[str] = field(default_factory=list)  # the [step, rule, stop] of a rule's restart, until its step has started again
    prompted_with: list[str] = field(default_factory=list)  # the last agent prompt's own prompt name, sender and earlier report, for a rule's restart
    watch_until: float = 0.0  # CI is watched at least until then, once a rule gave it longer
    stale_head: str = ""  # the commit pushed, while GitHub still gives an older head of the PR
    scanned: str = ""  # what the scanners found this round, held here as an agent can write in the run folder
    rerun_red: str = ""  # the head whose failed Actions checks the ci step is to rerun, as an agent asked
    reran: dict[str, list[str]] = field(default_factory=dict)  # by head, the checks workshop's rules have rerun on it
    refused: dict[str, dict[str, str]] = field(default_factory=dict)  # by head, each check whose rerun was refused, and why
    left_red: dict[str, list[str]] = field(default_factory=dict)  # by the head `ci` passed on with failed checks, a line for each
    left_alone: list[str] = field(default_factory=list)  # proposals you approved that weren't done, and why. A later failure overwrites reason
    agreed: list[str] = field(default_factory=list)  # the standing decisions you've said yes to, added or removed, which are all a sweep may write
    bug: bool = False  # the tracker or the task list says so, and it stays so, so the builder can't call its bug a task
    files_planned: list[str] = field(default_factory=list)  # the `FILES:` line of the last tasks report, which replaces a design talk's list once the plan stands
    plan_clash: dict[str, Any] = field(default_factory=dict)  # the plans its planner was shown, and each clash with one, open or settled: features/plan_clash.md
    files_at: float = 0.0  # when its first tasks step ended, which orders two runs that wait on a file they share
    files_due: bool = False  # its tasks step ended with no talk list, and it has yet to pass its check of shared files
    replan: bool = False  # restarted or rethought, and its tasks step has yet to end
    waits_on: str = ""  # the run a file hold waits for, read through `on_hold`
    held_since: float = 0.0  # when this file hold began, kept while the run it waits on changes
    files_passed: list[str] = field(default_factory=list)  # the runs a `override` let this plan go ahead of
    waived: list[str] = field(default_factory=list)  # the runs a `override` let this one go ahead of
    underway: int = -1  # the step that has started, which a priority run never stops
    no_visible_part: bool = False  # the task list says `Visible in the app: no`, so the evidence step may show nothing
    proof_tree: str = ""  # the worktree's files as the proof found them
    proof_base: str = ""  # the base's files with the regression test laid over them
    proof_test: str = ""  # the test both runs are of, so a report rewritten between them can't swap it
    proof_laid: bool = False  # the worktree may hold proof_base, so nothing else may read or commit it until it's put back
    hidden_entries: list[dict[str, Any]] = field(default_factory=list)  # the hidden tests' manifest as the proof began, so a change between its runs can't swap one
    hidden_laid: list[str] = field(default_factory=list)  # every file a proof has copied a hidden test to, so it never writes over anyone else's
    hidden_notes: list[str] = field(default_factory=list)  # what about the hidden tests you're told under Needs you
    folder: str = field(default="", compare=False)  # where its files are, which the store sets on each load and save
    flagged_tests: list[str] = field(default_factory=list)  # the last proof's weakened test lines, as `path: line`
    waved_tests: list[str] = field(default_factory=list)  # those you passed, so a later proof lets them by
    hidden_red: list[dict[str, str]] = field(default_factory=list)  # the done lines, not passed yet, whose hidden test failed in the last proof
    passed_lines: list[dict[str, str]] = field(default_factory=list)  # those passed by hand, with the note and who `by`, so their hidden test's failure sends nothing back
    hidden_failed_before: list[str] = field(default_factory=list)  # the done lines red in the last proof that ran hidden tests: features/hidden_check.md
    hidden_rewrites: list[str] = field(default_factory=list)  # the done lines whose test workshop has had written again, once each
    hidden_rewriting: list[str] = field(default_factory=list)  # those the writer has yet to hand back
    hidden_owed: bool = False  # the proof that sent them back had other faults too, which still go to the builder

    def __post_init__(self, stands: str) -> None:
        if stands:
            self._stand(stands)
        self.fill_outcome()
        self.settle_code()

    def fill_outcome(self) -> None:
        """An ended run with no outcome gets it from the older fields, as it loads and as it's saved."""
        ending = self._ending()
        if ending[0] and not self.outcome:
            self.outcome, self.outcome_text = ending

    def _ending(self) -> tuple[str, str]:
        """The outcome and its text, worked out from the older fields. Both are empty for a run that hasn't ended."""
        if self.landed == "dropped":
            return "dropped", self.reason or "No reason was given."
        if self.stands == "finished" and (self.replied or self.posted and self.posted == self.reviewed):  # it stays so once the PR lands
            return "reviewed", "Its replies went out." if self.replied else "Its review went out."
        if self.preparing and self.landed:
            return "analysed", f"The talk ended, with its work item {self.landed}."
        if self.landed == "merged" and self.deployed == "prod":
            return "released", "Its PR merged and reached prod."
        return ENDINGS.get(self.landed, ("", "")) if self.landed != "done" or self.analysing else ("", "")

    def conclude(self, landed: str = "", text: str = "") -> dict[str, str]:
        """The one way a run ends. Without `landed`, it ends only if what went out ended it. The first outcome stands. Returns what the event that ends the run carries."""
        if landed:
            self.stands, self.landed = "finished", landed
        if self.outcome:
            return {}
        self.outcome, said = self._ending()
        if landed and not self.outcome:
            raise ValueError(f"{landed} ends no run like {self.repo}/{self.key}")
        self.outcome_text = self.outcome and (text or said)
        return {"outcome": self.outcome} if self.outcome else {}

    def settle_code(self) -> None:
        """As it loads and as it's saved, a stopped run has a code from the list, and one that goes on with no hold has none."""
        code = self.reason_code if listed(self.reason_code) else ""
        if self.stands in ("stop", "wait"):
            code = code or UNKNOWN
        elif not (self.held if self.stands == "working" else self.hold_reason) and not self.on_hold:
            code = ""
        self.reason_code = code
        if code != ON_HOLD:
            self.code_before_hold = ""
        if self.state != "finished":
            self.state = "held" if self.is_held else "working"

    def _stands(self) -> str:
        """`stop` or `wait` where the run is stopped, `finished`, or else `working`. A run held by a limit or a talk is `working` here, and `is_held` tells it apart."""
        return self.held_as or ("finished" if self.state == "finished" else "working")

    def _stand(self, word: str) -> None:
        self.held_as = word if word in STOPS else ""
        self.state = "held" if self.held_as else word

    @property
    def is_held(self) -> bool:
        """Whether anything keeps it from moving: a stop, a limit, a wait on shared files or your turn in a talk."""
        return self.state != "finished" and bool(self.held_as or self.reason_code or self.your_turn)

    def stopped_by(self, code: str) -> None:
        """The code of a new stop. Under `workshop hold` it's kept for when the hold ends."""
        if self.hold_reason:
            self.reason_code, self.code_before_hold = ON_HOLD, checked(code)
        else:
            self.reason_code, self.code_before_hold = checked(code), ""

    def hold_back(self, held: str, code: str = "") -> None:
        """The one way a limit or a plan clash holds a run that goes on by itself. Empty ends the hold."""
        if held:
            self.reason_code = checked(code)
        elif self.stands == "working":  # a stop's own code outlasts the end of a wait
            self.reason_code = ""
        self.held = held

    def reopen(self) -> None:
        """An ended run is set going again."""
        self.landed, self.outcome, self.outcome_text = "", "", ""

    @property
    def current(self) -> dict[str, Any] | None:
        steps = self.pipeline["steps"]
        return steps[self.step] if self.step < (self.until or len(steps)) else None

    @property
    def label(self) -> str:
        """A finished run is still with people until its PR lands."""
        if self.deployed == "prod" and self.landed == "merged":
            return "in prod"
        finished = "replied" if self.replied else "drafted" if self.with_you else "done" if self.replying else "posted" if self.on_a_pr else "in review"
        return self.landed or self.deployed or (finished if self.stands == "finished" else "held" if self.is_held else "working")

    @property
    def on_a_pr(self) -> bool:
        """Started from a PR, so its source is that PR and it delivers nothing."""
        return self.reviewing or self.replying or self.fixing

    @property
    def with_you(self) -> bool:
        """Done, and waiting in hunk: a review or reply until you send it, a delivery until your review lets it go."""
        if self.stands != "finished" or self.landed:
            return False
        if self.on_a_pr:
            return not self.replied and not (self.posted and self.posted == self.reviewed) and not self._nothing_to_send()
        return bool(self.pr) and not self.opened and not self.deployed

    @property
    def owes_replies(self) -> bool:
        """A reply still being made, or waiting on your go."""
        return self.replying and not self.replied and (self.stands != "finished" or self.with_you)

    def _nothing_to_send(self) -> bool:
        """Whether a finished reply run has nothing for your go to settle."""
        if not self.replying or self.review_findings or self.left_drafts or self.left_unpushed or self.push_waits or not self.folder:
            return False
        return not self.holds_drafts

    @property
    def holds_drafts(self) -> bool:
        """Whether its folder holds an answer or PR text, or can't say."""
        from .engine_base import PR_BODY  # here, as engine_base imports this module

        try:
            replies = read_agent_file(Path(self.folder) / "replies.json")
            return replies is None or json.loads(replies) != [] or read_agent_file(Path(self.folder) / PR_BODY) is not None
        except Exception:  # whatever stops the read, as one run must not stop the board or the tick
            return True

    @property
    def ends_on_merge(self) -> bool:
        """A second AI review that is still live, which a merge of its PR ends."""
        return self.independent and not self.check_of and self.stands != "finished" and not self.found_late

    @property
    def analysing(self) -> bool:
        """A work item labelled analysis, which ends in a report on the work item, not a PR."""
        return self.pipeline.get("name") == "analysis"

    @property
    def work_item(self) -> str:
        """The key of the work item the run is about. A planning run holds it behind `prep-`, which a work item's own key can start with too."""
        return self.key.removeprefix("prep-") if self.preparing else self.key

    @property
    def solo(self) -> bool:
        """Only its step agents do anything here, so one of them has the workspace to itself."""
        return self.reviewing or self.preparing or bool(self.sweeping)

    @property
    def operating(self) -> bool:
        """Past the merge, or looking after what's live. What comes of it starts as new work items."""
        return bool(self.sweeping or self.deployed or self.merged_by or self.landed == "merged")

    @property
    def unread_note(self) -> bool:
        """Whether you left a note that no build step has read."""
        return any(not one["read"] for one in self.guidance)

    @property
    def on_hold(self) -> bool:
        """Whether a file hold has this run waiting at this moment."""
        return bool(self.stands == "working" and self.waits_on and self.wake_at)

    @property
    def takes_word(self) -> bool:
        """Whether a comment on the work item can still act on it: stopped, in a timed wait, or with a queued answer."""
        return self.stands in ("stop", "wait") or self.stands == "working" and bool(self.wake_at or self.queued_at)

    def end_hold(self) -> None:
        self.waits_on, self.held_since = "", 0.0

    def index_of(self, step_id: str) -> int:
        return [s["id"] for s in self.pipeline["steps"]].index(step_id)

    def reviewers(self) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """The two reviewers this run sends back as one, where it does."""
        return read_together(self.pipeline["steps"]) if self.together and not self.on_a_pr else None

    def paired(self, step: dict[str, Any]) -> bool:
        """A step workshop adds is never one of the two, though it may share an `id`."""
        return not moves_branch(step) and any(step["id"] == one["id"] for one in self.reviewers() or ())

    def on_conflict(self, step_id: str) -> bool:
        """Whether this step is an agent that writes while the run is on a conflict, however it got into the pipeline."""
        return (step_id == "restack" or bool(self.base_tip)) and any(s["id"] == step_id and s["kind"] == "agent" and not s.get("read_only") for s in self.pipeline["steps"])

    def read_state(self, step: dict[str, Any], said: str = "") -> str:
        """`due`, `pending` or `current`, from the record alone. `said` is a verdict `step` hasn't given yet."""
        tree, verdict = ("", said) if said else self.reads.get(step["id"], ["", ""])
        if not verdict or not (tree or said):  # never read, and git takes no empty tree
            return "due"
        return "pending" if verdict in step.get("then", {}) else "current"

    def after_reviews(self, states: list[tuple[dict[str, Any], str]], said: tuple[str, str] = ("", "")) -> tuple[str, list[dict[str, Any]]]:
        """`read`, `stop`, `back` or `on`, and the reviewers it's for. `said` is a step and a verdict to ask about. Changes nothing."""
        due, pending, behind = ([one for one, state in states if state == wanted] for wanted in ("due", "pending", "behind"))
        stops = []
        for one in pending:
            rule = one["then"][said[1] if one["id"] == said[0] else self.reads[one["id"]][1]]
            if "park" in rule or self.loops.get(one["id"], 0) >= rule.get("max", 0):
                stops.append(one)
        # A reviewer left out of a round reads before a stop, or once nothing is left to send back.
        if reads := due or (behind if stops or not pending else []):
            return "read", [one for one in reads if one == self.current] or reads  # as after `send-to security`
        if stops:
            return "stop", stops[:1]
        return ("back", pending) if pending else ("on", [])

    def leaves_out(self, step: dict[str, Any]) -> bool:
        """Whether the run skips this step before a conflict fix is pushed. `ci` checks the fix first."""
        return bool(self.base_tip and self.reviewers()) and (step["id"] == "pr-text" or step["kind"] == "draft_pr" or self.fix_read and bool(step.get("clash")))

    def sent_to(self, at: int) -> None:
        """Stops skipping the steps of a conflict fix, where the run is sent to one."""
        if self.pipeline["steps"][at].get("clash"):
            self.fix_read = False

    def sent_by(self, step_id: str) -> list[str]:
        """Every step that sent work back with `step_id`, which is first."""
        return self.senders if step_id and self.senders[:1] == [step_id] else [step_id] if step_id else []

    def kept(self) -> list[str]:
        """The steps that have run: `ran`, or for a run saved before it was kept, the steps before this one and up to the furthest that sent one back."""
        if self.ran:
            return self.ran
        ids = [s["id"] for s in self.pipeline["steps"]]
        return ids[: max([self.step, *(ids.index(k) + 1 for k, n in self.loops.items() if k in ids and n > 0)])]

    def ended(self, step: str, result: str) -> None:
        """A step's end, wherever the engine takes it: a verdict, a pass by hand, a rejection or a settled decision. For where.md."""
        self.last = [step, result]
        self.ran = self.kept()
        if step not in self.ran:
            self.ran.append(step)
        if self.reworking and self.reworking[1] == step:
            self.reworking = []


Run.stands = property(Run._stands, Run._stand)  # here, or the dataclass takes the property for the default

RUN_FIELDS = ("repo", "key", "label", "state", "held_as", "reason", "held", "pr", "landed", "branch", "worktree", "begun", "hold_reason", "unread_note", "outcome", "outcome_text", "your_turn")


def run_fields(run: Run) -> dict[str, Any]:
    """The one shape of a run that status, needs-you and explain print as JSON, so a session reads each the same way. New fields may be added; none are renamed or removed."""
    return {f: getattr(run, f) for f in RUN_FIELDS[:-1]} | {"step": run.current["id"] if run.current else "", "your_turn": run.your_turn, "waits_on": run.waits_on if run.on_hold else "", "held_since": run.held_since if run.on_hold else 0.0}


class UnknownFormat(ToolError):
    """A run file whose format number isn't one this version knows."""


def check_format(saved: Any, path: Path) -> None:
    found = saved.get("format", 1 if "key" in saved else FORMAT) if isinstance(saved, dict) else FORMAT  # any other file is of the wrong shape, not old
    if type(found) is int and 0 < found < FORMAT:
        raise UnknownFormat(f"{path} has the old run format {found}. `scripts/move_state.py --apply` in the workshop checkout moves it. First read docs/reference/run-files.md.")
    if type(found) is not int or found != FORMAT:
        raise UnknownFormat(f"{path} has run format {found!r}, which this workshop doesn't know. Run `workshop update`.")


BY_STEP = ("arms", "model_refused", "off_trial", "rungs", "denied_step", "reads", "seen_by", "passed", "loops", "send_backs", "premises", "diagnosis", "ruled", "note", "noted", "limit_cut")  # a run's fields keyed by step id, or holding one under SENT_BY
OF_STEPS = ("sent_back", "senders", "last", "ran", "reworking", "told", "unvetted", "cut_step", "rules_from", "prompted_with", "premise_round", "restarted")  # those whose texts are step ids
SENT_BY = ("step", "by", "sender", "replace")


def _moved_steps(saved: dict[str, Any]) -> dict[str, Any]:
    """A saved run with each old step name moved, in its pipeline and in every field that holds one."""
    if not (names := move_old_steps(saved.get("pipeline", {}).get("steps", []))):
        return saved

    def whole(value: Any) -> Any:
        if isinstance(value, list):
            return [whole(item) for item in value]
        return names.get(value, value) if isinstance(value, str) else value

    def key(found: str) -> str:  # a key can be more than the id, such as `<step>#`
        head = re.match(r"[\w-]*", found)[0]
        return names.get(head, head) + found[len(head) :]

    def by_step(value: Any) -> Any:
        if isinstance(value, list):
            return [by_step(item) for item in value]
        if not isinstance(value, dict):
            return value
        return {key(name): " ".join(map(whole, item.split(" "))) if name in SENT_BY and isinstance(item, str) else by_step(item) for name, item in value.items()}

    return saved | {name: whole(saved[name]) for name in OF_STEPS if name in saved} | {name: by_step(saved[name]) for name in BY_STEP if name in saved}


def run_from(text: str, path: Path) -> Run:
    """Run files outlive the code that wrote them, so a field that's gone is ignored rather than a board that won't open."""
    saved, known = json.loads(text), {f.name for f in fields(Run)}
    check_format(saved, path)
    return Run(**{name: value for name, value in _moved_steps(saved_names.reader(saved_names.RUNS)(saved)).items() if name in known})


def utc(at: float | None = None) -> str:
    """A time as every log writes it, of now where no seconds since the epoch are given."""
    return (datetime.now(UTC) if at is None else datetime.fromtimestamp(at, UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")


def now() -> str:
    """The time, as every log writes it."""
    return utc()


def stamp(at: str) -> float:
    """Seconds since the epoch, from a time as logs and GitHub and Jira write it."""
    return datetime.fromisoformat(at).timestamp()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    found, named = [], saved_names.reader(path.name)
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        try:
            found.append(named(json.loads(line)))
        except json.JSONDecodeError:
            continue  # a reader can catch a line still being written
    return found


class Log:
    """A jsonl log read once, then only what was appended. A shorter, replaced or rewritten file is read again whole. A line still being written waits for its end."""

    HEAD = 64  # bytes of the start kept to tell a rewrite that kept its size

    def __init__(self, path: Path) -> None:
        self.path = path
        self.reset()

    def reset(self) -> None:
        self.offset, self.file, self.head = 0, None, b""
        self.events: list[dict[str, Any]] = []
        self.by_run: dict[tuple[str, str], list[dict[str, Any]]] = {}

    def read(self) -> list[dict[str, Any]]:
        try:
            with self.path.open("rb") as log:
                info = os.fstat(log.fileno())
                head = log.read(self.HEAD)
                if (info.st_ino, info.st_dev) != self.file or info.st_size < self.offset or not head.startswith(self.head):
                    self.reset()
                    self.file = (info.st_ino, info.st_dev)
                log.seek(self.offset)
                data = log.read()
        except FileNotFoundError:
            self.reset()
            return self.events
        base, start, named = self.offset, 0, saved_names.reader(self.path.name)
        while start < len(data):
            end = data.find(b"\n", start)
            line = data[start : end if end >= 0 else len(data)]
            try:
                event = named(json.loads(line)) if line.strip() else None
            except ValueError:
                if end < 0:
                    break  # a line still being written is read again once it ends
                event = None  # a complete line that isn't JSON is skipped, as read_jsonl does
            if event is not None:
                self.events.append(event)
                if isinstance(event, dict) and "repo" in event and "key" in event:
                    self.by_run.setdefault((event["repo"], event["key"]), []).append(event)
            start = end + 1 if end >= 0 else len(data)
        self.offset = base + start
        if base < self.HEAD:
            self.head = (self.head + data[:start])[: self.HEAD]
        return self.events


def write_json(path: Path, data: dict[str, Any]) -> None:
    # Renamed into place, so a crash or a reader never sees half a file.
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(data, out, indent=2)
    os.replace(tmp, path)


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.clean: Callable[[str, dict[str, Any]], dict[str, Any]] = lambda worktree, fields: fields  # the engine sets it
        (root / "runs").mkdir(parents=True, exist_ok=True)

    def path(self, repo: str, key: str) -> Path:
        return self.root / "runs" / f"{repo}--{key}.json"

    def folder(self, run: Run) -> Path:
        """Where `files` are, made or not."""
        return self.root / "runs" / f"{run.repo}--{run.key}"

    def files(self, run: Run) -> Path:
        """The work item, reports and notes: the plugin's, so they outlive the worktree."""
        path = self.folder(run)
        path.mkdir(exist_ok=True)
        return path

    def parts(self, repo: str, key: str) -> list[str]:
        """The work items split off from this one at its sign-off, from the log, as agents can write the run's folder."""
        logged = [e for e in self.history() if e["type"] in ("part_filed", "split") and e["repo"] == repo and e["key"] == f"prep-{key}"]
        return list(dict.fromkeys(part for e in logged for part in (e["parts"] if e["type"] == "split" else [e["part"]])))

    def exists(self, repo: str, key: str) -> bool:
        return self.path(repo, key).exists()

    def save(self, run: Run) -> None:
        path = self.path(run.repo, run.key)
        with contextlib.suppress(FileNotFoundError, ValueError):  # a file that isn't JSON is replaced
            check_format(json.loads(path.read_text(encoding="utf-8")), path)
        run.folder = str(path.with_suffix(""))
        run.fill_outcome()
        run.settle_code()
        write_json(path, saved_names.writer(saved_names.RUNS)({"format": FORMAT} | asdict(run)))
        if (run.landed or run.merged_by) and (known := self.read(LABELS)).pop(f"{run.repo}/{run.key}", None):
            self.write(LABELS, known)

    def write(self, name: str, data: dict[str, Any]) -> None:
        write_json(self.root / name, saved_names.writer(name)(data))

    def read(self, name: str) -> dict[str, Any]:
        path = self.root / name
        return saved_names.reader(name)(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else {}


    def load(self, repo: str, key: str) -> Run:
        return self._run(self.path(repo, key))

    def all(self) -> list[Run]:
        return [self._run(p) for p in sorted((self.root / "runs").glob("*.json"))]

    def readable(self) -> list[Run]:
        """As `all`, but a run in a format this version doesn't know is left out. Only for `workshop update`, which is the way out."""
        found = []
        for path in sorted((self.root / "runs").glob("*.json")):
            with contextlib.suppress(UnknownFormat):
                found.append(self._run(path))
        return found

    def _run(self, path: Path) -> Run:
        run = run_from(path.read_text(encoding="utf-8"), path)
        run.folder = str(path.with_suffix(""))
        return run

    def stacked_on(self, run: Run) -> Iterator[Run]:
        """The runs below a stacked one, the nearest first, as far as their run files go."""
        seen: set[str] = set()
        while run.below and run.below not in seen and self.exists(run.repo, run.below):
            seen.add(run.below)
            run = self.load(run.repo, run.below)
            yield run

    def find(self, key: str) -> Run:
        """By key, or by repo/key, as the board names runs, when two repos share a key."""
        repo, _, bare = key.rpartition("/")
        found = [r for r in self.all() if r.key == bare and repo in ("", r.repo)]
        if not found:
            raise KeyError(f"no run matches {key}")
        if len(found) > 1:
            raise KeyError(f"{key} has a run in more than one repo, so say which: {', '.join(f'{r.repo}/{r.key}' for r in found)}")
        return found[0]

    def event(self, run: Run, kind: str, /, **fields: Any) -> None:
        if kind == "step" and fields.get("state") == "done":  # saved with the run, which every step end does next
            run.ended(fields["step"], fields.get("verdict") or "done")
        if kind == "step":
            fields |= run.arms.get(fields["step"], {})
            if run.on_conflict(fields["step"]):  # logged, as `_drop_clash_fix` takes the step out of the run
                fields["conflict"] = True
        elif kind in ("stop", "wait") and run.current and run.current["id"] in run.arms:
            fields["step"] = run.current["id"]  # so a stop counts against its arm
        self._log(run.worktree or run.tidied_from, run.repo, run.key, kind, fields)

    def note(self, repo: str, key: str, kind: str, /, **fields: Any) -> None:
        try:
            run = self.load(repo, key) if self.exists(repo, key) else None
            worktree = run.worktree or run.tidied_from if run else ""
        except (OSError, ValueError, TypeError, KeyError, UnknownFormat):
            worktree = ""  # a broken state file is itself what some notes report
        self._log(worktree, repo, key, kind, fields)

    def decided(self, worktree: str, repo: str, key: str, kind: str, /, **fields: Any) -> None:
        """A yes, no or pass, for the decision log alone. It goes in before the answer acts, and raises where it can't: features/audit.md."""
        from .features import audit  # here, as it imports this file

        audit.append(self.root, saved_names.writer(saved_names.EVENTS)({"at": now(), **logged_as(kind), "repo": repo, "key": key, **self._hidden(worktree, fields)}))

    def _hidden(self, worktree: str, fields: dict[str, Any]) -> dict[str, Any]:
        from .features.hide_tokens import clean  # here, as in `scrubbed`

        return clean(self.clean(worktree, fields))  # a token of a known shape goes for every run, denial or not

    def _log(self, worktree: str, repo: str, key: str, kind: str, fields: dict[str, Any]) -> None:
        from .features import audit  # here, as it imports this file

        fields = self._hidden(worktree, fields)
        check((made := logged_as(kind))["type"], made | fields)  # before the file is opened, so a refused event writes nothing
        line = {"at": now(), **made, "repo": repo, "key": key, **fields}
        named = saved_names.writer(saved_names.EVENTS)  # last, as the check and the decision log know the names in the code
        if entry := audit.entry_of(line):
            audit.append(self.root, named(entry))
        with (self.root / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(named(line)) + "\n")

    def sized(self, repo: str, key: str) -> str:
        """The size chosen at prepare, from the log, as a work item's label can be changed by others."""
        return self._chosen(repo, key, "sized", "size")

    def rated(self, repo: str, key: str) -> str:
        """The risk chosen at prepare, from the log, as the size is."""
        return self._chosen(repo, key, "rated", "risk")

    def judged(self, repo: str, key: str) -> bool:
        """Whether you chose both the size and the risk at prepare. A label or a default is no one's judgement."""
        return self._chosen(repo, key, "sized", "by") == self._chosen(repo, key, "rated", "by") == "you"

    def _chosen(self, repo: str, key: str, kind: str, field: str) -> str:
        return next((e[field] for e in reversed(self.history()) if e["type"] == kind and e["repo"] == repo and e["key"] == f"prep-{key}"), "")

    def history(self) -> list[dict[str, Any]]:
        return read_jsonl(self.root / "events.jsonl")

    def events(self, run: Run) -> list[dict[str, Any]]:
        return [e for e in self.history() if e["repo"] == run.repo and e["key"] == run.key]


def read_state(store: Store, file: str) -> dict[str, Any]:
    """A state file that's broken or of the wrong shape reads as empty."""
    try:
        found = store.read(file)
    except (OSError, ValueError) as failed:
        found = failed
    if isinstance(found, dict):
        return found
    print(f"workshop: {file} can't be read, so it counts as empty: {found}", file=sys.stderr)
    return {}
