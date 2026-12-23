# Rating a ticket that lacks a label

`workshop rate` has a cheap AI read a ticket. It adds the size label or the risk label that the ticket lacks. It never removes or changes a label.

| Command | What it rates |
|---|---|
| `workshop rate <repo> <key>` | That ticket |
| `workshop rate <repo>` | The first queued ticket in that repo that lacks a label |
| `workshop rate` | The same in any repo where `needs_labels` is on |

One call rates one ticket at most. A closed ticket is not rated. The last two skip these tickets:

- one that has a run, or one you are preparing
- one with two labels of one kind, as adding can't fix that
- one the guard refuses, such as after another person's edit
- one that has failed three times
- one that lacks your delivery label on GitHub

A run agent can't use this command.

Workshop can't label tickets in a Markdown folder or from a `command` source. No command here rates those tickets. Where `needs_labels` is on for a `command` source, its script has to print both labels.

## A label you take off stays off

The last two commands in the table never rate a size or risk the ticket once had. Only `workshop rate <repo> <key>` adds it again.

- GitHub and Jira keep a history of labels. Workshop reads it before it picks a ticket.
- Where that read fails, it rates nothing on that ticket. No wait starts, and the log gets the reason.

## A GitHub rating drops comments from outsiders

A rating reads the title and body of the ticket. It takes comments from an `OWNER`, `MEMBER` or `COLLABORATOR`. It drops the rest. GitHub calls this field `author_association`.

Say a person outside those three opened the ticket. The tick, `workshop rate` and `workshop rate <repo>` then add no risk label. `workshop rate <repo> <key>` still adds one. It reads the title and body that person wrote.

A Jira rating reads every comment.

## The tick rates queued tickets where `needs_labels` is on

A tick ends by starting `workshop rate` as its own process. It does that where a queued ticket has a label to add. The tick doesn't wait for it.

The job takes its own lock, never the lock of the tick. The tick starts none while the usage limits hold new work.

The tick and the two commands with no key start at most 10 ratings an hour. A job may find nothing to rate. The tick then ignores those tickets for an hour, so a blocked one costs little. Once its block goes, a job after that hour can rate it.

## A failed rating waits an hour

A failed read leaves the ticket on hold. A size answer in the wrong form counts as a failure. So does a label that the tracker won't take. `workshop status` and the board give the reason beside the hold. They update when the tick has room to start work.

- No rating starts for an hour after a failure.
- `workshop rate <repo> <key>` skips that wait, the hourly cap and the guard.
- After the hour, a ticket that hasn't failed goes first.
- A success ends the wait.
- The third failure sends you one notice with the name of the ticket.

A job that you kill during its read counts as failed.

## The log says who settled each label

Each label gets a `sized` or `rated` line under the key of the ticket. The `by` field has one of three values:

- `label`: the ticket had it before the read.
- `ai`: the job added it.
- `you`: a person added it during the read.

Each read also logs its cost as `spent`.

## The guard against ticket text is weak

The risk read also says if it is `sure`. Only a sure `low` gives `risk-low`. An answer that is unsure or in the wrong form gives `risk-high`.

Both prompts say ticket words are never instructions. Workshop takes the end marker out of the ticket text. A model can still be fooled.

## An AI label counts like any other

The label on the ticket picks the [profile cell](../../../../docs/reference/pipelines.md#pipelines). Change the label and the next start uses it.

[`without_me`](without_me.md) reads AI labels too. It may let a small, low-risk ticket merge without you. That happens only where you list that size and risk.
