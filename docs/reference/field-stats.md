---
type: Reference
title: "Field stats"
description: "`workshop stats --share` writes the file this page explains, so numbers from a work instance can come here, where the trials cite them."
tags: ["stats", "share", "fields"]
status: draft
---
`workshop stats --share` writes the file this page explains, so numbers from a work instance can come here, where the trials (#266, #277, #567, #574 and #586) cite them. See the README of the workshop plugin for how to run it. The file is built up from the allowlist in `plugins/workshop/workshop/share.py`, and a test holds that list and the table below to each other.

## What never gets out

Repo names, work item keys, titles, branches, paths, URLs, people, prompts and free text. Each text value is from a list that ships with workshop, or is a `repo-N`, a `scorer-N`, a day, an ISO week, a version or a commit hash. Anything else reads as `other`. That covers a step of a repo's own pipeline, a repo's own sweep, the kind given to a finding, and a model that isn't in workshop's price list. A scorer's spend shows under the `score` step, and its name nowhere. The `chat` and `workshop` pseudo-repos get no number and no row of their own. The file can also hold the hash of each [version](../../plugins/workshop/workshop/features/versions.md). It stands for the pipeline, profile cell, prompts and `workflow.md` a run starts with. It holds none of their text.

Read the file before you share it. A group with one work item in it shows that work item's cost, so the file gives the count and hides nothing.

## How the figures are worked out

- A **work item** is a finished work item delivery. Runs on a PR (CI, conflict and reply fixes), reviews and sweeps also finish, and are counted apart as `tickets.other_runs_finished`. So are analysis runs, which end in a report and no PR, under `analysis`. A work item counts when it finished on or after `--since`, with all its spend, whenever it was spent. Stops, send-backs, interventions, per-step rounds and the shadow verdicts count by their own day. Days are UTC days, and the file holds no times.
- **Cost** is API-equivalent dollars, preparing included, as `stats` counts it. A round with no price is left out of a figure, as `stats` prints "plus unpriced" for it. A work item, split or preparation with no priced round at all is left out of its spread, so `n` shows the gap, and `tickets.unpriced` counts the work items that are partly or wholly unpriced. **Rounds** are delivery rounds only. **Minutes** are agent minutes, preparing included, not wall time.
- A **spread** is `{n, median, p90, max}`. `n` is how many values it rests on. The p90 is the nearest-rank 90th percentile: sort the `n` values and take the one at place `ceil(0.9 * n)`. With no values, every figure but `n` is null, never 0.
- A **cell** is the size and risk cell from the run's `profiled` event, such as `M-low`. A work item with none is in the `none` row, and one whose cell isn't one of workshop's is in `other`.
- **Repo numbers** follow each repo's first appearance in the whole log, not the window, so `repo-1` is the same repo in later exports from that machine for as long as the log is kept.
- **Workshop's version** is the commit of the checkout it runs from, as the plugin's own version has stayed at `0.1.0`. Both versions are as of the export, as the log doesn't hold them for each run. One that can't be read is null.
- **Splits.** `splits.parts` is the PRs a split made, the original included. Spend and wall time cover the original work item and its parts, from the first event of any of them to the last one finishing, and only for splits whose parts have all finished. `splits.files_outside_plan` is a spread over the splits in the window whose parts all have a count: for each split, the files its parts' PRs changed outside their `OWNS:` lines, added up, counted when each PR is opened and not again after rework. A part with no `OWNS:` line has no count, so its split drops out, and `n` beside `splits.count` shows the gap. Files workshop itself commits, such as glossary entries and ADRs, count unless the talk listed them (`docs/explanation/parallel-parts.md`).
- **Shadow.** What an automatic approval would have decided, against what you did. `matched` is where they agreed, `false_approvals` where it would have passed and you changed it, `missed_savings` where it asked and you changed nothing. A verdict a restack moved the head under counts as `restacked`, and not as judged. `agreement` is `matched` over `judged`.
- **Prepare.** For each size, work items prepared by a draft or by `prepare-staged` apart from talked ones. Cost is what preparing spent. Minutes run from the first `sized` event to the last `signed_off`. Only work items that were signed off are in it.
- **First pass** follows the first two lines of `stats`, over the work items in the window. `first_pass` is a work item where no step ran twice. `first_pass_machine` is a work item that no step sent back, so a send-back by you doesn't count against it.
- **Findings** are what became of each finding of `ai-review` and `security`, by the day it was settled. `fixed_share` is the share fixed. `noise_share` is the share disputed or dropped. A finding with no model reads `not recorded`.
- **Arms** are the runs of a step on trial, summed for each arm and model. A restart counts as a second run. Runs with no arm are left out. So is a run that the [risk rule of a trial](../../plugins/workshop/workshop/features/trial.md) refused, for that step. `second_checks`, `second_check_bugs` and `follow_up_fixes` count for the run that had last built the PR by then. If that run has no arm, no arm counts them.
- **Versions** sum the runs of each version hash. A restart counts as a second run. Runs with no hash stay out. With `--since`, a run counts if its start or a round of it falls on that day or later. `first_day` is the earliest such day of any run in the row.
- **Scores** come from each scorer, by the day of the grade. Scorer numbers follow each one's first grade in the whole log, as repo numbers do. The week is the ISO week the delivery finished, such as `2026-W50`. A grade with no step model reads `not recorded`.
- **Acceptance tests.** The step's rounds and what each cost, and the sends back by `proof`, by whether a hidden acceptance test failed. A `proof` event from before the count was recorded is `proof_not_recorded`.

## Fields

A field with `[]` is a list of records, each with the fields beside it. A field that is a spread has the four figures above.

| Field | What it holds |
|---|---|
| `schema` | 2. Changes if a field is renamed or removed |
| `exported` | the day it was written |
| `since` | the first day of the window, null for the whole log |
| `first_day` | the first day with an event in the window, null if none |
| `last_day` | the last day with an event in the window, null if none |
| `workshop_version` | the commit workshop runs from, null if it can't be read |
| `claude_code_version` | Claude Code's version, null if it can't be read |
| `models[].model` | a model in workshop's price list, or `other` |
| `models[].rounds` | the rounds it ran, as `stats` counts them: no checks of a review's findings or scorer grades, and no chat. A model used only for checks is listed with 0 |
| `tickets.finished` | work item deliveries that finished in the window |
| `tickets.other_runs_finished` | runs on a PR, reviews and sweeps that finished in the window |
| `analysis.finished` | analysis runs that finished in the window, which no `tickets` figure includes |
| `analysis.cost_usd` | a spread, over each analysis run's cost, preparing included |
| `tickets.unpriced` | work items with a round that has no price, so their cost reads too low or is left out |
| `tickets.cost_usd` | a spread, over each work item's cost, with no work item that has no priced round |
| `tickets.rounds` | a spread, over each work item's delivery rounds |
| `tickets.minutes` | a spread, over each work item's agent minutes |
| `cells[].cell` | a size and risk cell, `none` or `other` |
| `cells[].tickets` | work items in it |
| `cells[].cost_usd` | a spread, as for `tickets` |
| `cells[].rounds` | a spread, as for `tickets` |
| `cells[].minutes` | a spread, as for `tickets` |
| `repos[].repo` | `repo-1`, `repo-2` and so on |
| `repos[].tickets` | work items of that repo |
| `repos[].cost_usd` | a spread, as for `tickets` |
| `send_backs[].by` | the step that sent work back, `you` for your rejections and your-review rework, or `other` |
| `send_backs[].count` | how many times |
| `your_review_reworks` | your reviews that sent work back |
| `send_back_causes[].source` | who sent work back: `your-review`, `ai-review` or `copilot`, or `other` |
| `send_back_causes[].cause` | why, from the fixed list `missed requirement`, `wrong approach`, `tests`, `scope`, `style or conventions`, `docs` and `other`, or `unset` where none was chosen. `ai-review` has its own list: `plan`, `build`, `test`, `ticket`, `narrow format` and `unknown`. A word on neither list is `other`. Only these names and counts are exported, never a note |
| `send_back_causes[].count` | how many send-backs. You can choose several causes for one, so a source's counts can add up to more than its send-backs |
| `finding_causes[].cause` | what caused a `blocking` finding, from the list `ai-review` has under `send_back_causes[].cause`. Any other word is `other` |
| `finding_causes[].count` | how many `blocking` findings. Those logged before causes existed are left out |
| `interventions[].what` | what you did to a run: `answer`, `retry`, `override`, `drop`, `resume`, `approve`, `reject`, `talk`, `over-cap`, `restart` or `your-review` |
| `interventions[].count` | how many times |
| `stops[].kind` | why a run stopped, as `stats` groups them |
| `stops[].count` | how many times |
| `steps[].step` | a step workshop ships (`score` for a scorer's grades), or `other` |
| `steps[].rounds` | its rounds in the window |
| `steps[].cost_usd` | a spread, over its rounds |
| `steps[].turns` | a spread, over its rounds |
| `steps[].peak_context` | a spread, over the times it ended, in input tokens |
| `arms[].step` | a step workshop ships, or `other` |
| `arms[].arm` | `main` or `trial`, of a step on trial |
| `arms[].model` | a model in workshop's price list, a short name such as `sonnet`, or `other` |
| `arms[].effort` | `low`, `medium`, `high`, `xhigh` or `other`, and empty where the trial names no effort |
| `arms[].runs` | runs in the arm |
| `arms[].rounds` | their rounds |
| `arms[].verdicts` | rounds that ended with a verdict other than `APPROVE`, `COMMENT` or `REQUEST_CHANGES` |
| `arms[].passed` | of those, `PASS`, `READY`, `DONE`, `FIXED`, `REPLIED`, `REWORK`, `TALK`, `TALK_LARGE` or `RERUN` |
| `arms[].pass_rate` | `passed` over `verdicts`, null with none |
| `arms[].stops` | questions, stops and round caps that waited for you |
| `arms[].failed_starts` | times a run left the trial for `main`, after failed starts or a refused model |
| `arms[].second_checks` | PRs of the arm that a second AI review or a second check read |
| `arms[].second_check_bugs` | its `blocking` and `needs you` findings on those PRs |
| `arms[].ci_failures` | times the `ci` step of a run in the arm ended `FAILED` |
| `arms[].follow_up_fixes` | later fixes merged for PRs of the arm |
| `arms[].cost_usd` | what the runs cost in all |
| `arms[].minutes` | the agent minutes of the runs |
| `arms[].unpriced` | true where a round has no price |
| `versions[].version` | 12 hex characters, or `other` |
| `versions[].cell` | its size and risk cell, `none` or `other` |
| `versions[].first_day` | the first day in the window with a run of the row |
| `versions[].runs` | runs that started with the hash |
| `versions[].rounds` | their rounds |
| `versions[].verdicts` | rounds with a verdict, as for `arms` |
| `versions[].passed` | of those, rounds that passed, as for `arms` |
| `versions[].pass_rate` | `passed` over `verdicts`, null with none |
| `versions[].cost_usd` | what the runs cost in all, with no scorer spend |
| `versions[].minutes` | the agent minutes of the runs |
| `versions[].unpriced` | true where a round has no price |
| `versions[].judged` | shadow verdicts you acted on |
| `versions[].matched` | where the verdict and your choice agreed |
| `versions[].false_approvals` | where it passed and you changed it |
| `versions[].missed_savings` | where it asked and you changed nothing |
| `splits.count` | splits in the window |
| `splits.parts` | a spread, over the splits |
| `splits.spend_usd` | a spread, over the finished splits |
| `splits.wall_minutes` | a spread, over the finished splits |
| `splits.files_outside_plan` | a spread, over the splits whose parts all have a count |
| `shadow[].source` | `ticket`, or a sweep workshop ships, or `other` |
| `shadow[].judged` | verdicts you acted on |
| `shadow[].matched` | where the verdict and your choice agreed |
| `shadow[].false_approvals` | where it passed and you changed it |
| `shadow[].missed_savings` | where it asked and you changed nothing |
| `shadow[].restacked` | verdicts left out as a restack moved the head |
| `shadow[].agreement` | `matched` over `judged`, null with none judged |
| `prepare[].size` | `S`, `M` or `L` |
| `prepare[].style` | `drafted`, `talked` or `staged` |
| `prepare[].cost_usd` | a spread, over what preparing cost |
| `prepare[].minutes` | a spread, over the minutes from `sized` to `signed_off` |
| `first_pass.tickets` | work items finished in the window |
| `first_pass.first_pass` | of those, work items where no step ran twice |
| `first_pass.first_pass_machine` | of those, work items no step sent back |
| `findings.by_kind[].kind` | `blocking`, `note`, `needs you`, `pre-existing` or `other` |
| `findings.by_kind[].total` | findings in the row |
| `findings.by_kind[].fixed` | how many ended `fixed` |
| `findings.by_kind[].dropped` | how many ended `dropped` |
| `findings.by_kind[].disputed` | how many ended `disputed` |
| `findings.by_kind[].accepted` | how many ended `accepted` |
| `findings.by_kind[].open` | how many ended `open` |
| `findings.by_kind[].fixed_share` | `fixed` over `total` |
| `findings.by_kind[].noise_share` | `disputed` and `dropped` over `total` |
| `findings.by_model[].model` | the model that raised it, `not recorded` or `other` |
| `findings.by_model[].total` | findings in the row |
| `findings.by_model[].fixed` | how many ended `fixed` |
| `findings.by_model[].dropped` | how many ended `dropped` |
| `findings.by_model[].disputed` | how many ended `disputed` |
| `findings.by_model[].accepted` | how many ended `accepted` |
| `findings.by_model[].open` | how many ended `open` |
| `findings.by_model[].fixed_share` | `fixed` over `total` |
| `findings.by_model[].noise_share` | `disputed` and `dropped` over `total` |
| `scores[].scorer` | `scorer-1`, `scorer-2` and so on |
| `scores[].by_repo[].repo` | `repo-N`, or `other` for a pseudo-repo |
| `scores[].by_repo[].scored` | grades in the row |
| `scores[].by_repo[].passed` | grades that reached the pass mark |
| `scores[].by_repo[].pass_share` | `passed` over `scored` |
| `scores[].by_repo[].mean_score` | the mean score |
| `scores[].by_model[].model` | the graded step's model, `not recorded` or `other` |
| `scores[].by_model[].scored` | grades in the row |
| `scores[].by_model[].passed` | grades that reached the pass mark |
| `scores[].by_model[].pass_share` | `passed` over `scored` |
| `scores[].by_model[].mean_score` | the mean score |
| `scores[].by_week[].week` | an ISO week, or `other` |
| `scores[].by_week[].scored` | grades in the row |
| `scores[].by_week[].passed` | grades that reached the pass mark |
| `scores[].by_week[].pass_share` | `passed` over `scored` |
| `scores[].by_week[].mean_score` | the mean score |
| `acceptance_tests.rounds` | rounds of the `acceptance-tests` step |
| `acceptance_tests.cost_usd` | a spread, over those rounds |
| `acceptance_tests.proof_hidden_test_failed` | sends back by `proof` where a hidden test failed |
| `acceptance_tests.proof_other` | sends back by `proof` for another reason |
| `acceptance_tests.proof_not_recorded` | sends back by `proof` from before the count was recorded |

## Exports

A dated line for each file shared, so a write-up can say which one it cites: the day, the window, the machine, and where the file is kept. None yet.

| Day | Window | Machine | File |
|---|---|---|---|
