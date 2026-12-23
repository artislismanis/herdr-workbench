# Steering a run at work

`workshop note <[repo/]key> "<text>"` gives a run your guidance while it works. The run stays at its step. Workshop keeps the note until a builder has read it.

- A build agent at work hears the note at once.
- A `tasks` agent hears it at once too. The builder still reads it later.
- At any other step, the note waits for the next build prompt.
- The next `ai-review` and `security` prompts hold each note given to the run. A review that passed before the builder read the note runs again.
- The reviews can pass with a note still unread. The run then goes back to the builder, which uses up no round.

Where a note and the findings of a review differ, the builder follows the note. The text goes to the agents and to `answers.md` in the run folder. It never goes on the ticket or in `events.jsonl`.

`workshop status` marks a run whose note still waits for a builder. In `--json` the mark is `unread_note`.

## `--stop` ends the step

Use a plain note where the agent can take it and carry on. Use `--stop` where the work in hand is wrong or wasted.

`--stop` ends the agent or command at work, and the run stops for you. Edits with no commit stay in the worktree. At `proof`, Workshop first puts back the files of the change.

This stop counts as your own. The tick starts no agent, look or retry. Carry on with `workshop answer` at an agent step and `workshop retry` at any other. The next build prompt holds the note.

## A changed done line gets new tests first

With a plan in place, say whether the note changes one of its done lines. A call that leaves this out prints the lines and exits with an error. It changes nothing.

- `--no-done-line`: the note changes none of them.
- `--done-line <n> "<new line>"`: the note changes this one. Workshop saves the new line in `tasks.md` and leaves the others as they were.

For a changed line, Workshop ends the builder and sends the run to `acceptance-tests`. The build starts once that step passes. In a pipeline with no such step, the builder hears the new line at once.

## Refused notes

- A run that has finished, or one with no build step.
- A note that names a hidden test, as the builder must not see it.
- A call from the agent of a run or the lead of a workstream.

Workshop keeps a note for a stopped run and doesn't set the run going. `--stop` adds nothing there. A changed done line moves the run to `acceptance-tests`, where it waits for you.
