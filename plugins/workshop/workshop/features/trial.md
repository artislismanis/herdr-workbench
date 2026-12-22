## Trial a second model

A trial sends some runs of a step to a second model. The `trial` arm gets those and the `main` arm gets the rest. Both run in the same weeks, so they differ by model and little else.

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

- `share` is a percentage above 0 and below 100.
- `runs` is how many runs can pass unread before a warning. It defaults to 50.
- Each run draws an arm as the step first starts, and keeps it. `start --restart` is a new run, so it draws again.
- A failed trial start gets one more try in a new agent. Any error earns that second try, save a silent herdr. If that fails too, the run takes the `main` arm for that step.
- A herdr that gives no answer is no error of the model, and no failed start. The run keeps its arm and the next tick tries again.
- Claude Code can start and then refuse the model. Where that leaves no report, the run parks. The next retry takes the `main` arm.
- You replace a profile cell whole, so copy the cell to set a trial there. A trial in your own `ticket` pipeline reaches every cell that starts from it.

### Read the result

`workshop stats --by-arm` prints a row for each step, arm and model. It gives runs, pass rate, rounds and stops for you. Cost and time are averages for each run. Add `--json` for their totals.

- A round passes on a verdict such as `PASS`, `READY` or `DONE`. `CHANGES_NEEDED` and `NEEDS_YOU` count against the rate. The pass rate leaves out `APPROVE`, `COMMENT` and `REQUEST_CHANGES`. Those judge the PR.
- A trial row counts a failed start each time a run moves to `main`.
- A run with rounds in both arms counts in each.
- Workshop logs each print as a read. `workshop doctor` warns once a step has more than `runs` runs since the last read.
- The command leaves out runs from before the trial, which have no arm.
- A model name such as `sonnet` can move to a newer model during a trial. The `spent` events hold the model each round ran on.

To end a trial, delete the `trial` key. Runs already going keep their copy of the pipeline. One that has no arm yet still draws one at that step.
