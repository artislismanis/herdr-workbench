---
type: Reference
title: Events
description: Each event workshop logs to events.jsonl, with what it means, when it's logged and what it holds.
tags: [events, log, fields]
status: draft
---
<!-- Generated from plugins/workshop/workshop/events.py, so don't edit it. Run: cd plugins/workshop && python3 -m workshop.events > ../../docs/reference/events.md -->

Workshop appends one JSON object a line to `~/.local/state/workshop/events.jsonl`. This lists each type: what it means, when it's logged and what it holds.

A date under an event is when it was first logged. A date beside a field means it came later, so older lines don't have it. A field marked `always` is on every line written since then, `sometimes` only where it applies, and `older lines` is no longer written.

Every line has:

| Field | What it holds |
|---|---|
| `at` | when it was logged, in UTC, as `2026-11-29T12:00:00Z` |
| `type` | which event it is |
| `repo` | the repo's name in your config, `chat` for a chat call, or `workshop` for what belongs to no repo |
| `key` | the run's key, a chat call's name, `auto_approve` for a reset of a source, `watch` for the PR watch's own totals, `dns` for this machine's name resolution, `merge` for a merge of a PR with no run, `checkout` for a repo's main checkout, or `board` for what you do on the board |

## `adrs_written`

Workshop committed the glossary entries and ADRs a ticket's design talk agreed, before its builder started. Since 2026-12-16.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `paths` | always |  | the files written |

## `after_merge`

A PR merged and lists checks to make after the merge, so its run went back to make them. Since 2026-11-23.

## `answered`

A run's question was answered: by you, a comment on the ticket or the lead agent. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `where` | sometimes |  | `pane` when you answered in the agent's pane |

## `approvals_lost`

A PR lost an approval it had before a push of workshop's. Since 2026-12-04.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `pr` | always |  | the PR's URL |
| `who` | always |  | a list of those whose approval went |

## `approved`

You said yes at a gate. Since 2026-10-31.

## `auto_approved`

Workshop marked a draft ready in place of your self-review, as its source is switched on and eligible and the shadow verdict passed it. It never merges. Since 2026-12-20.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `source` | always |  | `ticket`, or a sweep's name |
| `pr` | always |  | the PR's URL |

## `auto_reset`

You reset a source's auto-approve record, so its eligibility counts from here. Since 2026-12-15.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `source` | always |  | `ticket`, or a sweep's name |

## `base_red`

CI failed on the commit of a merge workshop made, so no more PRs merge into that base. Since 2026-12-21.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `pr` | always |  | the merged PR's URL |
| `commit` | always |  | the merge commit |
| `checks` | always |  | the names of the failed checks |

## `board_ask`

What you did about a run's question on the board. It is logged under the run, and holds no text: not the question, an option or your words. Since 2026-12-21.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `what` | always |  | `shown` when Needs you first listed it in a session, `peeked` when you opened its detail full width or pressed esc on its card, `snoozed` when you put it aside with `z`, or `answered` for each card you answered. `Send it back` and `Drop it` log once their second card sends, with the `chose` and `options` of the first |
| `waited` | sometimes |  | on `answered`, the seconds from the run's stop to the answer, null where no stop was logged |
| `took` | sometimes |  | on `answered`, the seconds from the card opening to the answer |
| `chose` | sometimes |  | on `answered`, `recommended` for the option the card recommends, `first` for the first option of a card with no recommendation, `other` for another, `own` for your own words or `talk` for a talk |
| `options` | sometimes |  | on `answered`, how many options the card offered besides the talk, so a card with only a talk can be left out of a share |
| `reports` | sometimes |  | on `answered`, the reports you opened from the run since its stop, counted on the first card of a series |
| `diffs` | sometimes |  | on `answered`, the times you pressed `g` on the run or `o` on its PR link since its stop |
| `tickets` | sometimes |  | on `answered`, the times you pressed `o` on its ticket link since its stop |

## `board_session`

