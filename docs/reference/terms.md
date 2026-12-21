---
type: Reference
title: "Terms"
description: "Every term workshop uses, and what each means: its words, steps, statuses, commands and events."
tags: ["terms"]
status: draft
---
Rewrites of the docs keep these words as written.

## Terms

| Term | Means |
|---|---|
| Pipeline | The ordered steps a run follows, in a TOML file |
| Stage | A group of steps, such as Build, and nothing else |
| Step | One piece of work in a pipeline, by an agent, a person or workshop |
| Round | One attempt at a step. A failed review sends the work round again |
| Status | One word per row. Waiting on you, what you do: `fix`, `decide`, `check`, `merge`, `respond` or `review`. Otherwise `working` with an agent, `waiting` on people, or how it ended: `merged`, `closed`, `dropped` or `done` |
| Column | Where a ticket sits on Backlog: New, Planned, Designed or Queued |
| Move | What workshop does to the ticket as a run goes on: `working`, `blocked`, `review`, `approved` or `merged` |
| Self-review | You reading the change in hunk, before anyone else sees it |
| Peer review | Other people reviewing the PR |
| QA | The `qa` step: the repo's own tests, run as a command |
| AI review | The `ai-review` step: a fresh agent checks the work before you see it. Only a blocking finding sends it back, and a call only you can make stops the run |

### Words of a run

| Term | Means |
|---|---|
| Run | One ticket or PR going through a pipeline, from claim to landing |
| Ticket | A unit of work on the backlog, in Jira or GitHub |
| Delivery | A run that builds a ticket into a PR |
| Backlog | Where tickets wait and are prepared before a run claims them |
| Needs you | The group of runs that wait on a person |
| With agents | The group of runs an agent is working on |
| With people | The group of runs that wait on others, such as reviewers |
| Done lately | The group of runs that ended recently |
| Now | The tab of the board that lists all that needs you, across tabs |
| Tab | One view of the board: Now, Backlog, Delivery, Review, Operate and Usage |
| Board | The terminal view where you answer runs, opened with `prefix+shift+b` |
| Claim | A run starts and takes its ticket or PR |
| Tick | One pass of the timer: it moves every run on and may start one ticket |
| Go | Your yes. A go on a merge or a draft lets workshop act |
| Gate | A stop where a person must say yes or no before the run goes on |
| Hold | A reason a run or ticket is kept back, such as usage limits or `max_waiting` |
| Park | Stop a run because something went wrong, or a no left it nowhere to go |
| Parked | A run that was stopped by a park |
| Pass | Take a stopped step as good enough, and go on without running it again |
| Retry | Run a stopped step again, with guidance if given |
| Resume | Set a parked run going again |
| Send back | Return the work to an earlier step, by a verdict or by `reject --to` |
| Rework | Changes you agreed in self-review, built before the draft comes back |
| Drop | End a stopped run without finishing it. The worktree and branch stay |
| Land | A run's PR closes or merges with nothing left to follow |
| Quarantine | Keep a ticket from starting after runs of it failed in a row |
| Sweep | A scheduled look at a repo that proposes tickets or decisions |
| Cell | The size and risk pair of a ticket, such as `M-low`, that sets its steps, models and budget |
| Profile | The settings a cell gives a run: steps, models, effort, round cap and budget |
| Size | How big a ticket is: S, M or L |
| Risk | How much a ticket can hurt if wrong: low, medium or high |
| Lead | The lead agent: it answers a run's question from your standing decisions |
| Workstream | A group of tickets that make up one piece of work, with its own lead |
| Standing decision | An answer of yours kept in `workflow.md` for the lead agent to reuse |
| Reconcile | Check what a merged part of a workstream changed for the open parts |
| Drafted | A PR that opened as a draft, or a plan an agent wrote for you to mark up |
| Draft | A PR not yet marked ready for review |
| Ready | A PR marked ready for review |
| Green | Every check on a PR passes |
| Red | A check on a PR fails |
| Verdict | The last line of an agent's report, such as `READY` or `BLOCKED`, that tells workshop what to do next |
| Brief | The five lines an agent writes for you: what, why, background, bottom line and the ask |
| Handover | The summary of a run's work and what to check, given to you at its end |
| Report | What a step writes for the run, with its verdict on the last line |
| Finding | A fault or note the reviewer raises. Its kind is `blocking` or `note` |
| Blocking | A finding that sends the work back |
| Note | A finding that changes nothing in behaviour and sends nothing back |
| Departure | A place the builder knowingly left a standard, the task list or the surrounding code, with its reason |
| Standards | The short list of rules a change is judged by |
| Premise | The cause a failed fix blamed. Two fixes with the same premise reset the diagnosis |
| Watch | Workshop's look at a delivery's PR for CI, conflicts and comments until it ends |
| Hunk | The diff viewer where you review a change with the agent's notes |
| Worktree | The linked checkout a run works in |
| Workspace | The herdr workspace a run lives in |
| Scorer | A grader that scores a sample of delivered work, to show drift |
| Shadow verdict | What an automatic approval would have decided, logged and acted on by nothing |
| Auto-approve | A repo setting that lets workshop approve and merge without you, when eligible |
| Follow-up | A Jira ticket for work left out of a run |

