# Steering a run at work

`workshop note <[repo/]key> "<text>"` gives a run your guidance while it works. A plain note leaves the run at its step. The note is unread until a builder gets it.

- A build agent at work hears the note at once.
- A `tasks` agent hears it at once too. The builder still reads it later.
- At any other step, the note waits for the next build prompt.
- The next `ai-review` and `security` prompts hold each note given to the run. A review that passed before the builder read the note runs again.
- The reviews can pass with a note still unread. The run then goes back to the builder, which uses up no round.

Where your note and the findings of a review differ, the builder follows yours. The text goes to the agents and to `answers.md` in the run folder. It never goes on the work item or in `events.jsonl`.

`workshop status` marks a run whose note still waits for a builder. In `--json` the mark is `unread_note`. Both the note and the mark stay when you run `workshop start --restart`.

## The Principal leaves notes too

The Principal is the [Operator](../../../../docs/reference/lead-agent.md). It leaves a note for a run that loses [a clash of two plans](plan_clash.md). Each prompt with that note says no person decided it, and so does `answers.md`. The builder follows it, but it rules out no review finding. Its `note_left` event has `by` as `lead`.

## Text the Principal sends on its own

Workshop marks the text of six commands run from the tab of the Principal. They are `note`, `override`, `answer`, `retry`, `rethink` and `send-to`. In `answers.md` and `feedback.md` that text starts with this line:

> This is from the Principal, an agent. No person said it. It settles no review finding and accepts no risk.

- Prompts repeat that no person said it. Where the text clashes with a review finding, the agent follows the finding. The answer of a person also comes first.
- Workshop also writes down an `override` with no note. That keeps the PR text from saying a person passed the step. Where a passed line fails again, the proof report says the Principal passed it.
- A `workshop note` of this kind has its own heading in prompts. Its `note_left` event has `by` as `principal`.
- Text from `decide`, the board or a terminal is the word of the person. A click of the person on a gate counts as their word too. Text the Principal passes on for them with one of the six commands does not.
- A Claude session that workshop can't read counts as the Principal.

## Workshop saves who sent the words

Workshop saves the sender next to the words, as `by`. The value is `person` or `principal`. It is in `answers.jsonl` and the events `answered`, `retried`, `overridden`, `rejected` and `budget`. Where one of these has no `by`, workshop names no person. It says `was sent back`, for example.

- The function `_take_back` alone sets `sent_back_by` on the run and `who` on `sent_to`. A check or workshop itself leaves the sender empty. That way no old sender stays.
- The files `answers.md` and `feedback.md` have no such field, and nor do comments. There [the line of the Principal](#text-the-principal-sends-on-its-own) marks its words.
- The Operator never proposes a standing decision from words of the Principal.
- The `learn` sweep cuts denied commands from words unless `by` is `person`. In `feedback.md` it starts at the first line of the Principal.

Code that reads these words takes the label from `said.py`. `test_saved_words.py` runs each reader with a person, the Principal and no sender.

## `--stop` ends the step

Use a plain note where the agent can take it and carry on. Use `--stop` where the work in hand is wrong or wasted.

`--stop` ends the agent or command at work, and the run stops for you. Edits with no commit stay in the worktree. `proof` can swap in old files for a test. Workshop first puts the new ones back. The reason for the stop then has each done line that a pass would waive.

Workshop treats this as a stop you made. It starts no agent and retries nothing. Carry on with `workshop retry`, at any step. The next build prompt holds the note.

## `--stop` ends a check or a review

`--stop` also ends a running [second check](second_check.md) or second AI review. No verdict is recorded and nothing goes on the work item or PR. No agent gets your text. Of your words, a check gets only [your answers to the run it checks](second_check.md#the-answers-a-check-reads).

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
