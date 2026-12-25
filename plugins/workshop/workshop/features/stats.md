# What workshop stats prints

`workshop stats` prints figures over all runs. [Cost and trust](../../../../docs/reference/cost-and-trust.md) explains most of them. The figures include tokens, cost, first-pass rates, send-backs and stops. They count the times you stepped in too.

These features add their own lines:

- [Minutes a slot stood free](slots.md)
- [Clashes the file hold missed](plan_check.md)
- [Lead cost per merged work item](lead_cost.md), by week
- [Denied calls](denied.md)
- [Soft limit messages](soft_limit.md), by step
- [Test minutes](test_minutes.md), by step
- Rounds with and without a [design note](design_note.md)
- [Effort ladder](ladder.md#what-stats-count), by rung
- [Blocking findings by cause](odd_cases.md)
- [Overlaps between live builds](overlap_log.md)

`workshop stats --by-arm` splits each step on [trial](trial.md) by arm. It counts the bugs found after the review too. It ends with [a verdict](trial.md#read-the-verdict) for each trial.

`workshop stats --by-version` compares the runs [before and after each change](versions.md) to a prompt or a setting.

`workshop stats --share` writes a file you can [carry to another machine](../../../../docs/reference/cost-and-trust.md). `--since <date>` leaves out work items that finished before that day. It needs `--share`, which takes no `--json`. With either flag, a wrong word or date exits with 2 and writes nothing.

## JSON output

`workshop stats --json` prints one object. These parts of the text are not in it:

- Shadow verdicts and outcomes by month
- Cache writes, setup tokens and peak context
- The cost split, and prepare cost by size and by sub-topic depth
- Skipped reviews, and files outside the plan of a split
- Which sources can have automatic approval

`workshop stats --by-arm --json` has two lists. `arms` has [the rows by arm](trial.md#read-the-result). `trials` has [a verdict for each trial](trial.md#read-the-verdict).

`workshop stats --by-version --json` has these fields:

- `versions`: [a row for each version](versions.md#json-output).
- `changes`: [a group for each change](versions.md#read-the-result).
- `with_parts` and `no_parts`: how many runs logged the parts of their version, and how many did not.

### Work items and runs

- `tickets_finished`: how many work items finished.
- `first_pass`: how many of them had no step run twice.
- `first_pass_machine`: how many of them no step sent back.
- `cost_per_ticket`: `total`, `delivery` and `prepare`. It is null with no finished work item.
- `rounds_per_ticket`: null with no finished work item.
- `analysis`: `finished` and `cost_per_run`, for runs that ended in a report. No work item figure includes them.
- `by_step`, `by_model`, `by_repo` and `by_ticket`: name to `rounds`, `tokens_in`, `tokens_out`, `minutes`, `usd` and `unpriced`.
- `merged_without_approval`: repo to a count.
- `watch_calls`: repo to `ticks`, `calls`, `per_tick` and `fell_back`.

### Send-backs and stops

- `sent_back`: who sent work back, to a count.
- `send_back_causes`: source (`your-review`, `ai-review` or `copilot`) to cause to count. `unset` counts send-backs with no cause. An `ai-review` send-back gives what its [findings are traced to](odd_cases.md#what-caused-a-finding): `plan`, `build`, `test`, `ticket`, `narrow format` or `unknown`.
- `send_backs_per_merged`: each week with merges, to `merged`, `send_backs` and `per_ticket`. The name of a week is its Monday, as `YYYY-MM-DD` in UTC.
- `security_rounds`: `before` and `after`, each with `runs`, `rounds` and `per_run`. `after` holds the runs where `security` reads before any work goes back. `rounds` counts the send-backs of `security` alone. `per_run` is null with no runs.
- `stops`: the reason, such as `login`, to a count. It comes from [the reason code](../../../../docs/reference/run-files.md#the-reason-code-of-a-stop) or the text of the stop.
- `retried_by_rule`: the rule to a count.
- `interventions`: `count`, `per_ticket`, `where`, `median_wait_minutes` and `stops_measured`.
- `board`: what you did on the board, each figure with the count it rests on.
- `corrections`: repo to `open`, `landed`, `rejected` and `released`.

### Reviews and scores

- `findings`: `by_kind`, `by_model` and `by_month`. Each is a name to `total`, `fixed`, `dropped`, `disputed`, `accepted`, `open`, `fixed_share` and `noise_share`.
- `scores`: scorer to `by_repo`, `by_model` (the step model) and `by_week`. Each is a name to `scored`, `passed`, `pass_share` and `mean_score`.
- `risk_review`: `rated` and `by_default`, each a rated risk to `compared`, `matched`, `too_low` and `too_high`. `not_reviewed` is a count of work items.

### Figures from other features

- `week_figures`: a list of `question`, `row`, `figure`, `now`, `before` and `state`. Each entry is a row of the Six questions page ([week figures](week_figures.md)).
- `free_slots`: day to `empty`, in minutes, and `held`, a reason to its minutes ([free slots](slots.md)).
- `denied`: a list of `kind`, `tool`, `step` and `calls`, most first ([denied calls](denied.md)).
- `lead_cost_per_merged`: week to `merged`, `usd` and `per_ticket` ([lead cost](lead_cost.md)).
- `clashes`: `total` and `wrong_list` ([plan check](plan_check.md)).
- `design_note`: `with_note` and `without_note`, each `rounds` and `sent_back_again` ([design note](design_note.md)).
- `soft_limit_by_step`: step to a count of [soft limit messages](soft_limit.md).
- `test_minutes_by_step`: step to `minutes` and `calls` ([test minutes](test_minutes.md)).
- `ladder_rungs`: rung to `taken`, `fixed` and `open` ([effort ladder](ladder.md)).
- `finding_causes`: cause to a count of `blocking` findings, `unknown` included ([odd cases](odd_cases.md)).
- `overlaps`: `total` and `found`, a list of `repo`, `runs`, `parts`, `seen` and `lead_seconds`. `lead_seconds` is null with no PR yet ([overlap log](overlap_log.md)).
- `hidden_checks`: answer to a count of done lines ([the check of a hidden test](hidden_check.md)).