What one run of the board did, logged under `workshop` and `board`. A board left open for days is one session. Since 2026-12-21.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `what` | always |  | `opened` when it started, `acted` at your first key or click, or `tab` when you first went to a tab |
| `seconds` | sometimes |  | on `acted`, the seconds from opening to that first key or click |
| `tab` | sometimes |  | on `tab`, its name |

## `budget`

A run passed 80% of its budget, or 100% of one that only warns, or you carried on from a budget stop. A notice has `spent` and `limit`, and a carry-on the other three. Since 2026-11-29.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `spent` | sometimes |  | what the run had spent, in API-equivalent dollars |
| `limit` | sometimes |  | the spend it stops at, in the same dollars |
| `step` | sometimes |  | the step's id |
| `passed` | sometimes |  | true when you carried on |
| `note` | sometimes |  | what you wrote with it, which may be empty |

## `check_failed`

Something workshop tried between steps failed, such as reading a PR or asking the lead agent. The run carries on. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | why, as text |
| `scorer` | sometimes | 2026-12-14 | the scorer that failed, where one did |

## `checked`

A review's new blocking findings were checked against the code, or findings an earlier round had settled were raised again. Since 2026-12-07.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `kept` | always |  | the ids that still send work back |
| `dropped` | always |  | the ids moved to the report's Checked and dropped |
| `repeats` | sometimes | 2026-12-13 | the ids dropped as settled in an earlier round, with the code under them unchanged |

## `checkout_left`

GitHub has commits that a repo's main checkout lacks, and workshop left it alone. Logged once for each reason. Since 2026-12-20.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | why, as text |

## `checkout_moved`

A repo's main checkout was fast-forwarded to GitHub. Since 2026-12-20.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `branch` | always |  | the default branch |
| `was` | always |  | the commit it was at |
| `now` | always |  | the commit it is at |

## `ci_started`

The repo's `ci` command was run to start checks on a draft PR. Since 2026-11-22.

## `claimed`

A run started, and took its ticket or PR. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `override` | always |  | whether `--override` skipped the checks on taking it |
| `restart` | always |  | whether it replaced an earlier run |
| `queued_at` | sometimes | 2026-12-01 | when the ticket joined the queue, in epoch seconds, null where the source can't say, it's from before the ticket's last merge, or it isn't a ticket run |

## `claimed_review`

You showed a review as yours on its PR. Since 2026-11-01.

## `committed`

Workshop looked at what the branch's commits hold, as it committed or after an agent did. Since 2026-11-29.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `rules` | always |  | files the branch changes that set rules |
| `held` | always |  | files left uncommitted because they look like secrets: by name, or, from 2026-12-15, by an added line, as `path:line` |
| `secrets` | always |  | files in the branch's commits that look like secrets by name, and, from 2026-12-15, added lines that do, as `path:line` |
| `checks` | sometimes | 2026-12-13 | files the branch changes that set tests, linting, type checks, coverage or CI |

## `conflict`

Moving a stacked branch hit a conflict, so an agent step was added to resolve it. Since 2026-11-23.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `onto` | always |  | the branch it moved onto, or tried to |
| `below` | always | 2026-12-17 | the key of the layer it sat on |
| `was` | always | 2026-12-17 | the commit of that layer it sat on |
| `now` | always | 2026-12-17 | the commit it moved, or tried to move, onto |
| `merged` | always | 2026-12-17 | whether that layer had merged |

## `correction`

A learn sweep's proposal to guard against a recurring mistake was put to you, or you answered it. Since 2026-12-13.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `correction` | always |  | its key, such as `review:blocking:app.py` |
| `state` | always |  | `proposed`, `approved`, `rejected` or `released` (released: its ticket was closed before any run took it) |
| `guard` | sometimes |  | the kind of guard proposed |
| `ticket` | sometimes |  | the ticket filed for it, once approved |

## `created`

A sweep's proposal you agreed to filed a ticket. Since 2026-11-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `ticket` | always |  | the ticket's key |
| `title` | sometimes | 2026-12-01 | the ticket's title |

## `decision_kept`

You kept an answer as a standing decision for the repo, or a sweep wrote or removed one you agreed. Since 2026-11-22.

