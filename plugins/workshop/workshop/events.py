"""Every event workshop logs and the fields each holds. The store checks what it writes against this, and `workshop events` prints it, so neither drifts from the other. A feature's events are in its file in features/."""

from collections.abc import Collection
from dataclasses import dataclass, field

from . import features


@dataclass(frozen=True)
class Field:
    meaning: str
    since: str = ""  # only where it came after its event
    safe: bool = False  # a number or a name from config, which may leave the machine


@dataclass(frozen=True)
class Event:
    since: str  # when it was first logged
    meaning: str
    required: dict[str, Field] = field(default_factory=dict)
    optional: dict[str, Field] = field(default_factory=dict)
    retired: dict[str, Field] = field(default_factory=dict)  # on older lines only, so nothing checks for it


class Refused(ValueError):
    """An event that isn't in the table, or lacks a field it must have. A ValueError, so it stops one run and not the whole tick."""


COMMON = {
    "at": Field("when it was logged, in UTC, as `2026-11-29T12:00:00Z`"),
    "type": Field("which event it is"),
    "repo": Field("the repo's name in your config, `chat` for a chat call, or `workshop` for what belongs to no repo"),
    "key": Field("the run's key, a chat call's name, `auto_approve` for a reset of a source, `watch` for the PR watch's own totals, `dns` for this machine's name resolution, `suite` for a full test suite outside any run, `trial` for a read of a trial's result, `merge` for a merge of a PR with no run, `checkout` for a repo's main checkout, or `board` for what you do on the board"),
}
REASON = Field("why, as text")
NOTE = Field("what you wrote with it, which may be empty")
STEP = Field("the step's id")
TICKET = Field("the ticket's key")
MOVE = {name: Field(meaning, "2026-12-17") for name, meaning in {"below": "the key of the layer it sat on", "was": "the commit of that layer it sat on", "now": "the commit it moved, or tried to move, onto", "merged": "whether that layer had merged"}.items()}
ONTO = Field("the branch it moved onto, or tried to")
PROPOSAL = Field("the proposal's number in its run, from 1")

