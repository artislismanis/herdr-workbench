## The list of open decisions

`workshop needs-you` lists each decision that waits for you, each with a number. `--json` gives them under `decisions`, so a session reads the whole card. Without `--json`, a question on the queue still lists [its facts](gate_pick.md#the-facts-in-the-question-on-the-queue).

The list holds these:

- A stopped run, a gate or a run that waits for a talk
- A draft to review or post, and a follow-up work item
- Your own PR that is ready to merge, and a merge go that was dropped
- Your own PR that the tick marked ready, then left to the Principal
- Your own PR whose merge you cancelled
- A question from the Principal
- [Whether to queue a work item](gate_pick.md#a-work-item-that-is-being-planned), once a pick settles its design
- A red base, someone else's PR to review, and a PR of yours to fix, respond to or take out of draft

A PR to fix, respond to or take out of draft gets no second entry to merge it. Where your merge go on it was dropped, `Why now` says so.

The ones that hold up the most work items come first. A snoozed one comes last, and so does one that [merges by itself](land.md#where-the-board-lists-it) or is on [hold](hold.md). A tie goes by the type of row, then age. `--json` lists the work items under `holds`, each as `<repo>/<key>`.

A decision holds up these:

- Its own work item
- Each run that waits on it, by a file hold or a stack
- Each later part of its split design that has no run yet
- For a question from the Principal, the work items it names and those that wait on them

A work item whose PR has merged or closed does not count. Nor does one whose run workshop dropped because someone closed the work item. A follow-up work item holds up nothing.

A number stays while its decision waits. A new stop gets a new number, and so does a push to a PR that is ready to merge. Numbers run to 999, then start at 1 again.

## Answering by number

`workshop decide <number> <choice>` sends what the board sends for that choice. What it takes depends on the entry:

| Entry | Choices |
|---|---|
| A stopped run or a gate | `yes` for the recommendation, the number of an option, `talk` or your own words |
| A stop with several questions | `talk`, your own words, or `yes` if each question has a recommendation. The entry gives each one |
| A run that waits for a talk | `talk` or `yes` |
| A merge | `yes` or `1`. If the list lacks the head commit, `decide` merges nothing. Give `1` where there is no recommendation. There are four such cases: a cancelled merge, a dropped go, a PR its second check holds and a ready PR the tick left to the Principal. `Why now` gives the reason |
| A follow-up work item | `1` files it and `2` skips it |
| A question from the Principal | `yes`, a number, `talk` or your own words |
| Whether to queue a work item | `yes` or `1` queues the work item. `no` or `2` leaves it at `designed` |
| A `red`, `review`, `fix`, `respond` or `ready` entry | None. `decide` sends nothing and names the key or command to use |

A card at a gate can name the option [the plan is built on](gate_pick.md). Each label then says what its pick does.

You can type the label of an option in place of its number, with or without that text. `talk it through` counts as `talk`. Other words you type at a gate reject it, apart from `yes` and `talk`. `decide` refuses words such as "approve the plan". It knows a list of them, so check how you phrase a change. For `Drop it` or a send back, it names the command to run.

What `decide` sends counts as the word of the person. That holds when the Principal runs it. It [marks the text of some other commands](note.md#text-the-principal-sends-on-its-own) that the Principal sends on its own.

An answer can wait while workshop is busy. A run can ask something new in that time. `decide` then sends the run nothing. It says the decision is gone. A merge sends the commit in the list instead.

Some choices wait for your own key. Once you have tried `decide`, the entry names that key in `your_key`:

- A draft of a PR or of replies waits for `prefix+shift+u`.
- A merge that [`without_me`](without_me.md) keeps from the Principal waits for `M` on the board.
- A PR leaves the list as soon as your merge of it passes.
- PRs that a run listed wait for `a` on the board, under the same rule.

## An answer lands on one stop

A command can wait while workshop is busy. It checks the stop again once it has the lock. If the run has moved, it sends nothing and says so. It logs no `decided` event either.

A run has moved once it stops again, even with the same words. A new step or reason counts too. So does a new turn of a talk, or going back to work.

- From the board, a command checks against the stop of the card. The board passes it in `WORKSHOP_STOP`. A talk takes no lock, so only the board checks it.
- In a terminal, `approve`, `send-to`, `answer`, `retry`, `override` and `merge-listed` check. Each notes the stop as it starts. A move before that goes unseen.
- In a terminal, `drop`, `rethink`, `resume`, `published` and `apply-edit` skip this check.
- `override` and `send-to` also work on a run with no stop. A run that stops as they wait refuses them.
- `decide` refuses a run that has moved. From the board, it also refuses a number given to a new question.

## A gate in the Principal chat

The Principal settles a gate only after [your click in a question box](without_me.md#settling-a-gate-on-your-click). There `decide` refuses a gate with no click, or with another choice than the one you picked.

## A question from the Principal

`workshop ask <file>` adds one. The file holds the lines of a [decision card](../prompts/decision.md), plus `Holds up:`. Name what waits as `<repo>/<key>` on that line. The count of work items it holds up starts from those names. While the question is open, the tick makes no [look, retry or resume](hold.md#an-open-question-holds-too) there. `workshop ask drop <number>` takes one back. On the board, the question is [a row on Now](../../../../docs/reference/board.md#questions-from-the-principal).

## The record

An answer by command or by a key on the board logs a `decided` event: see `workshop events`. Its `place` is the spot of the decision on the list, from 1. An answer in a work item comment or in the pane of an agent clears the entry and logs nothing.