## `deployed`

A merged PR was first seen in an environment. Since 2026-11-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `environment` | always |  | `preprod` or `prod` |

## `discarded`

A read-only step changed files that were clean before it, so workshop put them back and took its report. Since 2026-12-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `paths` | always |  | the files put back or removed |

## `dropped`

A stopped run was ended without finishing. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | why, as text |

## `files_held`

A run with no talk ended tasks sharing a file with a run that is building it or listed it first, so it waits until that PR merges or opens. It goes on by itself. Since 2026-12-21.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | why, as text |

## `files_outside_plan`

A split part's PR was opened, with how many of the files its branch changes are outside the files its design talk gave it, as `OWNS:` lines. Since 2026-12-17.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `outside` | always |  | the count, 0 where all are inside |

## `finding`

A finding of a delivery's `ai-review` or `security` step got its outcome. Once a finding in each claim. Since 2026-12-13.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the review step's id |
| `id` | always |  | the finding's id, such as `F1` |
| `kind` | always |  | `blocking`, `note`, `needs you` or `pre-existing` |
| `outcome` | always |  | `fixed`, `dropped`, `disputed`, `accepted` or `open` |
| `round` | always |  | the round of the step that raised it |
| `model` | always |  | the model of that round, empty if not recorded |
| `reason` | sometimes |  | what was said as it was settled |

## `finished`

A run delivered its PR, or an analysis run posted its report. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `pr` | always |  | the PR's URL, empty for an analysis run |
| `head` | sometimes | 2026-12-01 | the commit handed over, empty on a run on a PR |
| `fork` | sometimes | 2026-12-01 | the commit it branched from, empty on a run on a PR |
| `pipeline` | sometimes | 2026-12-19 | the pipeline's name, such as `ticket` or `analysis` |

## `follow_up_filed`

A follow-up ticket was filed for work the person left out of the run, or for a finding the person picked. Since 2026-12-02.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `ticket` | always |  | the key of the new ticket |

## `followed_up`

A fix was merged within 14 days of a PR it mentions, or whose GitHub ticket it mentions. Since 2026-12-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `pr` | always |  | the PR followed |
| `fix` | always |  | the fixing PR's URL |

## `green`

A run fixing a PR's CI saw its checks pass. Since 2026-11-04.

## `guided`

You told a run what to do. It has one of the two fields. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `comments` | sometimes |  | how many of your ticket comments it acted on |
| `proposal` | sometimes | 2026-11-01 | the number of the proposal you gave guidance on |

## `held`

The usage limits began or stopped keeping a run's next step back, or a step they cut off began or stopped waiting. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | why it's held, empty once the hold lifts |

## `hidden_touched`

An agent's round reached the hidden acceptance tests, by a call naming their folder or an output holding one of their lines. Nothing is held back. The lines of a test are never recorded. Since 2026-12-17.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step whose agent did |
| `reached` | always |  | the first line of each call that got through, with its tool |
| `refused` | always |  | the same for each call the settings refused |

## `hooks_accepted`

You retried a run parked over changed hooks, which accepts them for that run. Since 2026-11-29.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `hooks` | always |  | a fingerprint of each one accepted |

## `independent_reply`

A reply run started on a PR, with a blocking finding of its independent review as its brief. Since 2026-12-20.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `pr` | always |  | the PR's URL |
| `findings` | always |  | the ids of the findings it was given |

## `independent_review`

A fresh review of a delivery's draft PR started, which reads its ticket and diff alone. Since 2026-12-20.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `delivery` | always |  | the key of the run that built the PR |
| `pr` | always |  | the PR's URL |

## `independent_verdict`

An independent review ended. A clean one was offered for merge at the commit it read. Since 2026-12-20.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `verdict` | always |  | `PASS` or `CHANGES_NEEDED` |
| `blocking` | always |  | the ids of its blocking findings |
| `head` | always |  | the commit it read |

## `intervened`

You did something to a run, logged before the event for what came of it. Since 2026-11-29.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `what` | always |  | `answer`, `retry`, `pass`, `drop`, `resume`, `approve`, `reject`, `talk`, `override`, `restart` or `self-review` |
| `step` | always |  | the step the run was at, empty if none |

