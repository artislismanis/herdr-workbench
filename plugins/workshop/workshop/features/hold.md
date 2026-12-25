# Holding a run

`workshop hold <[repo/]key> <reason>` puts a run aside while a decision about it is open. `workshop hold off <[repo/]key>` ends the hold.

You can hold a stopped run, with a `held_as` of `stop` or `wait`. You can also hold a finished run whose own PR is open and not merged. A reply or conflict run has no PR of its own. You can't hold any other run, or give a blank reason. A run agent or a Lead can't run it.

While the hold stands:

- The Operator takes no look, and the tick neither retries nor resumes.
- The tick doesn't carry the run on once its agent finishes in the pane.
- A branch in a stack follows the PR below it. On a conflict it waits for you.
- The run takes no slot.
- No [second check](second_check.md) or second AI review starts. One already running carries on, so [stop it with a note](note.md#--stop-ends-a-check-or-a-review).
- A `not safe` sends the run back only after the hold ends.
- A [rework plan](own_rework.md) that arrives waits for your yes, also after `hold off`.
- The tick doesn't [merge](land.md) its PR.
- The board lists the run under On hold with the reason. Where another run on its PR waits for you, the row is under Needs you instead.
- `workshop status` and `workshop explain` give the reason. In `--json` it is `hold_reason`.
- `workshop focus` prints no `stopped` line for it.
- [Its reason code](../../../../docs/reference/run-files.md#the-reason-code-of-a-stop) is `on-hold`. `workshop hold off` puts back the code of its last stop.

Your own acts still work, by command, board or work item comment. An act that sets the run going again ends the hold.

## An open question holds too

An open question from the Principal can name a run on its [`Holds up:` line](asks.md#a-question-from-the-principal). Write the name as `<repo>/<key>`. The tick then makes no look, retry or resume for that run. It leaves a conflict with the PR below too. A bare `#12` holds nothing. Unlike a hold, a question still lets the tick carry on from the pane. It holds no check, review or merge. `workshop focus` prints no `stopped` line for a named run.

Once you answer or drop the question, the next tick looks again. Sometimes the Principal must act on your answer. It holds the run before you answer.
