## The list of open decisions

`workshop needs-you` lists every decision that waits for you, each with a number. `--json` gives them under `decisions`, so a session or a page reads the whole card.

The list holds these:

- A stopped run, a gate or a run that waits for a talk
- A draft to review or post, and a drafted follow-up ticket
- Your own PR that is ready to merge, and a merge go that was dropped
- A question from the Lead

The ones that most runs wait on come first. A run waits on another through a file hold or from above it in a stack. A snoozed one comes last.

A number stays while its decision waits. A new stop gets a new number. Numbers run to 999, then start at 1 again.

## Answering by number

`workshop decide <number> <choice>` takes `yes` for the recommendation, the number of an option, `talk` or your own words. It sends what the board would send for that row of the card. A stop with several questions takes one answer, so give it in words.

Some choices wait for your own key, and the entry then names it. A draft waits for `prefix+shift+u`. A merge that [`without_me`](without_me.md) keeps from the Lead waits for `M` on the board, or `a` for the PRs a run listed.

## A question from the Lead

`workshop ask <file>` adds one. The file holds the lines of a [decision card](../prompts/decision.md), plus `Holds up:`. Name what waits as `<repo>/<key>` on that line, as the list counts them. `workshop ask drop <number>` takes one back.

## The record

Each answer to a listed decision logs a `decided` event: see `workshop events`. That covers `answer`, `approve`, `merge` and the other commands, and a key on the board. An answer in a ticket comment or in the pane of an agent clears the entry and logs nothing.
