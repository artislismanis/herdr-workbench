## Trial a second model or prompt

A trial sends some runs of a step to a second model or prompt. The `trial` arm gets those and the `main` arm gets the rest. Both run in the same weeks, so they differ by the trial and little else.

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

- A trial names a `model`, a `prompt` or both.
- `prompt` is the prompt file of the `trial` arm. `again` is its file for later rounds. If the step has its own `again`, the trial needs `prompt` and `again`.
- `share` is a percentage above 0 and below 100.
- `runs` is how many runs can pass unread before a warning. It defaults to 50.
- A run in a cell such as `M-high` never draws an arm, and takes no part in the figures. A repo with its own `pipeline` has no cell. Its runs draw, unless the next point refuses them.
- A trial `prompt` on any step is for low and medium-risk runs. Before each round, workshop reads the logged rating and the risk label. It takes the higher of the two. A run rated high gets the prompt of the step itself from then on. An unrated run does too, such as one with no ticket. Some reviews also need a `pr-text` step after them. These are the reviews whose notes workshop reads, listed below. The id of the review makes no difference. Without that step, the run gets the prompt of the step itself. A refused run counts for neither arm.
- A ticket raised to high after its last review round is not reviewed again.
- Each run draws an arm as the step first starts, and keeps it. A run refused by the rule above leaves its arm. `start --restart` is a new run, so it draws again.
- A trial with no `model` can't fail a start, so the run never moves to `main`.
- A failed start of a trial model gets one more try in a new agent. Any error earns that second try, save a silent herdr. If that fails too, the run takes the `main` arm for that step.
- A herdr that gives no answer is no error of the model, and no failed start. The run keeps its arm and the next tick tries again.
- Claude Code can start and then refuse the model. Where that leaves no report, the run parks. The next retry takes the `main` arm.
- You replace a profile cell whole, so copy the cell to set a trial there. A trial in your own `ticket` pipeline reaches every cell that starts from it.

### Send back only the faults that matter

With `ai-review-light.md` and `ai-re-review-light.md`, a `blocking` finding must show [why it blocks](blocking_lines.md). It needs all three of the lines `Reached by:`, `Costs:` and `Caused by:`. Four kinds of fault need none of them, and say so on an `Always blocks:` line. Workshop turns any other `blocking` finding into a `note`.

Other faults are a `note` too, unless they are `needs you` or `pre-existing`. The PR text lists the open notes of each review on a trial prompt under `## Known gaps`. A note about a suspected security fault stays out of the PR text. So does every open note of a `security` step on a trial prompt. The text gives only the number of such notes.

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

`workshop stats --by-arm` prints a row for each step, arm and model. It gives runs, pass rate, rounds and stops for you. Cost and time are averages for each run. Add `--json` for their totals.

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

To end a trial, delete the `trial` key. Runs already going keep their copy of the pipeline. One that has no arm yet still draws one at that step.