## `kept_worktree`

A finished run's worktree couldn't be removed, or holds work, so it stays. Since 2026-11-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | why, as text |

## `landed`

A run's PR closed, or merged with nothing left to follow: a delivery to environments waits until prod. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `state` | always |  | `merged` or `closed` |

## `later`

A step asked to run again after a wait. Since 2026-11-23.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `until` | always |  | when it runs again, in seconds since 1970 |

## `lead_acted`

The lead did a chore that `[lead] act` hands it. Since 2026-12-20.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `act` | always |  | `fix`, `merge` or `resume` |
| `pr` | sometimes |  | the PR's URL, for a conflict fix or a merge |
| `step` | sometimes |  | the step it ran again, for a resume or a fix at the review cap |

## `lead_answered`

The lead agent answered a run's question from your standing decisions. Since 2026-11-22.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `rule` | always |  | the line the answer came from |

## `lead_left`

The lead agent looked at a stopped run and left it for you. Since 2026-11-22.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `suggest` | always |  | what it suggests, which may be empty |

## `lead_retried`

The lead agent retried a stopped step. Since 2026-11-24.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `why` | always |  | its reason |

## `left_alone`

A sweep's proposal named a ticket that has a run or isn't open to it, or was a standing decision it couldn't write, so nothing was done. Since 2026-11-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `ticket` | always |  | the ticket's key, empty for a standing decision |
| `why` | always | 2026-11-29 | its reason |

## `live_check`

A merged run in prod had a live check among its release steps, so it started one on a scratch repo. Since 2026-12-20.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `scratch` | always |  | the scratch repo it runs on |
| `recipe` | always |  | the path of its recipe in the merged repo |
| `budget` | always |  | the most it may spend, in dollars |

## `merge_held`

A go on a merge ended without a merge: it was given up, so you were told, or its run went back to work, or you cancelled it. Since 2026-12-14.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `pr` | always |  | the PR's URL |
| `why` | always |  | why it wasn't merged |

## `merge_order`

You set or cleared the order a run's PR waits for before workshop merges it. Since 2026-12-03.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `order` | always |  | what must be true first, or empty once cleared |

## `merge_refused`

A PR's head had moved past the commit you were shown, so it wasn't merged. Since 2026-12-13.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `pr` | always |  | the PR's URL |
| `approved` | always |  | the commit you approved |
| `head` | always |  | its head when refused |

## `merge_updated`

A PR was behind its base, so its branch was brought up to date and its merge waits for the checks. Since 2026-12-14.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `pr` | always |  | the PR's URL |
| `approved` | always |  | the commit you approved |
| `base` | always |  | the base's commit merged in |

## `merged`

A delivery's PR was first seen merged. Since 2026-11-23.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `by` | always |  | who merged it, or `someone` |
| `approved` | always |  | whether it had an approval |
| `head` | sometimes | 2026-11-30 | the PR's last commit, empty if GitHub didn't say |
| `merged_at` | sometimes | 2026-12-01 | when GitHub says it merged, in epoch seconds, null if unknown |
| `ready_at` | sometimes | 2026-12-01 | when it was last marked ready, in epoch seconds, null if unknown |
| `commit` | sometimes | 2026-12-01 | the merge commit, empty if GitHub didn't say |
| `changed` | sometimes | 2026-12-01 | lines changed since the first handover, 0 for none, null if it couldn't be measured |

## `move_failed`

The ticket couldn't be moved to match its run. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `move` | always |  | where it was to go |
| `reason` | always |  | why, as text |
| `stage` | older lines |  | where it was to go, before `move` |

## `not_asked`

A learn sweep's proposal wasn't backed by the rounds it gathered, so it was dropped without asking you. One you had approved that your guidance had the agent change stops the run instead, and one it added is skipped and listed as left alone. Since 2026-12-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `what` | always |  | what it would have done |
| `why` | always |  | its reason |
| `decided` | sometimes | 2026-12-13 | your answer, `do` or `guide`, where you had given one |

