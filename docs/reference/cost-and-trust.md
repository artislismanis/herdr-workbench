---
type: Reference
title: "Cost and trust"
description: "What a run costs, the shadow verdict, auto-approve eligibility and the scorers."
tags: ["cost", "trust", "scorers"]
status: draft
---
## Cost

Each agent step records its turns, tokens, minutes and API-equivalent dollars, read from Claude Code's transcripts. It records its peak context too: the largest input to any one turn, cache writes and reads included, from the step's own sessions and not its subagents'. It's a token count, not a share of the model's window. A step's `done` event has the largest of its rounds, and a step that ran no agent has none. `workshop explain` shows them, the work item gets the summary with the draft PR, and `workshop stats` adds them up across runs. Your talk with the agent in your-review is costed as a `your-review` round when the draft leaves you: a rework, the PR opening, or it merging or closing. It counts against the budget like any round. `workshop stats --by-arm` splits cost by the arm of a [trial](../../plugins/workshop/workshop/features/trial.md). `--by-version` splits it by [version](../../plugins/workshop/workshop/features/versions.md). After a restart the summary's total covers every attempt, and a line below it gives this attempt's spend, which is what the budget counts. On a subscription the dollars aren't a bill, they're for comparing steps. Prices live in `workshop/cost.py`, and a model not listed there shows as unpriced.

All of this comes from `~/.local/state/workshop/events.jsonl`, one JSON object a line. `workshop events` lists each event and its fields, and workshop refuses to log one that isn't there or lacks a field it must have. For your own questions, use `jq` or DuckDB, such as `duckdb -c "select type, count(*) from read_json_auto('~/.local/state/workshop/events.jsonl') group by 1"`. A new event goes in the file of its feature: see [Events](events.md).

