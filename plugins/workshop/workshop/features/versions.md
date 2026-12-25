# Compare versions of your pipeline and prompts

Each run gets a short hash as it starts. The hash stands for the pipeline, prompts and settings the run starts with. The `claimed` event of the run holds it as `version`. Beside it, `parts` holds a short hash of each part. Use `workshop stats --by-version` to see whether a change helped.

## What goes into the hash

Workshop makes the hash from these:

- The pipeline the run gets, with its steps in order and all their settings.
- The name and settings of the profile cell. `max_usd` and `independent_review` count too.
- The text of each prompt the pipeline names. Where a repo or you replace one, that copy counts.
- `contract.md`, `reports.md` and each `workflow.md` the run reads.
- Files that workshop adds to some steps, such as `rubric.md` and `visible.md`.

The text of a file counts and its folder does not. Both arms of a [trial](trial.md) share one hash. `stats --by-arm` splits them.

## What is not in it

The hash leaves these out:

- The code of workshop and the version of Claude Code.
- The `CLAUDE.md` and `REVIEW.md` of a repo.
- The standards, and the list of what makes work high risk. `rubric.md` points a step at that list.
- Prompts of the lead.
- Prompts of steps that workshop adds during a run, such as `restack`.

## The parts of a version

A version has these parts:

- A prompt or another file, by its name. All `workflow.md` files count as one part.
- The order of the steps and the other settings of the pipeline, as `ticket steps`.
- The settings of one step, as `ticket.implement`.
- `settings of the cell`, such as its `max_usd` and `ladder`.

## Read the result

`workshop stats --by-version` prints a group for each change to one part, the newest first. The `before` line has the runs since the previous change of that part. The `after` line has the runs up to the next one. Cost and time are an average for each run.

A file serves many cells, so its group takes runs from each. A setting belongs to one cell. Workshop looks for its changes there. Cells or repos with the same change share a group, which lists its cells.

One last line counts the runs that logged a version without its parts. No group has them, as nothing says what changed.

The pass rate is rounds that passed over rounds with a verdict. That matches [the rows by arm](trial.md#read-the-result). The rate leaves out gates, commands, CI, proof and Copilot. None of them runs an agent.

A shadow verdict counts for the hash of its own run. You changed work it had passed: that is a false approval. Where it asked you and you changed nothing, the row counts a missed saving.

## Compare the two sides

- Two parts that change at once make two groups with the same runs. The figures can't tell you which of the two made the difference.
- The runs on each side came at different times, on different tickets. A [trial](trial.md) runs its arms over the same weeks.
- A prompt edit during a run changes its later steps. The hash stays the same.
- One side can mix runs from before and after a change to workshop.
- A restarted run counts under the hash of each start.

## JSON output

`--json` prints the groups in `changes`. Each has `part`, `was`, `now`, `cells`, `before` and `after`. `was` and `now` are the hashes of the part. The last two hold the fields below, save `version` and `cell`. `with_parts` and `no_parts` count the runs with and without parts.

It also prints `versions`, with a row for each hash and cell. The command leaves out runs with no hash. Each row has these fields:

- `version`, `cell`, `first_day` and `runs`.
- `verdicts`, `passed` and `pass_rate`.
- `rounds`, `usd`, `minutes` and `unpriced`.
- `judged`, `matched`, `false_approvals` and `missed_savings`.

`usd` and `minutes` are totals, and they leave out the spend of a scorer. A row with no cell reads `none`.