## `noticed`

Someone else acted on a PR you're reviewing. Since 2026-11-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `what` | always |  | a list of what they did |

## `offline`

gh couldn't reach GitHub after a few tries, so the step stays where it was for the next tick. Since 2026-12-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `reason` | always |  | why, as text |

## `parked`

A run stopped because something went wrong, or your no at a gate left it nowhere to go. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | why, as text |
| `yours` | sometimes | 2026-12-13 | whether your no at a gate stopped it |

## `passed`

A stopped step was taken as good enough by hand. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `note` | always |  | what you wrote with it, which may be empty |

## `placed`

You approved an analysis report, which settled where it goes. Since 2026-12-19.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `places` | always |  | the places, one text each, empty for the ticket alone |
| `changed` | always |  | true where your go named other places than the report proposed |

## `posted`

A review was posted to its PR. Since 2026-11-01.

## `pr_body_updated`

A new PR description a reply run drafted went out on your go, before its replies. Since 2026-12-06.

## `premise_checked`

A diagnostic run after two fixes failed on one premise was checked, before any third fix. Since 2026-12-13.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `supported` | always |  | whether the fix went ahead |
| `reason` | always |  | why, from the judge or workshop's own check |

## `premise_compared`

The premises of a step's last two failed fixes were compared. Since 2026-12-13.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `same` | always |  | whether they match, so a diagnostic comes first |

## `prepared`

A talk to prepare a ticket ended. Since 2026-11-01.

## `profiled`

A delivery was given its profile cell, which sets its steps, models, effort, round cap and budget. A run on the PR of a delivery logs the same size and risk, with no cell. Since 2026-12-15.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `cell` | always |  | the cell, such as `S-low`, empty when the repo's own `pipeline` ran and on a run on a PR |
| `size` | always |  | `S`, `M` or `L`. Older lines can be empty |
| `sized_by` | always |  | `prepare` where you chose it at prepare, `ai` where a read did, `label` from the ticket's size label. Older lines can say `default`, where there was no choice and no label |
| `risk` | always | 2026-12-15 | `low`, `medium` or `high`. Older lines can be empty |
| `rated_by` | always | 2026-12-15 | as `sized_by`, for the risk |
| `decided` | always |  | `workshop` for its own cell, `repo` for one the repo replaced, `pipeline` where no cell did, as with the repo's own `pipeline` or a run on a PR |
| `floor` | always | 2026-12-15 | the cell the ticket asked for as its `profile-floor`, empty with none. `cell` is where the run landed |

## `proof`

The proof step checked the builder's acceptance criteria, and for a bug ran its regression test. Since 2026-12-13.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `bug` | always | 2026-12-13 | whether the ticket is a bug |
| `unverified` | always |  | how many criteria the builder couldn't check |
| `skipped` | always | 2026-12-13 | true when a bug's test didn't run, as the repo has no `test` command |
| `base` | always | 2026-12-13 | the test's exit code over the base, or `timeout`, empty if it didn't run |
| `head` | always | 2026-12-13 | its exit code with the change, or `timeout`, empty if it didn't run |
| `hidden_failed` | sometimes | 2026-12-17 | how many hidden acceptance tests failed, 0 where none ran |

## `published`

A publisher posted an approved analysis report to a place you confirmed. Since 2026-12-19.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `place` | always |  | the place as confirmed, `<publisher>: <where>` |
| `publisher` | always |  | the publisher's name |
| `link` | always |  | the link it gave back |

## `pushed`

Workshop pushed fixes to a run's PR. A CI or conflict fix has the three fields. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `issue` | sometimes | 2026-11-30 | `ci` or `conflict` |
| `commit` | sometimes | 2026-11-30 | the head it pushed |
| `undo` | sometimes | 2026-11-30 | the commands that revert what it pushed, newest first, empty if the branch's old head isn't known |

## `quarantined`

A ticket failed `quarantine_after` runs in a row, so it was labelled to keep it from being run again. Since 2026-12-13.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `runs` | always |  | how many failed in a row |
| `reasons` | always |  | a list of why each one stopped, oldest first |

