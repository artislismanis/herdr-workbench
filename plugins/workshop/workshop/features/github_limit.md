# GitHub's hourly limit

GitHub charges points for each call, and gives so many an hour. Once they run out, workshop waits. It goes on by itself.

## Runs wait until GitHub answers

A refused call gets one more try after a few seconds. A second refusal starts the wait. Each tick then makes one small call, and an answer ends the wait.

The wait also ends when GitHub resets the limit. Workshop reads that time from the headers of a real reply. It never asks `gh api rate_limit`, which can show points left while GitHub still refuses.

The wait lasts an hour where the reset time is unknown or further off.

- `workshop doctor` asks GitHub for most of its checks, and your own `gh` runs as usual. During a wait, `workshop` sends nothing but that one call each tick.
- A run with a step that needs GitHub stays `working`. `workshop status` gives the latest end of the wait.
- After the wait, saved merges and your retry of a stopped `ci` step go ahead. A push by anyone else during the wait stops the retry.
- A tick tries again to start a fix or a reply that the limit refused.
- Comments and moves on GitHub work items go later. The wait uses up none of their tries.
- The board says on its bottom line that the limit holds the runs.

A note, a drop or a clash fix can move a run off its step. A `not safe` from the [second check](second_check.md) can too. That run then stops waiting for the limit. Workshop also forgets your held retry and any `ci` command yet to start.

A stop forgets the held retry too, but it keeps the `ci` command. Your retry after the wait runs the command, and a pass drops it.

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

A caller can have used more points than it shows. The lists of PRs and [the shared read](#one-read-of-the-open-prs-serves-focus-and-the-tick) ask GitHub their cost. Any other call counts 1. A `304`, [below](#a-repeated-read-is-free-where-nothing-changed), counts 0.

`unplaced` holds calls of your agents, `workshop doctor`, your own `gh` and other machines. It misses points used between a tick and a reset.

## A repeated read is free where nothing changed

Workshop asks GitHub each time it reads these over REST. The call sends the `ETag` of the last answer. Where nothing changed, GitHub says `304` and takes no point. Workshop then uses the answer it saved.

- The list of open work items, for the board, the brief of a sweep and follow-ups
- The list of ready work items, for each tick, `workshop list` and `workshop doctor`
- The checks of each base branch, for `workshop focus`

Only a `304` brings back a saved answer. Where a saved answer is damaged, workshop asks GitHub in full. A refusal, a lost connection or any other error stops the read as usual.

The saved answers are in `~/.local/state/workshop/etags/`, a file for each read. You alone can open them, and each holds the `ETag` and the fields workshop uses. Workshop drops an answer after a day with no read of it. You can delete the folder. The next reads then take points again.

## One read of the open PRs serves focus and the tick

Workshop searches the repos in your config for open PRs. It reads up to 200, in pages of 50.

For each, it takes the state, draft mark, head, checks and clash. It saves them in `~/.local/state/workshop/open-prs.json`, with the time the read began.

| Who | Takes the saved file up to |
| --- | --- |
| `workshop focus` | 5 minutes old |
| The [watch](../../../../docs/how-to/review-a-pr.md#keeping-a-pr-green) on each tick | 2 minutes old |
| `workshop refresh` | No saved file: it asks GitHub |

An older, missing or damaged file means one new read. Where two processes need one at once, the second waits and takes the answer of the first. `workshop refresh` only takes a read that began after it asked.

GitHub gets 30 seconds to answer each page.

- A failed read leaves the old file and its old time. `workshop focus` then says `Can't tell`. The watch starts nothing, and no watch ends over the state of a PR.
- Where the file lacks a PR, workshop reads that PR by itself. A missing PR never counts as closed.
- The file leaves out PRs past the first 200 and any with over 100 checks. It also leaves out a PR where GitHub refuses part of the answer.
- The board doesn't use this file. It draws its rows from the PR lists in `board.json`.

## A read that decides asks GitHub in full

An agent can edit a saved answer, as [the deny rules](../../../../docs/reference/safety.md) don't stop a script. A `304` would then turn a red check green. No merge, update, start or rating rests on a saved answer. These reads ask in full, and each call takes a point:

- The checks of a commit, apart from those for `workshop focus`
- The queue, to queue a work item or check a start by the Operator
- The list of open work items, before a sweep closes a work item or comments on one
- The state and labels of a work item
- Your login

Workshop also reads a PR live before these:

- A merge, a push, an approval or a second check
- A fix or a reply from the watch
- An end of the watch over the state or age of the PR

Before a tick starts a listed work item, it asks GitHub about it in full. It skips one that is closed or lacks your label. `workshop status` then says why.

A [rating](rate.md) that picks its own work item makes the same check. It skips such a work item and gives no reason.

An edited saved answer can still hide a ready work item, so it doesn't start. Delete the folder to clear that.

An edited `open-prs.json` can hide a red check or a clash. That fools the watch and `workshop focus` until the next read.

## A poll of the PR lists has a cap

One poll reads the words of 1500 review threads at most. Past that cap, threads of merged PRs are the first with no words. You see only the file and line of those.
