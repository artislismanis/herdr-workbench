## Trial a second model, effort or prompt

A trial sends some runs of a step to a second model, effort or prompt. The `trial` arm gets those and the `main` arm gets the rest. Both run in the same weeks, so they differ by the trial and little else.

Set it on an agent step with `fresh = true`. In a pipeline file:

```toml
[step.ai-review]
model = "opus"
trial = { model = "sonnet", share = 30 }
```

In a [profile cell](../../../../docs/reference/pipelines.md):

```toml
[repos.my-app.profiles.S-low]
step.ai-review = { model = "opus", trial = { model = "sonnet", share = 30 } }
```

- A trial names one or more of `model`, `effort` and `prompt`.
- `prompt` is the prompt file of the `trial` arm. `again` is its file for later rounds. If the step has its own `again`, the trial needs `prompt` and `again`.
- `share` is a percentage above 0 and below 100.
- `runs` is how many runs can pass unread before a warning. It defaults to 50.
- `decides` names the figure that decides the trial. `guards` lists the figures to check for harm. [Read the verdict](#read-the-verdict) has the names.
- `later = true` holds the draw until the second round of the step. The first round runs as the step sets it. A run with one round counts for neither arm.
- A run in a cell such as `M-high` never draws an arm, and takes no part in the figures. A repo with its own `pipeline` has no cell. Its runs draw, unless the next point refuses them.
- A trial `prompt` on any step is for low and medium-risk runs. Before each round, workshop reads the logged rating and the risk label. It takes the higher of the two. A run rated high gets the prompt of the step itself from then on. An unrated run does too, such as one with no ticket. Some reviews also need a `pr-text` step after them. These are the reviews whose notes workshop reads, listed below. The id of the review makes no difference. Without that step, the run gets the prompt of the step itself. A refused run counts for neither arm.
- A ticket raised to high after its last review round is not reviewed again.
- Each run draws an arm as the step first starts, and keeps it. A run refused by the rule above leaves its arm. `start --restart` is a new run, so it draws again.
- A trial with a `prompt` alone can't fail a start, so the run never moves to `main`.
- A failed start of a trial model or effort gets one more try in a new agent. Any error earns that second try, save a silent herdr. If that fails too, the run takes the `main` arm for that step.
- A herdr that gives no answer is no error of the model, and no failed start. The run keeps its arm and the next tick tries again.
- Claude Code can start and then refuse the model. Where that leaves no report, the run parks. The next retry takes the `main` arm.
- You replace a profile cell whole, so copy the cell to set a trial there. A trial in your own `ticket` pipeline reaches every cell that starts from it.

### Trial an effort

Each arm starts on its own model and effort. It then climbs the ladder of its cell, as [the ladder page](ladder.md) says. To make a trial of a model climb, name an `effort` too.

Only `implement` and a CI fix climb. A trial of effort on any other step stays at the effort of its arm.

- The rows list each run under the model and effort its arm started on.
- With `later = true`, the climb starts at the draw. Workshop drops any rung from before it.
- An arm that can't start moves to `main`. It drops any rung it climbed.

### Trials of effort to copy

Run one trial at a time on each step.

Try Opus at `medium` against Sonnet at `high`, and let both climb:

```toml
[step.implement]
model = "sonnet"
effort = "high"
fresh = true
trial = { model = "opus", effort = "medium", share = 50, decides = "cost", guards = ["later_bugs", "ci_failures"] }
```

Plan at a lower effort:

```toml
[step.tasks]
model = "opus"
effort = "high"
fresh = true
trial = { effort = "medium", share = 50 }
```

Give later rounds of the review less effort:

```toml
[step.ai-review]
model = "sonnet"
effort = "high"
trial = { effort = "medium", share = 50, later = true }
```

### Send back only the faults that matter

With `ai-review-light.md` and `ai-re-review-light.md`, a `blocking` finding must show [why it blocks](blocking_lines.md). It needs all three of the lines `Reached by:`, `Costs:` and `Caused by:`. Four kinds of fault need none of them, and say so on an `Always blocks:` line. Workshop turns any other `blocking` finding into a `note`.

Other faults are a `note` too, unless they are `needs you` or `pre-existing`. The PR text lists the open notes of each review on a trial prompt under `## Known gaps`. With `later = true`, it leaves out a note from before the draw. A note about a suspected security fault stays out of the PR text. So does every open note of a `security` step on a trial prompt. The text gives only the number of such notes.

For the PR text, workshop reads the notes of its own `security` step. It also reads those of a step with `prompt = "ai-review.md"` that lists `NEEDS_YOU` in its `verdict`. Any other review keeps its notes in its report.

To turn it on for half the runs, save this as `~/.config/workshop/pipelines/ticket.toml`:

```toml
ticket_stage = "Plan and Design"
steps = ["tasks", "implement", "qa", "proof", "ai-review", "pr-text", "open-pr", "ci", "copilot"]

[step.ai-review]
trial = { prompt = "ai-review-light.md", again = "ai-re-review-light.md", share = 50 }
```

If you have that file, add the `trial` line under `[step.ai-review]`. Add that heading only if it is missing. A cell you replaced needs the `trial` line too. To end the trial, take the `trial` line out.

The `trial` arm reads the light files. An `ai-review.md` of your own reaches only the `main` arm.

After a week, run `workshop stats --by-arm`. Keep the light files if they save rounds for each run. The second check is the independent review, or [the one workshop starts](second_check.md). It must also find no more serious faults for each PR. The check that workshop starts blocks by [the same rule](blocking_lines.md) on both arms. The independent review does not use that rule, and blocks on any fault it can reproduce. Its count can then run high on the `trial` arm. Neither reads the PR text. Read the `independent-review.md` reports to judge how serious each fault is.

### Read the result

`workshop stats --by-arm` prints a row for each step, arm, model and effort. It gives runs, pass rate, rounds and stops for you. Cost and time are averages for each run. Add `--json` for their totals.

Each row also counts what went wrong after the review:

- `second_checks`: PRs that the second check read.
- `second_check_bugs`: bugs from the second check. These are its `blocking` and `needs you` findings.
- `ci_failures`: CI failures. Each is a time the `ci` step of the run ended `FAILED`. Flaky checks count too.
- `follow_up_fixes`: follow-up fixes for the PR. Workshop counts those merged within 14 days of it.

`S-low` PRs get no second check. Divide `second_check_bugs` by `second_checks`, not by `runs`.

- A round passes on a verdict such as `PASS`, `READY` or `DONE`. `CHANGES_NEEDED` and `NEEDS_YOU` count against the rate. The pass rate leaves out `APPROVE`, `COMMENT` and `REQUEST_CHANGES`. Those judge the PR.
- A trial row counts a failed start each time a run moves to `main`.
- A run with rounds in both arms counts in each.
- Workshop logs each print as a read. `workshop doctor` warns once a step has more than `runs` runs since the last read.
- The command leaves out runs from before the trial, which have no arm.
- A model name such as `sonnet` can move to a newer model during a trial. The `spent` events hold the model each round ran on.

### Read the verdict

Below the rows, each trial has both arms side by side. Every figure below prints for each trial, but `stops` only where it decides or guards. The gap is the mean of the trial arm minus the mean of the main arm. Beside it is the likely range of that gap, at 95%. Lower is better for each figure:

- `cost` and `minutes`: the whole run, as a weak build costs more in later steps.
- `rounds` and `stops`: the step on trial.
- `later_bugs`: bugs for each PR that the second check read. That check is the independent review, or [the one workshop starts](second_check.md). With neither, the figure has no value.
- `ci_failures`: the times the `ci` step ended `FAILED`, for each run that opened a PR.

`cost` decides unless `decides` names another figure. With no `guards` set, `later_bugs` and `ci_failures` guard it. The deciding figure never guards itself. The newest run of the trial says which figures to use.

In a repo with no second check, the verdict stays `too early` while `later_bugs` decides or guards. The print says which guards have no value, and `--json` lists them in `no_value`.

To get a verdict there, set `guards = ["ci_failures"]` in the trial and leave `cost` to decide. The trial keeps its runs. The verdict changes only after a new run draws an arm.

The first rule that fits gives the verdict:

1. `too early`: an arm has fewer than 10 values of one of those figures.
2. `keep main`: the whole range of the gap is above 0, for the deciding figure or a guard.
3. `keep the trial`: the whole range for the deciding figure is below 0. No guard has a mean over 20% worse.
4. `no difference`: the range for the deciding figure stays within 20% of the main mean.
5. `too early`: all the rest.

With `too early` comes a rough count of runs still to come. Under rule 1, that is until each arm has 10 values. Under rule 5, it takes the gap and the spread to stay as they are.

A verdict is advice, and the trial runs on until you end it. Set `decides` and `guards` before the first run. Read the verdict seldom, as each look risks a false winner.

### Which runs a verdict counts

- It counts the last start of a run, once that has ended.
- A run with rounds in both arms counts in neither, though the rows count it in each.
- `cost` leaves out a run with an unpriced round. The print has the count of those runs.
- A changed `model`, `effort`, `prompt`, `again` or `later` in `trial` makes a new trial. An edit inside a prompt file does not. Nor does a change to the step outside `trial`.
- Some runs logged no hash of their trial. They can join the first trial of that step with no `effort` and no `later`. If any of them had the `trial` arm, they all wait. They join once that trial runs one of their models on its `trial` arm.

Each print logs a `trial_verdict` event for each trial. With `--json`, the print lists the verdicts in `trials`, with each figure.

The first tick of a UTC day logs the same events, for [the Trials page in Grafana](../../../../docs/how-to/see-what-to-fix-next.md#compare-the-arms-of-one-trial). This does not count as a read for the warning of `workshop doctor`.

To end a trial, delete the `trial` key. Runs already going keep their copy of the pipeline. One that has no arm yet still draws one at that step.
