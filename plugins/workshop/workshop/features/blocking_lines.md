## The lines that make a finding block

A finding sends work back only where it says why it matters. Two reviewers work by this rule: the [light review on trial](trial.md#send-back-only-the-faults-that-matter) and the [second check](second_check.md). Their prompts hold it in the same words.

A `blocking` finding has these three lines in its body, each with words after the colon:

```
Reached by: how a person or a run meets the fault in normal use
Costs: what they lose
Caused by: the line of the change that causes it
```

Four faults always block and need none of the three. The body then has the line `Always blocks:` with one of these values:

- `done line`: a done line of the ticket isn't met.
- `security`: a security fault. A heading that starts `Security:` counts too.
- `data`: lost or corrupt data.
- `empty test`: a test that tests nothing.

Any other value counts for nothing. A line can be bold or a bullet. One in a code block doesn't count.

### Workshop turns the rest into notes

Workshop reads the lines, and turns a `blocking` finding that lacks one into a `note`. It checks that there are words, and never judges what they say. A `needs you` or `pre-existing` finding keeps its kind.

- The finding keeps its id, heading and body. A line below the heading says what it lacks.
- The PR text has it under `## Known gaps`. A note about security is only counted there.
- The event `downgraded` holds the ids and the step.
- The change of kind holds for the round. A reviewer who writes `blocking` again changes nothing.

A light review can end up with notes alone. Workshop then asks the reviewer for the verdict that fits. After two asks, workshop writes `PASS` itself.

Workshop goes by the prompt it sent for that round. Where that prompt didn't ask for the lines, each finding keeps its kind. The full review prompts, `security` and an independent review never ask.
