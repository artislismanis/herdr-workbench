## Trial a second model

A trial sends a share of a step's runs to a second model. Both arms run in the same weeks, so they differ by model and little else.

Set it on an agent step with `fresh = true`, in a pipeline file or a profile cell:

```toml
[step.ai-review]
trial = { model = "sonnet", share = 30 }
```

- `share` is a percentage above 0 and below 100. `runs` is optional and defaults to 50.
- Each run draws an arm as the step first starts, and keeps it. `start --restart` is a new run, so it draws again.
- A profile cell is replaced whole, so copy the cell to set a trial there. A trial in your own `ticket` pipeline reaches every cell that starts from it.

### Read the result

`workshop stats --by-arm` prints a row for each step, arm and model. It counts runs, pass rate, stops for you, rounds, cost and time. Add `--json` for the totals.

- Each print is logged as a read. `workshop doctor` warns once a step passes `runs` runs since the last one.
- Runs from before the trial have no arm and are left out.
- A model name such as `sonnet` can move to a newer model during a trial. The `spent` events hold the model each round ran on.

To end a trial, delete the `trial` key. Runs already going keep their arm.