### Steps

| Term | Means |
|---|---|
| `tasks` | An agent plans the work as a task list, with its goal, limits and done lines |
| `approve` | A gate where a person approves the tasks before anything is built |
| `acceptance-tests` | An agent writes hidden tests from the plan, kept from the builder |
| `implement` | A fresh agent builds the task list and writes the PR description |
| `qa` | The repo's own checks, run as a command |
| `evidence` | An agent runs the app to show the change working |
| `proof` | Checks the builder's acceptance-criteria table, and for a bug a regression test that fails then passes |
| `ai-review` | A fresh agent reviews the work before you see it |
| `security` | An agent reviews the change for security faults |
| `pr-text` | An agent writes the PR title and description |
| `open-pr` | Opens the draft PR |
| `ci` | Pushes the branch and waits for green checks on the draft |
| `copilot` | Asks Copilot to review the draft and sends its open threads to the builder once |
| `reply` | An agent answers the comments on your own PR |
| `requirements` | A talk with a fresh agent that settles what a ticket must do |
| `design` | A talk with a fresh agent that settles how a ticket is built |
| `grill-plan` | A talk that asks you questions one at a time to settle a plan |
| `draft-plan` | The same plan as a draft you mark up, with one revision and your go |
| `queue` | A talk that settles where a ticket goes among the queued ones |
| `investigate` | A read-only agent reads the sources for an analysis ticket |
| `write-up` | An agent writes `report.md` for an analysis ticket |
| `report-review` | A fresh agent checks each claim of a report against its source |
| `sweep` | An agent looks at a repo and proposes tickets or decisions |
| `decide` | A gate where you answer a sweep's proposals one at a time |
| `logs` | Runs the repo's `logs` command for the `logs` sweep |
| `fix-ci` | An agent finds why your PR's CI fails and fixes it |
| `fix-conflict` | An agent merges the base into your conflicting PR |

### Stages

| Term | Means |
|---|---|
| Capture | An idea becomes a ticket |
| Prepare | A talk settles a ticket's size, risk and plan |
| Queue | A ticket takes its place among those agents pick up |
| Build | Agents plan and build the work |
| Test | Checks run and proof holds the builder to its table |
| Self-review | You read the draft in hunk and talk it through with the agent |
| Team review | The PR is marked ready for reviewers |
| Deploy | The PR merges, and the ticket moves with its environment |
| Analysis | A ticket with the `analysis` label ends in a report, not a PR |
| Maintain | Scheduled sweeps look at what keeps failing or ageing |
| Operate | The tab for merged work and sweeps |

### Statuses and columns

| Term | Means |
|---|---|
| `fix` | Something went wrong and you must read why, then choose |
| `decide` | It stopped as planned, and waits for your decision |
| `check` | An agent's work waits for your check |
| `merge` | Your PR is approved and waits for you to merge it |
| `respond` | Your PR has comments or changes requested |
| `review` | Someone's PR needs your review |
| `working` | An agent is at work |
| `waiting` | The run waits on people |
| `merged` | The PR merged |
| `closed` | The PR closed without a merge |
| `dropped` | You ended the run |
| `done` | The run finished with nothing left |
| `in review` | The one line Delivery keeps for a PR on the Review tab |
| `preprod` | A merge to `dev` or `preprod` |
| `in prod` | A merge to `main` or `master`, which closes the ticket |
| New | A ticket column: no talk yet |
| Planned | A ticket column: the requirements talk is done |
| Designed | A ticket column: the design is agreed |
| Queued | A ticket column: ready for an agent to take |

### Commands