## `queued`

A talk about a ticket settled its place in the queue, or took it out. Since 2026-11-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `place` | always |  | `out`, or the place agreed as text, counted from 1 |

## `rated`

A ticket was given a risk as its preparing began, or a read rated it. Since 2026-12-15.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `risk` | always |  | `low`, `medium` or `high` |
| `by` | always |  | `you` when you chose it or passed a flag, `label` from the ticket's label, `ai` when a read chose it. Older lines can say `default`, where there was no choice and no label |
| `suggested` | always |  | the risk suggested to you, empty if none |

## `ready`

You marked a draft PR ready for review. Since 2026-10-31.

## `reconcile_answered`

You applied or skipped a card that proposes a note for a sibling's ticket. It is logged on the sibling. Since 2026-12-17.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `card` | always |  | the card's number |
| `state` | always |  | `applied` or `skipped` |

## `reconciled`

A part of a workstream merged, and one look at what it changed for the others was settled. Since 2026-12-17.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `entries` | always |  | the entries it added to the record's log |
| `cards` | always |  | the cards it made for siblings |

## `refused`

An agent asked a question after the settings refused it a command. Since 2026-12-03.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step that asked |
| `commands` | always |  | the first line of each refused command |

## `rejected`

You said no at a gate. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `note` | always |  | what you wrote with it, which may be empty |

## `released`

The run that got a ticket quarantined was dropped by you or finished, so the quarantine was lifted. Since 2026-12-13.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | why, as text |

## `reopened`

A merged PR's ticket was seen open again within 14 days, after being seen closed. Since 2026-12-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `pr` | always |  | the PR's URL |

## `replied`

Your replies went out to a PR's comments. Since 2026-11-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `replies` | always |  | how many have gone out |

## `report_failed`

A comment couldn't be posted on the ticket or PR. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | why, as text |

## `rerequest_failed`

Asking for another review after your replies failed. Since 2026-11-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | why, as text |

## `rerequested`

Those who asked for changes were asked to review again, after your replies, or on your go along with those a push cost an approval. Since 2026-11-01.

## `restacked`

A stacked branch was moved to follow the one below it. Since 2026-11-23.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `onto` | always |  | the branch it moved onto, or tried to |
| `below` | always | 2026-12-17 | the key of the layer it sat on |
| `was` | always | 2026-12-17 | the commit of that layer it sat on |
| `now` | always | 2026-12-17 | the commit it moved, or tried to move, onto |
| `merged` | always | 2026-12-17 | whether that layer had merged |
| `head` | always | 2026-12-17 | the branch's own head after the move |

## `resumed`

A parked run was set going again. Since 2026-10-31.

## `retried`

A stopped step was set to run again. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `note` | always |  | what you wrote with it, which may be empty |

## `reverted`

A merged PR was reverted on its base within 14 days. Since 2026-12-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `pr` | always |  | the reverted PR's URL |
| `commit` | always |  | the first commit that reverts it |

## `review`

A run's review was loaded into hunk. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `notes` | always |  | notes placed on the diff |
| `outside` | always |  | notes that fit no line of it |

## `review_failed`

hunk couldn't be opened or loaded. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | why, as text |

## `review_skipped`

A read-only step was skipped, as nothing had changed since it last passed. Since 2026-12-06.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `head` | always |  | the commit it would have reviewed |

## `rework`

Your self-review sent the run back: changes you agreed there to build, or `reject --to` to a step you chose. Since 2026-11-22.

## `rule_retried`

A retry rule took a step's stop, or reran its flaky checks, so it didn't reach you or the lead agent. Since 2026-11-30.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `rule` | always |  | the rule's name |
| `reason` | always |  | the stop's words, or the names of the flaky checks |
| `until` | sometimes |  | when it tries again, 0 for at once, or for CI pending when the longer watch ends, in seconds since 1970. Not on a flaky check |

## `scored`

