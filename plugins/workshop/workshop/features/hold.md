# Holding a stopped run

`workshop hold <[repo/]key> <reason>` puts a stopped run aside while a decision about it is open. `workshop hold off <[repo/]key>` ends the hold.

Stopped means a status of `parked` or `waiting`. The command refuses any other run and a blank reason. A run agent or a workstream lead can't run it.

While the hold stands:

- The tick makes no lead agent look, retry or resume.
- The tick doesn't carry the run on once its agent finishes in the pane.
- The run takes no slot, as with any stopped run.
- `workshop status` and `workshop explain` give the reason. In `--json` it is `hold_reason`.
- `workshop focus` prints no `stopped` line for it.

Your own acts still work, by command, board or ticket comment. An act that sets the run going again ends the hold.

## An open question holds too

An open question from the Lead can name a run on its [`Holds up:` line](asks.md#a-question-from-the-lead). Write the name as `<repo>/<key>`. The tick then makes no look, retry or resume for that run. The tick skips a bare `#12`.

Once you answer or drop the question, the next tick looks again. The Lead may need to act on the answer first. It puts the run on hold before that.
