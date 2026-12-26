## The lines that make a finding block

A finding sends work back only where it says why it matters. Two reviewers work by this rule: the [light review on trial](trial.md#send-back-only-the-faults-that-matter) and the [second check](second_check.md). Their prompts hold it in the same words.

A `blocking` finding needs these three lines in its body, each with words after the colon:

```
Reached by: how a person or a run meets the fault in normal use
Costs: what they lose
Caused by: the line of the change that causes it
```

Four faults always block and need none of the three. The body then has the line `Always blocks:` with one of these values:

- `done line`: a done line of the work item isn't met.
- `security`: a security fault. A heading that starts with the word `Security` counts too.
- `data`: lost or corrupt data.
- `empty test`: a test that tests nothing.

The second check has one exception. Where a done line goes against [your answer to the run](second_check.md#the-answers-a-check-reads), a miss of that line is a `note`. The other three still block, unless your answer settles that same point.

The prompts ask for the value alone. Workshop also takes it with other words, as in `Always blocks: security (path traversal)`. An `Always blocks:` line with none of these values counts for nothing. A line can be bold or a bullet. One in a code block doesn't count.

### A finding that shows no reason becomes a note

Workshop turns a `blocking` finding into a `note`, unless it has all three lines or is one of the four. On the three lines it checks that there are words, and never judges what they say. A `needs you` or `pre-existing` finding keeps its kind here. So does one that became `blocking` in [the check of `pre-existing` findings](pre_existing.md).

- The finding keeps its id, summary and body. In the heading, `blocking` becomes `note`. A line below says what it lacks.
- The PR text has it under `## Known gaps`. A note about security is only counted there.
- The event `downgraded` holds the ids and the step.
- The change of kind holds for the round. A reviewer who writes `blocking` again changes nothing.

A light review can end up with notes alone. Workshop then asks the reviewer for the verdict that fits. After two asks, workshop writes `PASS` itself.

Workshop goes by the prompt it sent for that round. Where that prompt didn't ask for the lines, each finding keeps its kind. The full review prompts, `security` and a second AI review never ask.
