---
type: How-to
title: "Send work back"
description: "Send a run back to an earlier step, conclude a stopped run, and deal with a work item that keeps failing."
tags: ["send-to", "stopped runs"]
status: draft
---
## Sending work back

`workshop send-to <key> <step> "<note>"` moves a run to a step you name. At a gate it takes any step before that gate. In your-review on a delivered run it takes any step. Both need a note. A gate is no target. A change you type at a gate goes to the step that gate names. At `approve` that is `tasks`. On the board, the change asks which step, if there is more than one. The step the gate names comes first. The board has no control for it in your-review. A proposal names no step, and nor do some gates. Say your no there with the note alone, in quotes: `workshop send-to <key> "<note>"`.

Workshop runs on from that step. Your note goes to `feedback.md`, and the prompts point at it until a step passes. What the later steps wrote, earlier rounds included, is renamed `stale-<n>.<name>` in the run folder, `n` counting your send-backs, so no later step reads it: reports, line notes, PR text and the findings record. A reviewer you send it back to starts over, so its own are renamed too. The next review is a first one. The branch's commits stay. From your-review it counts as a rework: the PR goes back to draft if you'd opened it.

A run that stopped, such as at `proof`, goes back the same way with `workshop send-to <key> acceptance-tests "<note>"`. Use it when the work item changed after the hidden tests were written, so the proof fails on a rule they predate. Workshop reads the work item again and writes the hidden tests from it. Any copies of the old tests still in the worktree are removed, and a committed file at their path stays as it is. From a stop, any earlier step is a target. A run at work refuses the command. On the board, press `a` on the stopped run. It offers `Send it back to an earlier step` where all of these are true:

- Neither the reason for the stop nor its report holds a card.
- The one choice of the stop is `Run it again`.
- There is an earlier step to go to.
- No changed hooks wait for a yes.
- The stop is not for a secret an agent committed.

Send a run back to `acceptance-tests` when you change the design after the hidden tests are written. A fresh agent writes them again, and your note tells it what changed. A run agent can't run `send-to`. While the run is still at work, [`workshop note --done-line`](../../plugins/workshop/workshop/features/note.md) changes one done line and sends it there.

The new tests replace the old ones in `hidden-tests/` in the run folder. Finished older sets move to `hidden-tests/earlier/<n>/`, the highest number newest. At your-review, you see which test was added, removed, changed or kept for each done line. Where the branch holds a build, the writer is pointed at a copy of the code from before it.

`workshop reject`, `workshop retry --to` and their `/ai` comments are refused. The message gives the `send-to` form.

## Sending a stopped run on

`send-to` also takes a later step, such as `ai-review` from a stop at `qa`. The steps between don't run, and the comment on the work item lists them.

The step the run leaves and each step between count as passed by hand. Each gets the same checks as `workshop override`. An earlier review counts too, where its findings haven't gone back or its `PASS` is on old files.

Where a check fails at the step the run leaves, the run stops there again. Workshop refuses the whole send and changes nothing in these cases:

- The run stopped for a secret in its commits.
- A check fails at a step between, for a secret or a diff rule.
- A step between is a gate, `open-pr`, `ci` or `copilot`.
- The step you name needs a PR, and the run has none.
- The run leaves or skips a talk or an outline you agreed. Use `workshop override` there, as your answer sets the next step.

## Answering a stopped review

The card of a stopped review can hold a line such as `Fixes: 1, 3`. It gives the options that ask for a fix. Pick one of those and the run goes to the build, with the findings and your words. No review runs first. Any other option runs the review again with your words. With no such line, every option runs the review again. With two cards or more, pick a fix on any one. All your answers then go to the build.

## Saying why it came back

After a send-back from your-review, tag the cause: `workshop cause <key> tests` or `workshop cause <key> "tests, docs"`. The causes are `missed requirement`, `wrong approach`, `tests`, `scope`, `style or conventions`, `docs` and `other`. `workshop cause <key>` with no cause reads your note and suggests one, and prints the command that confirms it. If the read fails you still choose. Leaving it out changes nothing: the send-back runs and your note goes to `feedback.md` as before. A send-back by `ai-review` takes the [causes its open `blocking` findings are traced to](../../plugins/workshop/workshop/features/odd_cases.md#what-caused-a-finding). One by Copilot is `other`. `workshop stats` counts them by source and cause, and `stats --share` exports the counts only.

Only a step you choose renames anything. The gate's own step doesn't, and nor does a fix at a stopped review. The loops that send work to `build` by themselves, and a plan you agree in your-review, read the round before on purpose.

## Concluding a stopped run

A stopped run always has a way out: `a` or `d` on the board, or from the terminal or the work item. [Each kind of stop](../reference/commands.md#answering-a-stop) takes some of these:

| Terminal | Your own work item comment | Does |
|---|---|---|
| `workshop answer <key> "<text>"` | `/ai answer <text>`, or any plain comment | Answers a question. The agent gets your words |
| `workshop retry` | `/ai retry [note]`, or any plain comment | Runs a failed step again, with your note as guidance |
| `workshop override` | `/ai override [note]` | Takes a failed step as good enough, even over a reviewer, and moves on. It works on agent and command steps, and on a `ci` step that stopped while watching checks |
| `workshop send-to <key> <step> [note]` | `/ai send-to <step> [note]` | Moves the run to an earlier or later step |
| `workshop drop` | `/ai drop [reason]`, or close the work item | Ends the run. It moves to Done lately as `dropped`, and [removes its checkout if it holds no work](../reference/workflow.md#answering) |

At a budget stop (see Cost) the step has finished, so `override` takes its result and the run carries on as the step's verdict says: a review that asked for changes still goes back. `retry`, or a plain comment, runs the step again with your note. Either buys the run another `max_usd`.

One budget stop comes before a build starts: a step up its [effort ladder](../../plugins/workshop/workshop/features/ladder.md#the-budget) did not fit. There `override` and `retry` both start the build on that rung.

Terminal actions happen at once. Comments made on the work item itself are read on the next `tick` or `workshop refresh`, because nothing tells workshop about them sooner. Everything leaves a comment, so the work item holds the full history. Guidance from a person gives the step a fresh set of review rounds, and every step can read it. `/ai` follows `comment_prefix`. Only your own unedited comment counts, and a comment settles no gate. A comment with a command that doesn't fit the stop gets one reply with those that do.

## A work item that keeps failing

After 3 runs of a work item in a row that stopped on a failure, or that workshop dropped, workshop labels it `<label>-quarantined` (`ai-quarantined` with the default label) and tells you once, with why each run stopped. A run starts when the work item is claimed, by `workshop start` or `--restart`, so one that's retried and stops again counts once. A run that finishes resets the count. One you drop doesn't count, and neither does a planned stop, or one your no at a gate caused. If the run that reached the limit is later dropped by you or finishes, the label comes off again.

`workshop start`, `--restart` included, refuses a quarantined work item. Remove the label to let it run again: the count starts over. `workshop start <repo> <key> --over-cap` runs it with the label on. Markdown intents have no labels, so nothing is refused there: you're told, and the file stays claimed. Set `quarantine_after` in the repo's table for another number, or 0 to turn it off. `workshop doctor` lists the quarantined work items.
