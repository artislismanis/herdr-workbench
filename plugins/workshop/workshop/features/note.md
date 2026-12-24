# Steering a run at work

`workshop note <[repo/]key> "<text>"` gives a run your guidance while it works. A plain note leaves the run at its step. The note is unread until a builder gets it.

- A build agent at work hears the note at once.
- A `tasks` agent hears it at once too. The builder still reads it later.
- At any other step, the note waits for the next build prompt.
- The next `ai-review` and `security` prompts hold each note given to the run. A review that passed before the builder read the note runs again.
- The reviews can pass with a note still unread. The run then goes back to the builder, which uses up no round.

Where your note and the findings of a review differ, the builder follows yours. The text goes to the agents and to `answers.md` in the run folder. It never goes on the ticket or in `events.jsonl`.

`workshop status` marks a run whose note still waits for a builder. In `--json` the mark is `unread_note`. Both the note and the mark stay when you run `workshop start --restart`.

## The Lead leaves notes too

The Lead is the [lead agent](../../../../docs/reference/lead-agent.md). It leaves a note for a run that loses [a clash of two plans](plan_clash.md). Each prompt with that note says no person decided it, and so does `answers.md`. The builder follows it, but it rules out no review finding. Its `note_left` event has `by` as `lead`.

## `--stop` ends the step

Use a plain note where the agent can take it and carry on. Use `--stop` where the work in hand is wrong or wasted.

`--stop` ends the agent or command at work, and the run stops for you. Edits with no commit stay in the worktree. `proof` can swap in old files for a test. Workshop first puts the new ones back. The reason for the stop then has each done line that a pass would waive.

Workshop treats this as a stop you made. It starts no agent and retries nothing. Carry on with `workshop answer` at an agent step and `workshop retry` at any other. The next build prompt holds the note.

## `--stop` ends a check or a review

`--stop` also ends a running [second check](second_check.md) or independent review. No verdict is recorded and nothing goes on the ticket or PR. No agent gets your text, as a checker takes no word from a person.

`workshop retry` starts it again and `workshop drop` ends it. A dropped check starts none on that commit, but a new commit gets one. A dropped review gets no new one. A merge that waited for a check or review still waits for you.

Workshop refuses a plain note to a check or review.

## A changed done line gets new tests first

With a plan in place, say whether the note changes one of its done lines. A call that leaves this out prints the lines and exits with an error. It changes nothing.

- `--no-done-line`: the note changes none of them.
- `--done-line <n> "<new line>"`: the note changes this one. Workshop saves the new line in `tasks.md` and leaves the others as they were. Leave one note for each line you change.

A changed line sends a run at or past `acceptance-tests` back there. Workshop first ends the agent or command at work. The build starts once that step passes. Any other run gets the line like a plain note.

## A note starts no stopped run

Workshop keeps the note and doesn't set the run going. `--stop` adds nothing. A changed done line can move the run to `acceptance-tests`. It waits for you there. The reason it stopped stays first on the card. That reason can warn of changed hooks or a secret. A question from the AI review comes off the card once the run moves.

## A note cut short can leave the run stopped

This is for `--stop`, and for a changed done line at or past `acceptance-tests`. Workshop first saves the run as stopped and keeps the note. A kill after that save leaves it stopped. After a changed done line, leave the note again before you retry. The build would otherwise use the old hidden tests.

## Refused notes

- A run that has finished, or one with no build step. `--stop` still works on a running check or review.
- A note that names a hidden test, as the builder must not see it.
- A call from the agent of a run or the lead of a workstream.
