## Rework that starts with no yes

A reply run can build its rework plan with no yes from you. It does that for a low-risk ticket on a draft PR that workshop opened. The build then runs `qa` and a fresh `ai-review`, as after your yes.

The [rules that hold a push](../../../../docs/how-to/review-a-pr.md#answering-comments-on-your-pr) apply as usual. The replies wait for your go. A change to a protected file [needs your yes](protected_edit.md) even then.

`workshop explain` says that the rework started without your yes, and why.

## Stops that need your yes

The card says which of these stopped the build:

| Stop | What workshop reads |
|---|---|
| No usable card, or it recommends no build | One card. Its `Fixes:` line lists the option it recommends |
| The report lacks its plan or its two last lines | `## Rework plan`, `Changes files:` and `Changes a done line:` |
| The plan changes a done line | `Changes a done line: yes`, as the agent wrote it |
| The plan changes a protected file | `.mcp.json`, or anything in a `.claude` folder |
| You sent a plan of this run back | The log of the run |
| Workshop can't pick one delivery run for the PR | The run files |
| The ticket has no done lines | `tasks.md` of the delivery run |
| The ticket isn't low risk, or has no known risk | Its profile cell, the run, your choice at prepare and its label |
| The rounds ran out | [The count of the second check](second_check.md#not-safe) |
| The PR isn't an open draft | GitHub, as the plan arrives |
| A person has commented on the PR | Reviews, comments and open threads from people with write access |
| The PR has more comments than one read holds | The same read |
| Workshop couldn't check | A read from GitHub, the tracker or a run file failed |

A comment that starts with your `comment_prefix` doesn't count. Workshop marks its own that way. Nor does a comment from a bot. Your own comment with no prefix does count.

Workshop checks once. A run that waits for your yes keeps waiting until you answer.

## The rounds

Each build with no yes uses one round on the delivery run. A failed [second check](second_check.md#not-safe) uses the same count. The limit is the one for review send-backs.

These clear the count on that run, even from the Lead. A retry, an answer or work sent back. An approve or a pass does not.

## Your pick on the card

A pick of the recommended option starts the build. Where a `Fixes:` line leaves that option out, the agent plans again instead. A pick of any other option sends the plan back.
