## Rework that starts with no yes

A reply run can build its rework plan with no yes from you. It does that for a low-risk work item on a draft PR that workshop opened. The build then runs `qa` and a fresh `ai-review`, as after your yes.

The [rules that hold a push](../../../../docs/how-to/review-a-pr.md#answering-comments-on-your-pr) apply as usual. The replies wait for your go. A change to a protected file [needs your yes](protected_edit.md) even then.

`workshop explain` says that the rework started without your yes, and why.

## Stops that need your yes

The card says which of these stopped the build:

| Stop | What workshop reads |
|---|---|
| No usable card, or it recommends no build | One card. Its `Fixes:` line lists the option it recommends |
| The plan is built on an option the card does not recommend, or leaves off its `Fixes:` line | The `Built on:` line, where the card has one |
| The report lacks its plan or its two last lines | `## Rework plan`, `Changes files:` and `Changes a done line:` |
| The plan changes a done line | `Changes a done line: yes`, as the agent wrote it |
| The plan changes a protected file | `.mcp.json`, or anything in a `.claude` folder |
| You or the Principal sent a plan of this run back | The log of the run, with who sent it where that is saved |
| Workshop can't pick one delivery run for the PR | The run files |
| The delivery run is [on hold](hold.md) | The run files, as the plan arrives |
| The work item has no done lines | `tasks.md` of the delivery run |
| The work item isn't low risk, or has no known risk | Its profile cell, the run, your choice at prepare and its label |
| The rounds ran out | [The count of the second check](second_check.md#not-safe) |
| The PR isn't an open draft | GitHub, as the plan arrives |
| A person has commented on the PR | Reviews, comments and open threads from people with write access |
| The PR has more comments than one read holds | The same read |
| Workshop couldn't check | A read from GitHub, the tracker or a run file failed |

Comments from people with write access count. A comment from a bot doesn't. Nor does yours if it starts with your `comment_prefix`, the mark on workshop posts.

Workshop checks once. A run that waits for your yes keeps waiting until you answer.

## The rounds

Each build with no yes uses one round on the delivery run. A failed [second check](second_check.md#not-safe) uses the same count. The limit is the one for review send-backs.

These clear the count on that run, even from the Principal. A retry, an answer or work sent back. An approve or a pass does not.

## Your pick on the card

A card with a `Built on:` line goes by [the option it names](gate_pick.md). A pick of that one starts the build, and any other sends the plan back.

With no such line, a pick of the recommended option starts the build. The `Fixes:` line must list that option. A pick of any other option sends the plan back. Where the line leaves the recommended option out, the agent plans again. That option can mean "build nothing".
