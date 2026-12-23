# Holding a stopped run

`workshop hold <[repo/]key> <reason>` puts a stopped run aside while a decision about it is open. `workshop hold off <[repo/]key>` ends the hold.

Stopped means a status of `parked` or `waiting`. You can't hold any other run, or give a blank reason. A run agent or a workstream lead can't run it.

While the hold stands:

- The lead agent takes no look, and the tick neither retries nor resumes.
- The tick doesn't carry the run on once its agent finishes in the pane.
- A branch in a stack follows the PR below it. On a conflict it waits for you.
- The run takes no slot, as with any stopped run.
- `workshop status` and `workshop explain` give the reason. In `--json` it is `hold_reason`.
- `workshop focus` prints no `stopped` line for it.

Your own acts still work, by command, board or ticket comment. An act that sets the run going again ends the hold.

## An open question holds too

An open question from the Lead can name a run on its [`Holds up:` line](asks.md#a-question-from-the-lead). Write the name as `<repo>/<key>`. The tick then makes no look, retry or resume for that run. It leaves a conflict with the PR below too. A bare `#12` holds nothing. Unlike a hold, a question still lets the tick carry on from the pane. `workshop focus` prints no `stopped` line for a named run.

Once you answer or drop the question, the next tick looks again. Sometimes the Lead must act on your answer. It holds the run before you answer.
