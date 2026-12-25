# The question first

A row under `Needs you` opens on what it asks.

On a window of 130 columns or more, the detail is on the right. It follows the row you pick. `enter` opens it at full width.

It has these parts, in this order:

- The number of the decision and the question, then the work item.
- `Why now`.
- Each option in full, with the number it has on the card from `a`. The recommended one is first, with a mark.
- The recommendation.
- The keys, then a line marked `Steps, log and cost`. The rest of the detail is below.

A stop can have more than one question. They come in order, each with its options. A red base or a draft has no options.

A row under `Parked` or `Merging by itself` asks nothing. Its detail has no question.

## Two runs on one PR

The keys on a PR act on one run. A fix, reply or review comes before the work item. You see the question of that run and never of another. The list has the number of that same question.

That run can have no question. You then see its state without options, and the list has no number. This happens in two cases:

- The run is at work. No keys show.
- The run is a fix, and you gave your go on the PRs it lists. `a` still opens its card. The keys show at the top.

Other runs on the PR can wait for you too. `workshop needs-you` lists their questions.

A drafted reply has a question and no keys. A red base is the one exception. Its row has the question on the base. A run that waits on the PR doesn't change that.

## Its keys

Each key works by a click too. `v` shows where there is a report. `ctrl+d` shows where the run has a workspace.

| Key | What it does |
| --- | --- |
| `a` | Opens the card |
| `t` | Opens the card with the talk picked. `enter` starts it |
| `v` | Opens the report of the stopped step. `esc` goes back |
| `ctrl+d` | Opens the diff in hunk, as from the card |

`d` drops the run.

The board asks git for a diff when you press `ctrl+d`. Where there is none, it says so. The keys go away while you type in a card or a filter.

## A stop a guard made

A guard stops a run for one of three things. They are changed hooks, a committed secret and a push by someone else.

To go on is to accept what the guard found. That has to be your own call.

- No row has the `(recommended)` mark. The card says what you accept if you go on.
- The question is the reason of the stop. The card leaves out what any agent wrote.
- `workshop needs-you` gives no recommended option. `workshop decide <number> yes` is refused.
- One stop accepts nothing: `Someone else pushed to` the branch. A retry there stops the run again until the worktree has their work. Merge their commits into it. Where the stop gives a command, run that instead.

## A card the board can't read

You get the reason of the stop, then what went wrong. The board still draws. `a` gives the same message.

## Clicks that count

On a wide window, a click can pick another row. Where its run has a question, the board logs a `board_ask` event with `peeked`.

A click on the row shown on the right logs nothing. As the board opens, that is the top row. A move by key logs nothing either.

`workshop events` lists the fields.