A scorer graded a sampled delivery. Nothing acts on it. Since 2026-12-14.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `scorer` | always |  | the scorer's name |
| `target` | always |  | the step it graded, or `run` for the whole run |
| `label` | always |  | the label it gave |
| `score` | always |  | that label's score |
| `passed` | always |  | whether the score reached the pass mark |
| `step_model` | always |  | the model of the graded step's last round, `implement`'s for a whole run, empty if not recorded |
| `week` | always |  | the ISO week the delivery finished, such as `2026-W50` |

## `send_back_cause`

Why work came back: the causes you chose for a self-review send-back, or the ones read from the findings of a reviewer or Copilot that sent it back. Since 2026-12-20.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `source` | always |  | `self-review`, `ai-review` or `copilot` |
| `causes` | always |  | a list from `missed requirement`, `wrong approach`, `tests`, `scope`, `style or conventions`, `docs` and `other` |

## `sent_back`

A step's verdict, or your `reject --to` or `retry --to`, sent the work back to an earlier step. Since 2026-11-08.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step it went back to |
| `by` | always |  | the step that sent it, the gate you rejected at, or `self-review` |
| `verdict` | always |  | what that step said, `REJECTED` for your no |

## `settings_restored`

An agent changed the checkout's local Claude settings, and workshop put them back. Since 2026-11-28.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `copy` | always |  | where the changed file was kept, empty if it had been deleted |

## `shadow`

What an automatic approval would have decided at a gate or at handover. A gate has only the first four fields and `size`. Since 2026-11-30.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the gate's id, or `handover` |
| `verdict` | always |  | `passes` or `asks` |
| `why` | always |  | a list of every reason it asks |
| `source` | always |  | `ticket`, or the sweep that filed the ticket |
| `score` | sometimes |  | the diff's risk score |
| `percentile` | sometimes |  | the share of past scores at or below it, null with too few |
| `past` | sometimes |  | how many past scores that's out of |
| `files` | sometimes |  | how many files changed |
| `lines` | sometimes |  | lines added and deleted |
| `never_auto` | sometimes |  | the changed files that always ask |
| `reviewer` | sometimes |  | the AI reviewer's `risk`, `safe` categories and `confidence`, null without them |
| `head` | sometimes |  | the commit it judged |
| `size` | sometimes | 2026-11-30 | `S`, `M` or `L` as chosen at prepare, empty if none was |

## `signed_off`

A section you agreed was written on the ticket. Since 2026-11-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `section` | always |  | the section's heading |

## `sized`

A ticket was given a size as its preparing began, or a read sized it. Since 2026-11-30.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `size` | always |  | `S`, `M` or `L` |
| `by` | always |  | `you` when you chose it or passed a flag, `label` from the ticket's label, `ai` when a read chose it. Older lines can say `default`, where there was no choice and no label |
| `suggested` | always |  | the size suggested to you, empty if none |

## `skipped`

You said no to a sweep's proposal. Since 2026-11-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `proposal` | always |  | the proposal's number in its run, from 1 |
| `proposals` | older lines |  | a list, before proposals were decided one at a time |

## `spent`

What a round of an agent step, your talk with a draft's agent in self-review, a lead agent's or a reconcile look, a chat call, a check of a review's findings, a judging of fix premises or a scorer's grade used. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id, `self-review`, `lead`, `workstream-lead`, `score`, `publish` for an agent publisher, or a chat call's name |
| `turns` | always |  | the agent's turns |
| `model` | always | 2026-11-01 | the model most turns used, empty if there were none |
| `tokens_in` | always |  | input tokens, cache writes and reads included |
| `tokens_out` | always |  | output tokens |
| `minutes` | always |  | how long it took |
| `usd` | always |  | API-equivalent dollars, null when unpriced |
| `asked` | sometimes |  | whether an agent step's round stopped to ask you something |
| `cache_write_5m` | sometimes | 2026-11-28 | input tokens written to the 5-minute cache |
| `cache_write_1h` | sometimes | 2026-11-28 | input tokens written to the 1-hour cache |
| `setup_tokens` | sometimes | 2026-11-28 | the first turn's input of a new agent: a `fresh` step's, or the shared agent in the round that started it |
| `peak_context` | sometimes | 2026-12-16 | the largest input to any one turn of an agent step's round, cache writes and reads included, subagents' turns left out |
| `launch` | sometimes | 2026-12-06 | `trimmed` when the agent started with a launch profile: only the step's tools, no connectors it didn't name, skills only where used, no auto-memory |
| `models` | sometimes | 2026-11-29 | every model a chat call, a lead agent's look or a finding check used |
| `check` | sometimes | 2026-12-07 | `true` for the check of a review's blocking findings a judging of fix premises or a scorer's grade, none of which is a round of a step |
| `scorer` | sometimes | 2026-12-14 | the scorer whose grade this paid for |

