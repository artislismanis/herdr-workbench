# GitHub's hourly limit

GitHub charges points for each call, and gives so many an hour. Once they run out, workshop waits. It goes on by itself.

## Runs wait until GitHub answers

A refused call gets one more try after a few seconds. A second refusal starts the wait. Each tick then makes one small call, and an answer ends the wait.

The wait also ends when GitHub resets the limit. Workshop reads that time from the headers of a real reply. It never asks `gh api rate_limit`, which can show points left while GitHub still refuses.

The wait lasts an hour where the reset time is unknown or further off.

- `workshop doctor` asks GitHub for most of its checks, and your own `gh` runs as usual. During a wait, `workshop` sends nothing but that one call each tick.
- A run with a step that needs GitHub stays `running`. `workshop status` gives the latest end of the wait.
- After the wait, saved merges and answers at a stopped `ci` step go ahead. A push by anyone else stops the answer.
- A tick tries again to start a fix or a reply that the limit refused.
- Comments and moves on GitHub tickets go later. The wait uses up none of their tries.
- The board says on its bottom line that the limit holds the runs.

A note, a drop or a clash fix can move a run off its step. A `not safe` from the [second check](second_check.md) can too. That run then stops waiting for the limit. Workshop also forgets its held answer and any `ci` command yet to start.

A stop forgets the held answer too, but it keeps the `ci` command. Your answer after the wait runs the command, and a pass drops it.

## The log gets the points each hour

Once an hour, a tick logs a `github_points` event. To count the points, a tick outside a wait calls GitHub once per limit. It keeps two headers of the reply and drops the rest.

GitHub limits REST and GraphQL calls apart, so the event splits them too. A call that moves a run on counts as `step`, whoever started it.

| Caller | What it counts |
| --- | --- |
| `board` | Other calls of the board and the commands it sends |
| `tick` | Other calls of a tick |
| `step` | Calls that move a run on |
| `command` | Other calls of your commands |
| `unplaced` | Points GitHub counted beyond those of the callers above |

A caller can have used more points than it shows. Only the queries for the lists of PRs ask GitHub what they cost, and any other call counts 1. A `304`, [below](#a-repeated-read-is-free-where-nothing-changed), counts 0.

`unplaced` holds calls of your agents, `workshop doctor`, your own `gh` and other machines. It misses points used between a tick and a reset.

## A repeated read is free where nothing changed

Workshop asks GitHub each time it reads these over REST. The call sends the `ETag` of the last answer. Where nothing changed, GitHub says `304` and takes no point. Workshop then uses the answer it saved.

- The list of open tickets, for the board, the brief of a sweep and follow-ups
- The list of ready tickets, for each tick, `workshop list` and `workshop doctor`
- The checks of each base branch, for `workshop focus`

Only a `304` brings back a saved answer. Where a saved answer is damaged, workshop asks GitHub in full. A refusal, a lost connection or any other error stops the read as usual.

The saved answers are in `~/.local/state/workshop/etags/`, a file for each read. You alone can open them, and each holds the `ETag` and the fields workshop uses. Workshop drops an answer after a day with no read of it. You can delete the folder. The next reads then take points again.

## A read that decides asks GitHub in full

An agent can edit a saved answer, as [the deny rules](../../../../docs/reference/safety.md) don't stop a script. A `304` would then turn a red check green. No merge, update, start or rating rests on a saved answer. These reads ask in full, and each call takes a point:

- The checks of a commit, apart from those for `workshop focus`
- The queue, to queue a ticket or check a start by the lead agent
- The list of open tickets, before a sweep closes a ticket or comments on one
- The state and labels of a ticket
- Your login

Before a tick starts a listed ticket, it asks GitHub about it in full. It skips one that is closed or lacks your label. `workshop status` then says why.

A [rating](rate.md) that picks its own ticket makes the same check. It skips such a ticket and gives no reason.

An edited saved answer can still hide a ready ticket, so it doesn't start. Delete the folder to clear that.

## A poll of the PR lists has a cap

One poll reads the words of 1500 review threads at most. Past that cap, threads of merged PRs are the first with no words. You see only the file and line of those.
