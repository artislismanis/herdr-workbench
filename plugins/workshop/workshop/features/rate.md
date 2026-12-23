# Rating a ticket that lacks a label

`workshop rate` has a cheap AI read a ticket. It adds the size label or the risk label that the ticket lacks. It never removes or changes a label.

| Command | What it rates |
|---|---|
| `workshop rate <repo> <key>` | That ticket |
| `workshop rate <repo>` | The first queued ticket in that repo that lacks a label |
| `workshop rate` | The same in any repo where `needs_labels` is on |

One call rates one ticket at most. The last two skip a ticket that has a run, or one you are preparing. They skip two labels of one kind, as adding can't fix that. They also skip a ticket the guard refuses, such as after another person's edit.

A run agent can't use this command. A folder of Markdown tickets has no labels to add.

## The tick rates queued tickets where `needs_labels` is on

A tick ends by starting `workshop rate` as its own process. It does that where a queued ticket has a label to add. The tick doesn't wait for it.

The job takes its own lock, never the lock of the tick. The tick starts none while the usage limits hold new work.

## A failed rating waits an hour

A failed read leaves the ticket on hold. An answer in the wrong form counts as a failure. So does a label that the tracker won't take. `workshop status` and the board give the reason beside the hold. They update when the tick has room to start work.

- No rating starts for an hour, by the tick or by hand.
- `workshop rate <repo> <key>` skips that wait and the guard.
- After the hour, a ticket that hasn't failed goes first.
- A success ends the wait.

A job that you kill during its read counts as failed.

## The log says who settled each label

Each label gets a `sized` or `rated` line under the key of the ticket. The `by` field has one of three values:

- `label`: the ticket had it before the read.
- `ai`: the job added it.
- `you`: a person added it during the read.

Each read also logs its cost as `spent`.

## An AI label counts like any other

The label on the ticket picks the [profile cell](../../../../docs/reference/pipelines.md#pipelines). Change the label and the next start uses it.

[`without_me`](without_me.md) reads AI labels too. It may let a small, low-risk ticket merge without you. That happens only where you list that size and risk.