## `split`

A design that needs more than one PR filed a ticket for each of the rest. Since 2026-11-22.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `parts` | always |  | their keys, in build order |

## `stalled`

A working agent made no commit for `stall_minutes`, so the board marks the run. It logs once for each stall and never stops the run. Since 2026-12-21.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `minutes` | always |  | the `stall_minutes` setting |

## `step`

A step started or ended. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `state` | always |  | `running` or `done` |
| `verdict` | sometimes |  | how it ended, which may be empty |
| `usage` | sometimes |  | the usage limits as they stood, by window |
| `pr` | sometimes |  | the PR's URL, from the step that opens it |
| `peak_context` | sometimes | 2026-12-16 | the largest `peak_context` of an agent step's rounds, on `done` |

## `swept`

A scheduled look at a repo ended. Since 2026-11-01.

## `thread_held`

The watch stopped answering one thread on a PR. Since 2026-12-04.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `thread` | always |  | `pr` for the PR's own comments, else the id of the thread's first comment |
| `reason` | always |  | `three tries` or `needs you` |

## `tidied`

A finished run's worktree and workspace were removed. Since 2026-11-01.

## `unanswered`

herdr gave no answer about an agent or its pane, which is not a death, so the step stays where it was for the next tick. Since 2026-12-17.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `reason` | always |  | why, as text |

## `unparked`

A run parked on a prompt in its agent's pane went on by itself, as the agent had since finished its step. Since 2026-12-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `step` | always |  | the step's id |
| `reason` | always |  | why it had parked |

## `unresolved`

A tick found a host that doesn't resolve, so it did nothing, or found that names resolve again. Logged when that changes, not every tick. Since 2026-12-14.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | which hosts and nameservers, empty once names resolve again |

## `waiting`

A run stopped for you as planned, at a gate or with a question. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | what it asks |

## `watch_read`

What the PR watch read from GitHub for a repo in about an hour of ticks. Since 2026-12-08.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `ticks` | always |  | how many ticks had a watched PR |
| `calls` | always |  | the GitHub reads the watch made in them, batched queries included |
| `fell_back` | always |  | the ticks whose batched query failed, so each PR was read on its own |

## `watch_stopped`

The watch on a delivery's PR ended. Since 2026-11-30.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `reason` | always |  | `merged`, `closed`, `dropped`, `removed`, `turned off` or `days up` |

## `watching`

The watch began on a delivery's PR, or began again after it was turned off. Since 2026-11-30.

## `worktree`

A run got its worktree. Since 2026-10-31.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `path` | always |  | the folder |

## `worktree_gone`

A run's worktree was removed under it, so workshop made it again. Since 2026-12-01.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `path` | always |  | the folder that had gone |

## `write_dropped`

A pending ticket write was dropped, as its run's file had gone. Since 2026-12-07.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `write` | always |  | `comment` or `move` |

## `write_gave_up`

A ticket write failed too often, so it's no longer retried each tick and you were told. Since 2026-12-07.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `write` | always |  | `comment` or `move` |
| `tries` | always |  | how often it was tried |
| `reason` | always |  | why, as text |

## `write_retried`

A pending ticket write landed on a retry. Since 2026-12-07.

| Field | When it's there | Since | What it holds |
|---|---|---|---|
| `write` | always |  | `comment` or `move` |
| `tries` | always |  | failures before it landed |
