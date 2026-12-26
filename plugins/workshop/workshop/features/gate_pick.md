# A pick at a gate

At the gate of a plan you pick an option on a card. The option the plan is built on approves the plan, and the build starts. Any other option sends the plan back.

## The line on the card

The agent that writes the plan can add a line to each card, such as `Built on: 1`. It has the number of the one option the plan is built on. The [prompt](../prompts/built-on.md) tells the agent to add it only if that option needs no change to the plan. Workshop gives that prompt only to an agent whose report you read at the gate of a plan.

These count as no line, and the card opens all the same:

- A blank line, or one that holds more than one number.
- The number of an option the card does not have.
- Two such lines on one card.

With no line, each option sends the plan back as a change. The card of a rework then goes by [its `Fixes:` line](own_rework.md#your-pick-on-the-card).

## The build starts, or the plan goes back

A pick does the same on the board and through `workshop decide`. So does a click in the [question box of the Principal chat](without_me.md#settling-a-gate-on-your-click). Each option says what its pick does, such as `(starts the build)`. Workshop never sends that text to an agent.

A report can hold more than one card. The build starts only where each pick is the option its card names. If any pick differs, the plan goes back with all your picks. `Agree` picks the option the plan is built on. Where one card lacks the line, the whole set works as if none had it.

- `yes` at `decide` takes the recommended options. It starts the build only where those are the built-on ones.
- `Start building` accepts the plan as it is, with no answer saved.
- Words you type on the board stay a change to the plan.

## Your pick goes to the next agents

Workshop saves each question and the words of your pick in `answers.md`. It does so before the run leaves the gate. The test writer and the builder are told to treat that answer as settled.

`workshop approve <key> <words>` takes only the words of the built-on option on the card as it stands. A pick from an old card starts no build.

Workshop also saves each pick in `answers.jsonl` in its state folder. Each entry has the question and who sent the pick. The [second check](second_check.md#the-answers-a-check-reads) reads your picks there.

## A work item that is being planned

A repo can put a gate in its own [prepare pipeline](../../../../docs/reference/work-items.md#backlog). There the pick settles the plan and never queues the work item. A yes to a design is no yes to a build.

Where the gate has the label `designed`, workshop then asks whether to queue the work item. An approve with no pick asks nothing. `workshop needs-you` gives the question a number, and the board has a row for it on Now. Both give the size and the risk. They also say what the work item waits on and which runs share its files.

- `yes` queues the work item, under the rules of `workshop queue`.
- `no` leaves it at `designed`.
- The question goes once someone queues, starts or closes the work item some other way.
- A pipeline that goes on to a `queue` step asks there instead.

## A work item the saved backlog lacks

Workshop reads the newest 200 open issues from GitHub at most. From Jira it reads the 100 open work items of the repo that changed last. A list that long can lack an open work item.

If the saved list has fewer than 100 work items, workshop takes a missing work item as closed. If the list is longer or had a read error, the question stays. Each timed tick then looks the work item up at its source, such as GitHub. If it is closed or queued there, workshop drops the question.

## The facts in the question on the queue

Workshop reads the facts once, when you settle the gate. The question keeps them as they were, even if the work item or another run changes later.

To find the runs that share files, workshop takes the list from the design talk. With no such list, it reads the `FILES:` line in the report you approved at the gate. It compares that list with each build in the repo that hasn't merged or been dropped.

A fact workshop can't read says `not known`, with the reason. The question still opens, with the other facts.

- `nothing` for shared files means workshop read the list and no run matched it.
- With no list, or a word such as `none` in its place, shared files are `not known`.
- For a run with no list, workshop says `not known` and names the run.
- A size or risk is `not known` where no label or prepare talk gave one.

## Gates that take no pick as a yes

- An analysis report, or the proposals of a sweep.
- A release, or a check after the merge.
- A diff rule, or the push of a CI fix.