| Term | Means |
|---|---|
| `workshop tick` | Moves every run on, then starts one ready ticket if there is room |
| `workshop start` | Starts the tickets you list now |
| `workshop status` | Lists every run, and what is skipped or held |
| `workshop needs-you` | Lists the runs that wait on you |
| `workshop explain` | Shows one run in detail |
| `workshop resume` | Tries a stopped run's step again |
| `workshop review` | Opens a finished run in hunk |
| `workshop pr-context` | Writes the checks, threads and comments of a PR to the run folder |
| `workshop merge` | Merges your PRs one after another, each at its approved commit |
| `workshop merge-cancel` | Ends a go that a merge waits on |
| `workshop merge-after` | Sets what must be true before a PR merges |
| `workshop follow-up` | Files a Jira ticket for work left out of a run |
| `workshop ci` | Starts the repo's CI command on the pushed branch |
| `workshop prepare` | Talks a ticket through and writes what you agreed to it |
| `workshop sample` | Saves one reading of usage |
| `workshop update` | Moves the installed workshop to the tip of `main` |
| `workshop finish` | Ends a review from its workspace |
| `workshop approve` | Says yes at a gate |
| `workshop reject` | Says no at a gate, with a note and optionally `--to` a step |
| `workshop answers` | Lists every answer you gave a run |
| `workshop reconcile` | Lists, applies or skips the notes proposed for open parts of a workstream |
| `workshop workstream` | Turns a workstream's lead on or off, or opens a session on it |
| `workshop decisions` | Lists the standing decisions the lead proposes, to keep or refuse |
| `workshop keep` | Keeps an answer as a standing decision |
| `workshop answer` | Answers an agent's question |
| `workshop retry` | Runs a stopped step again |
| `workshop pass` | Accepts a stopped step and moves on |
| `workshop drop` | Ends a stopped run |
| `workshop tidy` | Tries again to remove the worktree of a landed run |
| `workshop fix-ci` | Fixes your PR's failing CI |
| `workshop fix-conflict` | Merges the base into your conflicting PR |
| `workshop list` | Lists ready tickets |
| `workshop schedule` | Shows, sets or stops the tick timer |
| `workshop stats` | Shows tokens, cost, first-pass rates, send-backs and stops |
| `workshop reset-auto` | Starts a source's auto-approve record again. Yours alone |
| `workshop refresh` | Reads ticket comments on stopped runs and saves the snapshots |
| `workshop board` | Opens the board |
| `workshop doctor` | Finds what would stop a run |

### Events

Each event is a type in `events.jsonl`. [Events](events.md) holds the fields of each.