EVENTS = {
    "adrs_written": Event("2026-12-16", "Workshop committed the glossary entries and ADRs a ticket's design talk agreed, before its builder started.", {"paths": Field("the files written")}),
    "after_merge": Event("2026-11-23", "A PR merged and lists checks to make after the merge, so its run went back to make them."),
    "answered": Event("2026-10-31", "A run's question was answered: by you, a comment on the ticket or the lead agent.", optional={"where": Field("`pane` when you answered in the agent's pane")}),
    "approvals_lost": Event("2026-12-04", "A PR lost an approval it had before a push of workshop's.", {"pr": Field("the PR's URL"), "who": Field("a list of those whose approval went")}),
    "approved": Event("2026-10-31", "You said yes at a gate."),
    "auto_approved": Event(
        "2026-12-20",
        "Workshop marked a draft ready in place of your self-review, as its source is switched on and eligible and the shadow verdict passed it. It never merges.",
        {"source": Field("`ticket`, or a sweep's name"), "pr": Field("the PR's URL")},
    ),
    "auto_reset": Event("2026-12-15", "You reset a source's auto-approve record, so its eligibility counts from here.", {"source": Field("`ticket`, or a sweep's name")}),
    "board_ask": Event(
        "2026-12-21",
        "What you did about a run's question on the board. It is logged under the run, and holds no text: not the question, an option or your words.",
        {"what": Field("`shown` when Needs you first listed it in a session, `peeked` when you opened its detail full width or left its card with esc or `tab`, `snoozed` when you put it aside with `z`, or `answered` for each card you answered. `Send it back` and `Drop it` log once their second card sends, with the `chose` and `options` of the first")},
        {
            "waited": Field("on `answered`, the seconds from the run's stop to the answer, null where no stop was logged"),
            "took": Field("on `answered`, the seconds from the card opening to the answer"),
            "chose": Field("on `answered`, `recommended` for the option the card recommends, `first` for the first option of a card with no recommendation, `other` for another, `own` for your own words or `talk` for a talk"),
            "options": Field("on `answered`, how many options the card offered besides the talk, so a card with only a talk can be left out of a share"),
            "reports": Field("on `answered`, the reports you opened from the run or its card since its stop, counted on the first card of a series"),
            "diffs": Field("on `answered`, the times you pressed `g` on the run or `o` on its PR link, or used the diff link on its card, since its stop"),
            "tickets": Field("on `answered`, the times you pressed `o` on its ticket link since its stop"),
        },
    ),
    "board_session": Event(
        "2026-12-21",
        "What one run of the board did, logged under `workshop` and `board`. A board left open for days is one session.",
        {"what": Field("`opened` when it started, `acted` at your first key or click, or `tab` when you first went to a tab")},
        {"seconds": Field("on `acted`, the seconds from opening to that first key or click"), "tab": Field("on `tab`, its name")},
    ),
    "budget": Event(
        "2026-11-29",
        "A run passed 80% of its budget, or 100% of one that only warns, or you carried on from a budget stop. A notice has `spent` and `limit`, and a carry-on the other three.",
        optional={
            "spent": Field("what the run had spent, in API-equivalent dollars"),
            "limit": Field("the spend it stops at, in the same dollars"),
            "step": STEP,
            "passed": Field("true when you carried on"),
            "note": NOTE,
        },
    ),
    "checked": Event(
        "2026-12-07",
        "A review's new blocking findings were checked against the code, or findings an earlier round had settled were raised again.",
        {"step": STEP, "kept": Field("the ids that still send work back"), "dropped": Field("the ids moved to the report's Checked and dropped")},
        {"repeats": Field("the ids dropped as settled in an earlier round, with the code under them unchanged", "2026-12-13")},
    ),
    "check_failed": Event("2026-10-31", "Something workshop tried between steps failed, such as reading a PR or asking the lead agent. The run carries on.", {"reason": REASON}, {"scorer": Field("the scorer that failed, where one did", "2026-12-14")}),
    "checkout_left": Event("2026-12-20", "GitHub has commits that a repo's main checkout lacks, and workshop left it alone. Logged once for each reason.", {"reason": REASON}),
    "checkout_moved": Event("2026-12-20", "A repo's main checkout was fast-forwarded to GitHub.", {"branch": Field("the default branch"), "was": Field("the commit it was at"), "now": Field("the commit it is at")}),
    "ci_started": Event("2026-11-22", "The repo's `ci` command was run to start checks on a draft PR."),
    "claimed": Event(
        "2026-10-31",
        "A run started, and took its ticket or PR.",
        {"override": Field("whether `--override` skipped the checks on taking it"), "restart": Field("whether it replaced an earlier run")},
        {"queued_at": Field("when the ticket joined the queue, in epoch seconds, null where the source can't say, it's from before the ticket's last merge, or it isn't a ticket run", "2026-12-01")},
    ),
    "claimed_review": Event("2026-11-01", "You showed a review as yours on its PR."),
    "committed": Event("2026-11-29", "Workshop looked at what the branch's commits hold, as it committed or after an agent did.", {"rules": Field("files the branch changes that set rules"), "held": Field("files left uncommitted because they look like secrets: by name, or, from 2026-12-15, by an added line, as `path:line`"), "secrets": Field("files in the branch's commits that look like secrets by name, and, from 2026-12-15, added lines that do, as `path:line`")}, {"checks": Field("files the branch changes that set tests, linting, type checks, coverage or CI", "2026-12-13")}),
    "conflict": Event("2026-11-23", "Moving a stacked branch hit a conflict, so an agent step was added to resolve it.", {"onto": ONTO, **MOVE}),
    "correction": Event(
        "2026-12-13",
        "A learn sweep's proposal to guard against a recurring mistake was put to you, or you answered it.",
        {"correction": Field("its key, such as `review:blocking:app.py`"), "state": Field("`proposed`, `approved`, `rejected` or `released` (released: its ticket was closed before any run took it)")},
        {"guard": Field("the kind of guard proposed"), "ticket": Field("the ticket filed for it, once approved")},
    ),
    "created": Event("2026-11-01", "A sweep's proposal you agreed to filed a ticket.", {"ticket": TICKET}, {"title": Field("the ticket's title", "2026-12-01")}),
    "decision_kept": Event("2026-11-22", "You kept an answer as a standing decision for the repo, or a sweep wrote or removed one you agreed."),
    "deployed": Event("2026-11-01", "A merged PR was first seen in an environment.", {"environment": Field("`preprod` or `prod`")}),
    "discarded": Event("2026-12-01", "A read-only step changed files that were clean before it, so workshop put them back and took its report.", {"step": STEP, "paths": Field("the files put back or removed")}),
    "dropped": Event("2026-10-31", "A stopped run was ended without finishing.", {"reason": REASON}),
    "files_outside_plan": Event("2026-12-17", "A split part's PR was opened, with how many of the files its branch changes are outside the files its design talk gave it, as `OWNS:` lines.", {"outside": Field("the count, 0 where all are inside")}),
    "finding": Event(
        "2026-12-13",
        "A finding of a delivery's `ai-review` or `security` step got its outcome. Once a finding in each claim.",
        {
            "step": Field("the review step's id"),
            "id": Field("the finding's id, such as `F1`"),
            "kind": Field("`blocking`, `note`, `needs you` or `pre-existing`"),
            "outcome": Field("`fixed`, `dropped`, `disputed`, `accepted` or `open`"),
            "round": Field("the round of the step that raised it"),
            "model": Field("the model of that round, empty if not recorded"),
        },
        {"reason": Field("what was said as it was settled")},
    ),
    "finished": Event(
        "2026-10-31",
        "A run delivered its PR, or an analysis run posted its report.",
        {"pr": Field("the PR's URL, empty for an analysis run")},
        {"head": Field("the commit handed over, empty on a run on a PR", "2026-12-01"), "fork": Field("the commit it branched from, empty on a run on a PR", "2026-12-01"), "pipeline": Field("the pipeline's name, such as `ticket` or `analysis`", "2026-12-19")},
    ),
    "follow_up_filed": Event("2026-12-02", "A follow-up ticket was filed for work the person left out of the run, or for a finding the person picked.", {"ticket": Field("the key of the new ticket")}),
    "followed_up": Event("2026-12-01", "A fix was merged within 14 days of a PR it mentions, or whose GitHub ticket it mentions.", {"pr": Field("the PR followed"), "fix": Field("the fixing PR's URL")}),
    "green": Event("2026-11-04", "A run fixing a PR's CI saw its checks pass."),
    "guided": Event("2026-10-31", "You told a run what to do. It has one of the two fields.", optional={"comments": Field("how many of your ticket comments it acted on"), "proposal": Field("the number of the proposal you gave guidance on", "2026-11-01")}),
    "held": Event("2026-10-31", "The usage limits began or stopped keeping a run's next step back, or a step they cut off began or stopped waiting.", {"reason": Field("why it's held, empty once the hold lifts")}),
    "hooks_accepted": Event("2026-11-29", "You retried a run parked over changed hooks, which accepts them for that run.", {"hooks": Field("a fingerprint of each one accepted")}),
    "intervened": Event(
        "2026-11-29",
        "You did something to a run, logged before the event for what came of it.",
        {"what": Field("`answer`, `retry`, `pass`, `drop`, `resume`, `approve`, `reject`, `talk`, `override`, `restart` or `self-review`"), "step": Field("the step the run was at, empty if none")},
    ),
    "kept_notice": Event("2026-12-22", "You got the notice that a worktree stays.", {"reason": REASON}),
    "kept_worktree": Event("2026-11-01", "A finished run's worktree couldn't be removed, or holds work, so it stays.", {"reason": REASON}),
    "landed": Event("2026-10-31", "A run's PR closed, or merged with nothing left to follow: a delivery to environments waits until prod.", {"state": Field("`merged` or `closed`")}),
    "files_held": Event("2026-12-21", "A run plans to change the same part as a run labelled priority, or ended tasks with no talk sharing one with a run that is building or listed it first. It waits until that PR merges or opens, and goes on by itself.", {"reason": REASON}),
    "independent_review": Event("2026-12-20", "A fresh review of a delivery's draft PR started, which reads its ticket and diff alone.", {"delivery": Field("the key of the run that built the PR"), "pr": Field("the PR's URL")}),
    "independent_verdict": Event("2026-12-20", "An independent review ended. A clean one was offered for merge at the commit it read.", {"verdict": Field("`PASS` or `CHANGES_NEEDED`"), "blocking": Field("the ids of its blocking findings"), "head": Field("the commit it read")}),
    "independent_reply": Event("2026-12-20", "A reply run started on a PR, with a blocking finding of its independent review as its brief.", {"pr": Field("the PR's URL"), "findings": Field("the ids of the findings it was given")}),
    "later": Event("2026-11-23", "A step asked to run again after a wait.", {"step": STEP, "until": Field("when it runs again, in seconds since 1970")}),
    "lead_acted": Event("2026-12-20", "The lead did a chore that `[lead] act` hands it.", {"act": Field("`fix`, `merge` or `resume`")}, {"pr": Field("the PR's URL, for a conflict fix or a merge"), "step": Field("the step it ran again, for a resume or a fix at the review cap")}),
    "lead_answered": Event("2026-11-22", "The lead agent answered a run's question from your standing decisions.", {"rule": Field("the line the answer came from")}),
    "base_red": Event("2026-12-21", "CI failed on the commit of a merge workshop made, so no more PRs merge into that base.", {"pr": Field("the merged PR's URL"), "commit": Field("the merge commit"), "checks": Field("the names of the failed checks")}),
    "lead_left": Event("2026-11-22", "The lead agent looked at a stopped run and left it for you.", {"suggest": Field("what it suggests, which may be empty")}),
    "lead_retried": Event("2026-11-24", "The lead agent retried a stopped step.", {"step": STEP, "why": Field("its reason")}),
    "left_alone": Event("2026-11-01", "A sweep's proposal named a ticket that has a run or isn't open to it, or was a standing decision it couldn't write, so nothing was done.", {"ticket": Field("the ticket's key, empty for a standing decision"), "why": Field("its reason", "2026-11-29")}),
    "live_check": Event(
        "2026-12-20",
        "A merged run in prod had a live check among its release steps, so it started one on a scratch repo.",
        {"scratch": Field("the scratch repo it runs on"), "recipe": Field("the path of its recipe in the merged repo"), "budget": Field("the most it may spend, in dollars")},
    ),
    "merge_order": Event("2026-12-03", "You set or cleared the order a run's PR waits for before workshop merges it.", {"order": Field("what must be true first, or empty once cleared")}),
    "merge_updated": Event("2026-12-14", "A PR was behind its base, so its branch was brought up to date and its merge waits for the checks.", {"pr": Field("the PR's URL"), "approved": Field("the commit you approved"), "base": Field("the base's commit merged in")}),
    "merged_early": Event("2026-12-22", "A PR merged while checks its base doesn't require were still going.", {"pr": Field("the PR's URL"), "checks": Field("the names of those checks")}),
    "merge_held": Event("2026-12-14", "A go on a merge ended without a merge: it was given up, so you were told, or its run went back to work, or you cancelled it.", {"pr": Field("the PR's URL"), "why": Field("why it wasn't merged")}),
    "merge_refused": Event("2026-12-13", "A PR's head had moved past the commit you were shown, so it wasn't merged.", {"pr": Field("the PR's URL"), "approved": Field("the commit you approved"), "head": Field("its head when refused")}),
    "merged": Event(
        "2026-11-23",
        "A delivery's PR was first seen merged.",
        {"by": Field("who merged it, or `someone`"), "approved": Field("whether it had an approval")},
        {
            "head": Field("the PR's last commit, empty if GitHub didn't say", "2026-11-30"),
            "merged_at": Field("when GitHub says it merged, in epoch seconds, null if unknown", "2026-12-01"),
            "ready_at": Field("when it was last marked ready, in epoch seconds, null if unknown", "2026-12-01"),
            "commit": Field("the merge commit, empty if GitHub didn't say", "2026-12-01"),
            "changed": Field("lines changed since the first handover, 0 for none, null if it couldn't be measured", "2026-12-01"),
        },
    ),
    "move_failed": Event("2026-10-31", "The ticket couldn't be moved to match its run.", {"move": Field("where it was to go"), "reason": REASON}, retired={"stage": Field("where it was to go, before `move`")}),
    "not_asked": Event("2026-12-01", "A learn sweep's proposal wasn't backed by the rounds it gathered, so it was dropped without asking you. One you had approved that your guidance had the agent change stops the run instead, and one it added is skipped and listed as left alone.", {"what": Field("what it would have done"), "why": Field("its reason")}, {"decided": Field("your answer, `do` or `guide`, where you had given one", "2026-12-13")}),
    "hidden_touched": Event("2026-12-17", "An agent's round reached the hidden acceptance tests, by a call naming their folder or an output holding one of their lines. Nothing is held back. The lines of a test are never recorded.", {"step": Field("the step whose agent did"), "reached": Field("the first line of each call that got through, with its tool, or the tool alone for a denied Bash call"), "refused": Field("the same for each call the settings refused")}),
    "noticed": Event("2026-11-01", "Someone else acted on a PR you're reviewing.", {"what": Field("a list of what they did")}),
    "offline": Event("2026-12-01", "gh couldn't reach GitHub after a few tries, so the step stays where it was for the next tick.", {"step": STEP, "reason": REASON}),
    "stalled": Event("2026-12-21", "A working agent made no commit for `stall_minutes`, so the board marks the run. It logs once for each stall and never stops the run.", {"step": STEP, "minutes": Field("the `stall_minutes` setting")}),
    "unanswered": Event("2026-12-17", "herdr gave no answer about an agent or its pane, which is not a death, so the step stays where it was for the next tick.", {"step": STEP, "reason": REASON}),
    "parked": Event("2026-10-31", "A run stopped because something went wrong, or your no at a gate left it nowhere to go.", {"reason": REASON}, {"yours": Field("whether your no at a gate stopped it", "2026-12-13"), "step": Field("the step, where it has a trial", "2026-12-22")}),
    "passed": Event("2026-10-31", "A stopped step was taken as good enough by hand.", {"step": STEP, "note": NOTE}),
    "posted": Event("2026-11-01", "A review was posted to its PR."),
    "pr_body_updated": Event("2026-12-06", "A new PR description a reply run drafted went out on your go, before its replies."),
    "premise_checked": Event("2026-12-13", "A diagnostic run after two fixes failed on one premise was checked, before any third fix.", {"step": STEP, "supported": Field("whether the fix went ahead"), "reason": Field("why, from the judge or workshop's own check")}),
    "premise_compared": Event("2026-12-13", "The premises of a step's last two failed fixes were compared.", {"step": STEP, "same": Field("whether they match, so a diagnostic comes first")}),
    "placed": Event("2026-12-19", "You approved an analysis report, which settled where it goes.", {"places": Field("the places, one text each, empty for the ticket alone"), "changed": Field("true where your go named other places than the report proposed")}),
    "published": Event("2026-12-19", "A publisher posted an approved analysis report to a place you confirmed.", {"place": Field("the place as confirmed, `<publisher>: <where>`"), "publisher": Field("the publisher's name"), "link": Field("the link it gave back")}),
    "prepared": Event("2026-11-01", "A talk to prepare a ticket ended."),
    "pushed": Event(
        "2026-10-31",
        "Workshop pushed fixes to a run's PR. A CI or conflict fix has the three fields.",
        optional={
            "issue": Field("`ci` or `conflict`", "2026-11-30"),
            "commit": Field("the head it pushed", "2026-11-30"),
            "undo": Field("the commands that revert what it pushed, newest first, empty if the branch's old head isn't known", "2026-11-30"),
        },
    ),
    "quarantined": Event("2026-12-13", "A ticket failed `quarantine_after` runs in a row, so it was labelled to keep it from being run again.", {"runs": Field("how many failed in a row"), "reasons": Field("a list of why each one stopped, oldest first")}),
    "profiled": Event(
        "2026-12-15",
        "A delivery was given its profile cell, which sets its steps, models, effort, round cap and budget.",
        {
            "cell": Field("the cell, such as `S-low`, empty when the repo's own `pipeline` ran"),
            "size": Field("`S`, `M` or `L`, empty if the ticket had none"),
            "sized_by": Field("`prepare` from the sized event, `label` from the ticket's size label, `default` with neither"),
            "risk": Field("`low`, `medium` or `high`, empty when the repo's own `pipeline` ran", "2026-12-15"),
            "rated_by": Field("`prepare` from the rated event, `label` from the ticket's risk label, `default` with neither, empty when the repo's own `pipeline` ran", "2026-12-15"),
            "decided": Field("`workshop` for its own cell, `repo` for one the repo replaced, `pipeline` where the repo's own `pipeline` ran and no cell did"),
            "floor": Field("the cell the ticket asked for as its `profile-floor`, empty with none. `cell` is where the run landed", "2026-12-15"),
        },
    ),
    "proof": Event(
        "2026-12-13",
        "The proof step checked the builder's acceptance criteria, and for a bug ran its regression test.",
        {
            "bug": Field("whether the ticket is a bug", "2026-12-13"),
            "unverified": Field("how many criteria the builder couldn't check"),
            "skipped": Field("true when a bug's test didn't run, as the repo has no `test` command", "2026-12-13"),
            "base": Field("the test's exit code over the base, or `timeout`, empty if it didn't run", "2026-12-13"),
            "head": Field("its exit code with the change, or `timeout`, empty if it didn't run", "2026-12-13"),
        },
        {
            "hidden_failed": Field("how many hidden acceptance tests failed, 0 where none ran, leaving out lines you passed by hand", "2026-12-17"),
            "passed_failed": Field("how many failed on lines you passed by hand, which sends nothing back", "2026-12-22"),
        },
    ),
    "queued": Event("2026-11-01", "A talk about a ticket settled its place in the queue, or took it out.", {"place": Field("`out`, or the place agreed as text, counted from 1")}),
    "ready": Event("2026-10-31", "You marked a draft PR ready for review."),
    "rejected": Event("2026-10-31", "You said no at a gate.", {"note": NOTE}),
    "released": Event("2026-12-13", "The run that got a ticket quarantined was dropped by you or finished, so the quarantine was lifted.", {"reason": REASON}),
    "replied": Event("2026-11-01", "Your replies went out to a PR's comments.", {"replies": Field("how many have gone out")}),
    "report_failed": Event("2026-10-31", "A comment couldn't be posted on the ticket or PR.", {"reason": REASON}),
    "rerequest_failed": Event("2026-11-01", "Asking for another review after your replies failed.", {"reason": REASON}),
    "rerequested": Event("2026-11-01", "Those who asked for changes were asked to review again, after your replies, or on your go along with those a push cost an approval."),
    "reconciled": Event("2026-12-17", "A part of a workstream merged, and one look at what it changed for the others was settled.", {"entries": Field("the entries it added to the record's log"), "cards": Field("the cards it made for siblings")}),
    "reconcile_answered": Event("2026-12-17", "You applied or skipped a card that proposes a note for a sibling's ticket. It is logged on the sibling.", {"card": Field("the card's number"), "state": Field("`applied` or `skipped`")}),
    "reopened": Event("2026-12-01", "A merged PR's ticket was seen open again within 14 days, after being seen closed.", {"pr": Field("the PR's URL")}),
    "rated": Event(
        "2026-12-15",
        "A new ticket was given a risk as its preparing began.",
        {"risk": Field("`low`, `medium` or `high`"), "by": Field("`you` when you chose it or passed a flag, `label` from the ticket's label, `default` with neither"), "suggested": Field("the risk suggested to you, empty if none")},
    ),
    "restacked": Event("2026-11-23", "A stacked branch was moved to follow the one below it.", {"onto": ONTO, **MOVE, "head": Field("the branch's own head after the move", "2026-12-17")}),
    "resumed": Event("2026-10-31", "A parked run was set going again."),
    "retried": Event("2026-10-31", "A stopped step was set to run again.", {"note": NOTE}),
    "review": Event("2026-10-31", "A run's review was loaded into hunk.", {"notes": Field("notes placed on the diff"), "outside": Field("notes that fit no line of it")}),
    "review_failed": Event("2026-10-31", "hunk couldn't be opened or loaded.", {"reason": REASON}),
    "reverted": Event("2026-12-01", "A merged PR was reverted on its base within 14 days.", {"pr": Field("the reverted PR's URL"), "commit": Field("the first commit that reverts it")}),
    "refused": Event("2026-12-03", "An agent asked a question after it was denied a call.", {"step": Field("the step that asked"), "commands": Field("the program and rule of each denied call, and nothing else of its command")}),
    "rework": Event("2026-11-22", "Your self-review sent the run back: changes you agreed there to build, or `reject --to` to a step you chose."),
    "review_skipped": Event(
        "2026-12-06",
        "A read-only step was skipped, as nothing had changed since it last passed.",
        {"step": STEP, "head": Field("the commit it would have reviewed")},
    ),
    "rule_retried": Event(
        "2026-11-30",
        "A retry rule took a step's stop, or reran its flaky checks, so it didn't reach you or the lead agent.",
        {"step": STEP, "rule": Field("the rule's name"), "reason": Field("the stop's words, or the names of the flaky checks")},
        {"until": Field("when it tries again, 0 for at once, or for CI pending when the longer watch ends, in seconds since 1970. Not on a flaky check")},
    ),
    "send_back_cause": Event("2026-12-20", "Why work came back: the causes you chose for a self-review send-back, or the ones read from the findings of a reviewer or Copilot that sent it back.", {"source": Field("`self-review`, `ai-review` or `copilot`"), "causes": Field("a list from `missed requirement`, `wrong approach`, `tests`, `scope`, `style or conventions`, `docs` and `other`")}),
    "sent_back": Event("2026-11-08", "A step's verdict, or your `reject --to` or `retry --to`, sent the work back to an earlier step.", {"step": Field("the step it went back to"), "by": Field("the step that sent it, the gate you rejected at, or `self-review`"), "verdict": Field("what that step said, `REJECTED` for your no")}),
    "scored": Event(
        "2026-12-14",
        "A scorer graded a sampled delivery. Nothing acts on it.",
        {
            "scorer": Field("the scorer's name"),
            "target": Field("the step it graded, or `run` for the whole run"),
            "label": Field("the label it gave"),
            "score": Field("that label's score"),
            "passed": Field("whether the score reached the pass mark"),
            "step_model": Field("the model of the graded step's last round, `implement`'s for a whole run, empty if not recorded"),
            "week": Field("the ISO week the delivery finished, such as `2026-W50`"),
        },
    ),
    "settings_restored": Event("2026-11-28", "An agent changed the checkout's local Claude settings, and workshop put them back.", {"copy": Field("where the changed file was kept, empty if it had been deleted")}),
    "shadow": Event(
        "2026-11-30",
        "What an automatic approval would have decided at a gate or at handover. A gate has only the first four fields and `size`.",
        {"step": Field("the gate's id, or `handover`"), "verdict": Field("`passes` or `asks`"), "why": Field("a list of every reason it asks"), "source": Field("`ticket`, or the sweep that filed the ticket")},
        {
            "score": Field("the diff's risk score"),
            "percentile": Field("the share of past scores at or below it, null with too few"),
            "past": Field("how many past scores that's out of"),
            "files": Field("how many files changed"),
            "lines": Field("lines added and deleted"),
            "never_auto": Field("the changed files that always ask"),
            "reviewer": Field("the AI reviewer's `risk`, `safe` categories and `confidence`, null without them"),
            "head": Field("the commit it judged"),
            "size": Field("`S`, `M` or `L` as chosen at prepare, empty if none was", "2026-11-30"),
        },
    ),
    "signed_off": Event("2026-11-01", "A section you agreed was written on the ticket.", {"step": STEP, "section": Field("the section's heading")}),
    "sized": Event(
        "2026-11-30",
        "A new ticket was given a size as its preparing began.",
        {"size": Field("`S`, `M` or `L`"), "by": Field("`you` when you chose it or passed a flag, `label` from the ticket's label, `default` with neither"), "suggested": Field("the size suggested to you, empty if none")},
    ),
    "skipped": Event("2026-11-01", "You said no to a sweep's proposal.", {"proposal": PROPOSAL}, retired={"proposals": Field("a list, before proposals were decided one at a time")}),
    "spent": Event(
        "2026-10-31",
        "What a round of an agent step, your talk with a draft's agent in self-review, a lead agent's or a reconcile look, a chat call, a check of a review's findings, a judging of fix premises or a scorer's grade used.",
        {
            "step": Field("the step's id, `self-review`, `lead`, `workstream-lead`, `score`, `publish` for an agent publisher, or a chat call's name"),
            "turns": Field("the agent's turns"),
            "model": Field("the model most turns used, empty if there were none", "2026-11-01"),
            "tokens_in": Field("input tokens, cache writes and reads included"),
            "tokens_out": Field("output tokens"),
            "minutes": Field("how long it took"),
            "usd": Field("API-equivalent dollars, null when unpriced"),
        },
        {
            "asked": Field("whether an agent step's round stopped to ask you something"),
            "cache_write_5m": Field("input tokens written to the 5-minute cache", "2026-11-28"),
            "cache_write_1h": Field("input tokens written to the 1-hour cache", "2026-11-28"),
            "setup_tokens": Field("the first turn's input of a new agent: a `fresh` step's, or the shared agent in the round that started it", "2026-11-28"),
            "peak_context": Field("the largest input to any one turn of an agent step's round, cache writes and reads included, subagents' turns left out", "2026-12-16"),
            "launch": Field("`trimmed` when the agent started with a launch profile: only the step's tools, no connectors it didn't name, skills only where used, no auto-memory", "2026-12-06"),
            "models": Field("every model a chat call, a lead agent's look or a finding check used", "2026-11-29"),
            "check": Field("`true` for the check of a review's blocking findings a judging of fix premises or a scorer's grade, none of which is a round of a step", "2026-12-07"),
            "scorer": Field("the scorer whose grade this paid for", "2026-12-14"),
        },
    ),
    "split": Event("2026-11-22", "A design that needs more than one PR filed a ticket for each of the rest.", {"parts": Field("their keys, in build order")}),
    "step": Event(
        "2026-10-31",
        "A step started or ended.",
        {"step": STEP, "state": Field("`running` or `done`")},
        {"verdict": Field("how it ended, which may be empty"), "usage": Field("the usage limits as they stood, by window"), "pr": Field("the PR's URL, from the step that opens it"), "peak_context": Field("the largest `peak_context` of an agent step's rounds, on `done`", "2026-12-16"), "arm": Field("`main` or `trial`, on a step with a trial", "2026-12-22", safe=True), "model": Field("the model that arm was set to, empty for Claude Code's own", "2026-12-22", safe=True), "share": Field("the percentage of runs the trial takes", "2026-12-22", safe=True)},
    ),
    "suite_hung": Event("2026-12-22", "`workshop suite` stopped a command that made no progress, and freed the line for full test suites.", {"command": Field("the program's name, or `qa`, without its arguments"), "held": Field("the seconds it had the line")}),
    "swept": Event("2026-11-01", "A scheduled look at a repo ended."),
    "thread_held": Event("2026-12-04", "The watch stopped answering one thread on a PR.", {"thread": Field("`pr` for the PR's own comments, else the id of the thread's first comment"), "reason": Field("`three tries` or `needs you`")}),
    "tidied": Event("2026-11-01", "A finished run's worktree and workspace were removed."),
    "unparked": Event("2026-12-01", "A run parked on a prompt in its agent's pane went on by itself, as the agent had since finished its step.", {"step": STEP, "reason": Field("why it had parked")}),
    "unresolved": Event("2026-12-14", "A tick found a host that doesn't resolve, so it did nothing, or found that names resolve again. Logged when that changes, not every tick.", {"reason": Field("which hosts and nameservers, empty once names resolve again")}),
    "watch_stopped": Event("2026-11-30", "The watch on a delivery's PR ended.", {"reason": Field("`merged`, `closed`, `dropped`, `removed`, `turned off` or `days up`")}),
    "watch_read": Event("2026-12-08", "What the PR watch read from GitHub for a repo in about an hour of ticks.", {"ticks": Field("how many ticks had a watched PR"), "calls": Field("the GitHub reads the watch made in them, batched queries included"), "fell_back": Field("the ticks whose batched query failed, so each PR was read on its own")}),
    "watching": Event("2026-11-30", "The watch began on a delivery's PR, or began again after it was turned off."),
    "write_dropped": Event("2026-12-07", "A pending ticket write was dropped, as its run's file had gone.", {"write": Field("`comment` or `move`")}),
    "write_gave_up": Event("2026-12-07", "A ticket write failed too often, so it's no longer retried each tick and you were told.", {"write": Field("`comment` or `move`"), "tries": Field("how often it was tried"), "reason": REASON}),
    "write_retried": Event("2026-12-07", "A pending ticket write landed on a retry.", {"write": Field("`comment` or `move`"), "tries": Field("failures before it landed")}),
    "waiting": Event("2026-10-31", "A run stopped for you as planned, at a gate or with a question.", {"reason": Field("what it asks")}, {"step": Field("the step, where it has a trial", "2026-12-22")}),
    "worktree": Event("2026-10-31", "A run got its worktree.", {"path": Field("the folder")}),
    "worktree_gone": Event("2026-12-01", "A run's worktree was removed under it, so workshop made it again.", {"path": Field("the folder that had gone")}),
}


