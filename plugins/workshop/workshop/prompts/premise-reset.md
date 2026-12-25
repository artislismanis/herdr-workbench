Two fixes have failed, and both rested on the same theory of the failure:

1. {first}
2. {second}

Don't try a third fix yet. First show what is wrong. What failed is in {where}, and the work item or PR is in `{run}/work-item.md`.

Run one diagnostic: the failing check again with more output, a minimal repro or a probe. Then write `{run}/premise.md` with:

- A line `PREMISE: <what you now believe is wrong>`, different from both above.
- A `## Diagnostic` section after it, holding the command you ran and its output, as it was.

{own-tests}

Send all output of a test or lint run to a file in your scratchpad, then read the summary lines from that file. Never run a suite again to see its result. Copy the lines that show the cause from that file into `## Diagnostic`, as they were, not only the summary.

Run a full test suite or a full lint as `workshop suite -- <command>`. Only one then runs at a time on this machine. Put `cd` and variables before `workshop`. The wait can pass the time limit of one Bash call. So run it in the background and wait for it to end. Named test files need no wrapper.

Change no files in the checkout, so put any other scratch file in `{run}`. Write no report. Then end your turn: workshop checks your premise against the output and tells you whether to go on.

If only a person can settle something and no safe choice exists, write the one question to `{run}/ask.md` and stop.
