Two fixes have failed, and both rested on the same theory of the failure:

1. {first}
2. {second}

Don't try a third fix yet. First show what is wrong. What failed is in {where}, and the ticket or PR is in `{run}/brief.md`.

Run one diagnostic: the failing check again with more output, a minimal repro or a probe. Then write `{run}/premise.md` with:

- A line `PREMISE: <what you now believe is wrong>`, different from both above.
- A `## Diagnostic` section after it, holding the command you ran and its output, as it was.

Change no files in the checkout, so put any scratch file in `{run}`. Write no report. Then end your turn: workshop checks your premise against the output and tells you whether to go on.

If only a person can settle something and no safe choice exists, write the one question to `{run}/ask.md` and stop.
