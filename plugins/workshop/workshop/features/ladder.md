# Effort ladder

A build or CI fix that comes back gets more thought on its next attempt. Each new attempt takes one rung of the ladder of its cell.

The first attempt of a delivery runs as the cell sets it. A CI fix starts as the `fix-ci` pipeline sets it.

Checks, reviews, CI and you can all send a build back. Once the agent has had its prompt, a retry counts too.

Answers to questions do not count. Restarts by a retry rule or herdr do not count either. Neither does the lead agent's resume after a usage limit.

The next rung is the first entry above the current model or effort. With none above, the step stays where it is. A model rung keeps the effort reached so far.

The agent of a CI fix can be busy when you retry. Where a rung is due, workshop closes its pane and starts a new agent.

On a [trial](trial.md#trial-an-effort) that names an `effort`, both arms climb. Each starts from its own model and effort. On any other trial, neither arm climbs.

## Set a ladder

Set `ladder` in a cell of the [profile table](../../../../docs/reference/pipelines.md#pipelines). A repo replaces a whole cell, so keep its other keys. This is `S-low` as workshop has it:

```toml
[repos.my-app.profiles.S-low]
prepare = "small"
drop = ["copilot"]
rounds = 1
max_usd = 5
ladder = ["medium", "high", "opus"]
step.tasks = { model = "sonnet", effort = "medium" }
step.implement = { model = "sonnet", effort = "medium" }
```

Efforts are `low`, `medium`, `high` and `xhigh`. Models are `haiku`, `sonnet`, `opus`, `fable` or a full model id. Efforts come first and each entry is higher than the last.

`workshop doctor` fails any other list.

## CI fixes

A CI fix takes the ladder of its ticket's cell. It takes the `max_usd` there too, unless your config sets one.

It needs a PR with a ticket workshop can read, to get both. The cell also needs a ladder. A repo with its own `pipeline` gets neither.

## The budget

Before a step up, workshop guesses the cost of the round. It takes the dearest round of that step so far. For a larger model it scales that by price.

Workshop adds that guess to the spend of the run. Over budget, the run stops and no agent starts. `workshop pass` or `retry` buys another `max_usd` and the build takes that rung.

With `budget_stop = false` the build stays on its rung instead. A run with no budget takes each rung.

## What stats count

Each step up logs a `stepped_up` event. `workshop stats` counts each rung: times taken, fixed and open. The JSON field is `ladder_rungs`.

Workshop counts a rung as fixed when the step that sent the build back passes. A second send-back from that step counts against the rung. A stop at the cap of that step does too.

The [second check](second_check.md#the-second-check) can send a build back too. That rung counts as fixed once the check says `safe`. A later `not safe` counts against it.

After a retry, the build has to end its round. After your own send-back, the run has to finish. An open rung has no result yet.