`max_usd` in the config limits what one run spends, in the same dollars. Where it isn't set, a work item delivery gets the budget of its profile cell (see Pipelines). So does a CI fix whose cell has an effort ladder. Nothing else has one. Set it at the top level, or in a repo's table, which wins, with 0 turning it off for that repo. Either beats the cell's. Each run counts from when it was claimed, so `--restart` and a new sweep or re-review start at nothing. Preparing, reviews and sweeps are runs too, and a work item's preparing has a budget of its own, which the table doesn't set. The Operator's looks at a run count towards it. A [scorer's](#scorers) grades don't.

- At 80% you get one notification with the spend by step, and the run carries on.
- At 100% the run is `held`, with the spend by step. `a` on the board offers to carry on with another `max_usd` or to run the step again, and `d` drops it. Raising `max_usd` applies to a run already going, from the next step it finishes.
- `budget_stop = false` turns that stop into a second notice, and the run carries on. A repo's table beats the top level.
- It's checked as each agent step finishes, so one long step can pass the budget before the run stops. Workshop also checks it before a build takes a rung of its [effort ladder](../../plugins/workshop/workshop/features/ladder.md#the-budget). A talk with you is never stopped, only noticed, and nor is a run after its last step.
- Some spend isn't seen: a step that times out or whose agent goes records none, unless a rule starts it again, and a model with no price counts as 0, which the breakdown marks `plus unpriced`.

The run's detail on the board shows its spend against the budget, and the sidebar shows the spend.

`workshop stats --share [--since <date>]` writes one JSON file of counts, rates, medians and money, to carry from one machine to another, such as from a work instance to the repo where trials are written up. `stats --json` can't be shared, as it names repos and work items. The file holds no repo names, work item keys, titles, branches, paths, URLs, people or free text: repos are `repo-1`, `repo-2` and so on, in the order they first appear in the log, and a step, model, sweep or scorer that workshop doesn't ship reads as `other`. It goes in `shares/` under the state folder, named by the day, and its path is printed. A second export on the same day replaces it. `--since` takes a day such as `2026-12-01`, in UTC, and counts that day: a work item counts when it finished from then on, with all its spend, and stops, send-backs and the like by their own day. A `--since` that isn't a day, or comes without `--share`, is refused. **Read the file through before you share it**: a group with one work item in it shows that work item's cost. [docs/reference/field-stats.md](field-stats.md) explains each field and lists the exports that write-ups cite. Nothing is sent anywhere.

`workshop stats` also shows:

| Line | What it counts |
|---|---|
| First pass | Finished work items where no step ran twice. A round that stopped to ask you something doesn't count |
| First pass by the machine | Finished work items no step sent back on its own verdict, such as `ai-review`, `qa`, `ci` or `copilot`. Your feedback doesn't count against it |
| Sent back, by sender | Each time a step sent work back. `you` is your rejections at gates and the rework from your reviews, `send-to` included. Per work item divides by every work item with agent rounds, counting sweeps and runs on a PR |
| Average cost per work item | Delivery and preparing, shown apart, each over the work items finished |
| Rounds per work item | Agent rounds in delivery, per finished work item. The Operator's looks count, as do both halves of a round split by a question |
| Prepare cost by size | For each size, drafted and staged work items apart from talked ones and from drafts that became a talk, how many work items, what preparing one cost on average, the size and risk reads included, and how many had a `tasks` step end `BLOCKED`. The size is the last chosen at `p` or `workshop prepare`. `unsized` is a work item with preparing costs and no size chosen |
| Prepare cost by sub-topic depth | For each depth of a staged sub-topic, `light` and `explore`, how many sub-topics ran, and what one cost and took in agent minutes on average. A sub-topic run twice counts once. A `settled` one runs no step, so it has no line |
| Files outside a split's plan | Per split whose parts all have a count: the files its parts' PRs changed outside their `OWNS:` lines, added up, as the PRs were opened. The line gives the median and max over those splits, and is left out with none |
| Cost split by step | Rounds per work item × tokens per round (in and out) × price per million tokens, so a change in spend shows as more rework, more context or a dearer price. The price also moves with how much is read from the cache |
| Cache writes by step | The share of input written to the 5-minute and the 1-hour cache |
| Setup tokens by step | The first turn's input of a new agent, before it has done anything, as an average before and after the trimmed launch, such as `12,310 after (4)` |
| Peak context by step | How full each step's context got: the median and the largest of its peaks, in input tokens, and how many times the step ended with one. A shared agent's step includes what it held from earlier steps |
| PR watch, GitHub calls per tick | For each repo that watches, the ticks with a watched PR, the GitHub reads the watch made per tick, and the ticks that fell back to single reads. Logged about hourly |
| Findings by kind, by model, by month | What became of the review's findings (see Pipelines): each outcome's count, the share fixed, which is how often the review was right, and the share disputed or dropped, which is its noise. By the model that raised them, and the month they were settled |
| Scores, by repo, by step model, by week | Each [scorer's](#scorers) grades: how many, how many passed and the mean score. The week is the ISO week the delivery finished |
| Why runs stopped | By kind: login, budget, watch, conflict, round cap, time limit, command died, agent gone, quiet, deadline, question, Copilot, CI, setup, stack, safety, commit refused, push refused, report, proof, step failed, tool error, blocked, rejected, nothing to do, or other for a reason with no kind |
| [Denied calls](../../plugins/workshop/workshop/features/denied.md) | Calls a rule denied, by kind, tool and step, most first. A kind high on the list can point to harmless work being blocked |
| Interventions per work item | Each thing you do to a run: answer, retry, pass, drop, approve, reject, resume, talk, `--over-cap`, a work item run's `--restart`, and your review, once each time a draft is handed to you. Pushing fixes, marking ready or a rework counts only as that your-review, and only if it wasn't already counted. Posting, merging, keeping a decision, claiming, preparing and what you agree in a prepare talk don't count, nor does anything the Operator or workshop does. Over the work items with spend or an intervention since the first one was recorded |
| Where you stepped in | The five most frequent, by action and the step the run was at |
| Retried by rule, before reaching you | Stops a rule took and flaky checks it reran, by rule. It doesn't say whether the retry cleared them |
| Reviews skipped, nothing changed since they passed | Times a read-only step that passed, or can only say `READY`, was skipped in a delivery, by step. A skip logs no spend, so first-pass rates and rounds per work item don't change |
| Median wait on you | From a run stopping, or handing you its draft, to the first thing you did about it, in your working hours. A stop that cleared without you isn't counted. A wait wholly out of hours counts as 0, so those are also counted apart |
| Board figures | What you do on the board, from its own events: the seconds from a card opening to your answer, the seconds from the stop to your answer, the share of answers that took the first option (a card with only a talk is left out), reports opened per answered ask, the seconds to your first key or click in a session, and tabs visited per session. Each has the count it rests on. They count answers made on the board and none made elsewhere |
| Shadow false approvals | Runs the [shadow verdict](#shadow-verdict) would have passed that you changed, each named. Fix these before relaxing any rule |
| Shadow verdict by source | Handovers and gates apart: how many were judged, matched you, were false approvals, or asked where you changed nothing. Changed is a rejection at a gate. At handover it's a rework, a PR closed or a run dropped before the merge, or a merge at another commit than the one judged |
| Interventions an automatic approval would have saved | Your approvals and your-reviews where the verdict passed, by what and step |
| Rated risk against what review found | For each [risk](work-items.md#backlog) rated at prepare, the work items compared with what `ai-review` rated the change it passed, and how many matched, were rated too low (review found more risk) or too high. Each work item counts once, by its last passing review at handover, so after a rework that changed the scope, that's a different change from the one rated. `by default` is a work item nobody rated, which ran as low. `Rated, not yet reviewed` has no rating from review to compare: it's still running, its review didn't pass or gave none, or its pipeline has no `ai-review` step. Work items never rated aren't in it |
| Outcomes by month merged | One block for each month, in UTC, over the delivery PRs merged in it, so every line under it is about the same PRs. The first line has how many, and what each cost: delivering and preparing their work items, and the fix and reply runs on them. A work item that merged twice gives each round to the next merge after it, or else the last. Spend on work items that never merged isn't in it |
| Merged unchanged | PRs whose code didn't change between the first handover and the merge, and the median lines changed in the rest. A rework you agreed counts as change. The handover is moved onto the base the PR ended on, so a rebase or a merge of the base counts as nothing. The shadow lines compare commits instead, so a merge of the base reads as changed there. Not measured is a PR where moving it conflicts, where git or the log couldn't say, or that merged before this was recorded. A binary file counts as 1 line |
| Lead time, medians | Wall clock: from the work item being queued, or claimed where its source can't say, to the draft PR, to ready, to merged, and in all. Ready is the last time GitHub shows it marked ready, or else your marking it on the board. A PR missing one end of a leg is left out of that median |
| After merge | PRs whose `after-merge` checks failed, out of those that had checks, even if a later try passed. Then how many work items were reopened, how many PRs a fix followed, and how many were reverted, each within 14 days of the merge |
| [Lead cost per merged work item, by week merged](../../plugins/workshop/workshop/features/lead_cost.md) | What the Principal and the Leads cost for each work item merged that week, their subagents included. The week starts on Monday, in UTC |
| Send-backs per merged work item, by week merged | How often a step sent the work back for each work item merged that week. The week starts on Monday, in UTC. It counts every attempt at a merged work item and leaves out your own send-backs. Send-backs in reply and conflict runs aren't counted. Where a work item merged twice, a send-back goes to the next merge after it. One after the final merge goes to that merge |

Send-backs and stops count every run, finished or not. The weekly send-backs count merged work items only. The cache split and setup tokens leave out chat checks, the Operator's looks and rounds from before they were recorded. Peak context leaves out step ends from before 2026-12-16. Send-backs have only been recorded since 2026-11-08, so work items from before then can look better on first pass by the machine. Interventions and waits have only been recorded since 2026-11-29, so a work item already under way then counts only what you did afterwards.

For 14 days after a merge, a tick looks at most every 6 hours at what became of the PR, and logs `reverted`, `followed_up` or `reopened` once for each. A revert is a commit on the repo's `base` that names the merge commit or the PR, in the words git and GitHub write. A fix is another PR of the repo, merged in those days, that mentions the PR, or its GitHub work item, and has `fix`, `bug`, `hotfix`, `bugfix`, `regression` or `revert` in its title, so one that mentions neither is missed. Reopened is a work item seen open after it was seen closed, so a source that doesn't close a work item on merge shows none. The latest month is still inside its 14 days, so its after-merge line can only get worse.

## Shadow verdict

At each gate and at handover, workshop logs whether an automatic approval would have passed a work item's run or asked you, and why. At a gate nothing acts on it. At handover it acts only for a source that [auto-approve](#auto-approve-eligibility) covers. The handover shows only the diff's risk percentile against the repo's past runs, so the verdict doesn't colour yours. It passes a handover when no changed file is `never_auto`, the percentile is within the source's bar, 20 for a `deps`, `docs` or `backlog` sweep's work item and 5 otherwise, and the AI reviewer rates the risk low, every part in a safe category, with confidence 8 or more. A gate has no diff, so there a sweep's work item passes and yours asks. A work item [sized](work-items.md#backlog) M or L at prepare asks at handover too, as only S is a candidate, and one never sized is judged on the rest. The size is read from the log, so a label changed afterwards doesn't count, and the score doesn't change with it.

Files that set rules, check config, CI, auth, billing, migrations and workshop's own prompts and pipelines are always `never_auto`, and so is any file whose own or folder name holds `auth`, `login`, `session`, `permission`, `security`, `secret`, `crypto`, `jwt`, `oauth`, `token`, `password` or `credential`. Add your own rules in an `approvals.toml` beside the prompt folders: the first of `~/.config/workshop/repos/<repo>/`, `<repo>/.workshop/` and `~/.config/workshop/`. Every matching rule applies and the strictest wins, so a file can only tighten. `comments` is `never_auto` unless an `override` sets the bars a run must meet instead. Paths are globs from the repo's root, with `*` and `**`. A file that doesn't load means no pass.

```toml
[[rules]]
purpose = "Public API"
paths = ["src/api/**"]
verdict = "comments"
override = { percentile = 3, confidence = 9 }
```

### Auto-approve eligibility

`auto_approve = ["ticket", "deps"]` in a repo's table switches on automatic approval for those sources: `ticket`, or a sweep's name. It's off by default, `workshop doctor` fails on any other value, and it's read only from your own `config.toml`, so a repo can't switch itself on. `workshop stats` then says whether each source is eligible and why not. It takes all of:

- 20 judged shadow handovers, or 60 days in shadow with at least 10 judged
- false approvals in no more than 5% of them, counted as `stats` counts them
- no reverted PR
- no rejection of yours at a gate

A missed saving costs you time and never safety, so it never blocks. `stats` gives their count apart on the line for each source.

Workshop acts for a source that is on and eligible. It acts at the first handover of a claim in cell `S-low`. Where the shadow verdict passes, workshop marks the draft ready and sends you a notice. Hunk stays shut. The log holds `auto_approved` and no your-review of yours. You merge it yourself, and workshop turns on no auto-merge.

Each of these stops at your-review:

- any other cell, or a size or risk you didn't choose at prepare, such as one from a label or a default
- a verdict that asks, or a failed check
- a check left red or rerunning when [`ci` passed](pipelines.md#a-red-check-the-base-doesnt-require), though the base doesn't require it
- a handover after rework, even before a restart
- a run with a [clash fixed at `ci`](pipelines.md#a-clash-at-ci)
- a run where an agent took on a `restack` conflict, reviewed later or not
- a commit with a line or a file that looks like a secret
- an agent that changed its own Claude settings or reached the hidden acceptance tests, even before a restart

The record starts at the source's first shadow event. A revert or a rejection keeps the source ineligible until `workshop reset-auto <repo> <source>` starts the record again. Workshop sends a notice where someone reverts a PR it marked ready. The notice names the PR and that command. Every agent is denied the command. `doctor` also warns for a repo with `auto_approve` on where marking a draft ready could merge it: GitHub allows auto-merge there, and the base needs one approval or none.

## Scorers

A scorer grades a sample of real deliveries against a rubric with a cheap model, so quality that drifts, or a repo that does worse than the others, shows in `workshop stats`. It only records a score: it never sends work back, stops a run, notifies you or writes to a work item or PR. There are none until you add one:

```toml
[[scorers]]
name = "standards"
labels = { good = 1.0, fair = 0.5, poor = 0.0 }
pass_mark = 0.5
```

| Key | What it is | Default |
|---|---|---|
| `name` | What `stats` calls it. Each scorer needs its own | |
| `labels` | The labels it can give, each with a score. At least one must reach `pass_mark` and one fall short | |
| `pass_mark` | The score that passes | |
| `rubric` | A Markdown file, from the config's folder if the path is relative | The repo's [standards](../how-to/change-a-pipeline.md#changing-how-a-step-works), as the build and review steps resolve them |
| `target` | A step's id, or `run` for the whole run | `run` |
| `sampling` | The percentage of deliveries graded | 20 |
| `max_usd` | The cost cap of one score, in API-equivalent dollars | 0.5 |
| `model` | The model that grades | `claude-haiku-5-5` |

Each tick decides once for every new delivery, at its first handover, whether each scorer takes it, then grades at most two, after its other work. A delivery that finished before the scorer's first tick is never graded, and sweeps, reviews, replies and CI and conflict fixes aren't either. While the usage limits hold new agent steps, a sampled delivery waits. The scorer gets the diff from the branch point to the handover, the work item and each step's report, or just the target step's, with read-only tools and the run's folder. A long diff or report is cut. A run whose pipeline didn't run the target step isn't graded by that scorer.

A failed call, a reply that isn't one of the labels or a reached cap records no score and isn't tried again: the event log has `check_failed`. A grade the usage limit refuses is made after the reset. `workshop doctor` names a scorer whose config is wrong, and that one doesn't run. The spend shows as the `score` step in `stats`, and counts towards cost per work item, but not towards a run's budget, rounds or first pass, and a run's own cost on the board and in `explain` leaves it out.