def table() -> dict[str, Event]:
    return EVENTS | features.gather("EVENTS", EVENTS, "events.py")


def check(kind: str, given: Collection[str]) -> None:
    """Whether a field is there, not what it holds: an empty reason or an unknown price is a value too."""
    known = EVENTS if kind in EVENTS else table()  # not a scan for each old event, so a broken feature file stops none
    if kind not in known:
        raise Refused(f"{kind!r} isn't an event: add it to a file in workshop/features/")
    if missing := [name for name in known[kind].required if name not in given]:
        raise Refused(f"a {kind} event needs {', '.join(missing)}: see `workshop events`")


def _table(rows: list[tuple[str, Field, str]]) -> list[str]:
    return ["| Field | When it's there | Since | What it holds |", "|---|---|---|---|", *(f"| `{name}` | {there} | {found.since} | {found.meaning} |" for name, found, there in rows)]


def render() -> str:
    lines = [
        "Workshop appends one JSON object a line to `~/.local/state/workshop/events.jsonl`. This lists each type: what it means, when it's logged and what it holds.",
        "",
        "A date under an event is when it was first logged. A date beside a field means it came later, so older lines don't have it. A field marked `always` is on every line written since then, `sometimes` only where it applies, and `older lines` is no longer written.",
        "",
        "Every line has:",
        "",
        "| Field | What it holds |",
        "|---|---|",
        *(f"| `{name}` | {found.meaning} |" for name, found in COMMON.items()),
    ]
    for kind, event in sorted(table().items()):
        rows = [(name, found, there) for there, group in (("always", event.required), ("sometimes", event.optional), ("older lines", event.retired)) for name, found in group.items()]
        lines += ["", f"## `{kind}`", "", f"{event.meaning} Since {event.since}.", *(["", *_table(rows)] if rows else [])]
    return "\n".join(lines) + "\n"