| Term | Means |
|---|---|
| `adrs_written` | Glossary entries and decision records were committed before the build |
| `after_merge` | A merged PR sent its run back to make checks after the merge |
| `answered` | A run's question was answered |
| `approvals_lost` | A push cost a PR an approval |
| `approved` | You said yes at a gate |
| `auto_reset` | You reset a source's auto-approve record |
| `budget` | A run passed a budget, or you carried on from a budget stop |
| `check_failed` | Something workshop tried between steps failed, and the run carried on |
| `checked` | A review's blocking findings were checked against the code |
| `checkout_left` | A main checkout was left behind GitHub |
| `checkout_moved` | A main checkout was fast-forwarded to GitHub |
| `ci_started` | The repo's CI command started checks on a draft |
| `claimed` | A run started and took its ticket or PR |
| `claimed_review` | You marked a review as yours |
| `committed` | Workshop looked at what the branch's commits hold |
| `conflict` | A stacked branch hit a conflict, so an agent step was added |
| `correction` | A learn sweep's guard proposal was put to you, or answered |
| `created` | A sweep's agreed proposal filed a ticket |
| `decision_kept` | A standing decision was kept, written or removed |
| `deployed` | A merged PR was first seen in an environment |
| `discarded` | A read-only step changed files, so workshop put them back |
| `dropped` | A stopped run was ended |
| `files_outside_plan` | A split part's PR changed files outside its plan |
| `finding` | A review finding got its outcome |
| `finished` | A run delivered its PR or posted its report |
| `follow_up_filed` | A follow-up ticket was filed in Jira |
| `followed_up` | A fix merged soon after a PR it mentions |
| `green` | A CI fix saw its checks pass |
| `guided` | You told a run what to do |
| `held` | Usage limits began or stopped holding a run's next step |
| `hidden_touched` | An agent reached the hidden tests |
| `hooks_accepted` | You retried a run parked over changed hooks |
| `intervened` | You did something to a run |
| `kept_worktree` | A finished run's worktree stayed, as it holds work |
| `landed` | A run's PR closed or merged with nothing left to follow |
| `later` | A step asked to run again after a wait |
| `lead_answered` | The lead answered a question from your standing decisions |
| `lead_left` | The lead looked at a stopped run and left it for you |
| `lead_retried` | The lead retried a stopped step |
| `left_alone` | A sweep's proposal was not acted on |
| `merge_held` | A go on a merge ended without a merge |
| `merge_order` | You set or cleared the order a PR waits for |
| `merge_refused` | A PR was not merged, as its head moved past the commit you saw |
| `merge_updated` | A PR was brought up to date, and its merge waits for checks |
| `merged` | A delivery's PR was first seen merged |
| `move_failed` | The ticket could not be moved to match its run |
| `not_asked` | A learn proposal the rounds did not back was dropped |
| `noticed` | Someone else acted on a PR you review |
| `offline` | `gh` could not reach GitHub, so the step waits for the next tick |
| `parked` | A run stopped for a fault, or a no left it nowhere to go |
| `passed` | A stopped step was taken as good enough by hand |
| `placed` | You approved an analysis report, which settled where it goes |
| `posted` | A review was posted to its PR |
| `pr_body_updated` | A new PR description went out on your go |
| `premise_checked` | A diagnostic run after two failed fixes was checked |
| `premise_compared` | The premises of two failed fixes were compared |
| `prepared` | A talk to prepare a ticket ended |
| `profiled` | A delivery was given its cell |
| `proof` | The proof step checked the acceptance criteria |
| `published` | A publisher posted an approved report |
| `pushed` | Workshop pushed fixes to a run's PR |
| `quarantined` | A ticket was kept from starting after failed runs |
| `queued` | A talk settled a ticket's place in the queue |
| `rated` | A new ticket was given a risk |
| `ready` | You marked a draft PR ready |
| `reconcile_answered` | You applied or skipped a reconcile card |
| `reconciled` | A look at what a merged part changed for the others was settled |
| `refused` | An agent asked a question after settings refused it a command |
| `rejected` | You said no at a gate |
| `released` | A quarantine was lifted |
| `reopened` | A merged PR's ticket was seen open again |
| `replied` | Your replies went out to a PR's comments |
| `report_failed` | A comment could not be posted |
| `rerequest_failed` | Asking for another review failed |
| `rerequested` | Reviewers were asked to review again |
| `restacked` | A stacked branch was moved to follow the one below it |
| `resumed` | A parked run was set going again |
| `retried` | A stopped step was set to run again |
| `reverted` | A merged PR was reverted soon after |
| `review` | A run's review was loaded into hunk |
| `review_failed` | hunk could not be opened or loaded |
| `review_skipped` | A read-only step was skipped, as nothing had changed |
| `rework` | Your self-review sent the run back |
| `rule_retried` | A retry rule took a step's stop |
| `scored` | A scorer graded a sampled delivery |
| `sent_back` | The work was sent back to an earlier step |
| `settings_restored` | Workshop put back settings an agent changed |
| `shadow` | What an automatic approval would have decided |
| `signed_off` | A section you agreed was written on the ticket |
| `sized` | A new ticket was given a size |
| `skipped` | You said no to a sweep's proposal |
| `spent` | What a round, talk or check cost |
| `split` | A design needing several PRs filed a ticket for each of the rest |
| `step` | A step started or ended |
| `swept` | A scheduled look at a repo ended |
| `thread_held` | The watch stopped answering one thread |
| `tidied` | A finished run's worktree and workspace were removed |
| `unanswered` | herdr gave no answer about an agent or its pane |
| `unparked` | A parked run went on by itself |
| `unresolved` | A tick found a host that does not resolve, or that resolves again |
| `waiting` | A run stopped for you as planned |
| `watch_read` | What the watch read from GitHub for a repo |
| `watch_stopped` | The watch on a delivery's PR ended |
| `watching` | The watch began on a delivery's PR |
| `worktree` | A run got its worktree |
| `worktree_gone` | A run's worktree was removed under it, so workshop made it again |
| `write_dropped` | A pending ticket write was dropped |
| `write_gave_up` | A ticket write failed too often, so it is no longer retried |
| `write_retried` | A pending ticket write landed on a retry |
