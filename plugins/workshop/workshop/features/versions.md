# Compare versions of your pipeline and prompts

Each run gets a short hash as it starts. The hash stands for the pipeline, prompts and settings the run starts with. The `claimed` event of the run holds it as `version`. Use `workshop stats --by-version` to see whether a change helped.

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

## Read the result

Each row holds one hash and its cell, with its first day. Cost and time are an average for each run.

The pass rate is rounds that passed over rounds with a verdict. That matches [the rows by arm](trial.md#read-the-result). The rate leaves out gates, commands, CI, proof and Copilot. None of them runs an agent.

A shadow verdict counts for the hash of its own run. You changed work it had passed: that is a false approval. Where it asked you and you changed nothing, the row counts a missed saving.

## Compare rows

- Compare rows of the same cell. A prompt edit makes a new hash in each cell that names the prompt.
- `contract.md` is in each hash. An edit there starts new rows, with a run or two each at first.
- A prompt edit during a run changes its later steps. The hash stays the same.
- One row can mix runs from each side of a change to workshop.
- A restarted run counts under the hash of each start.

## JSON output

`--json` prints the rows in `versions`. The command leaves out runs with no hash. Each row has these fields:

- `version`, `cell`, `first_day` and `runs`.
- `verdicts`, `passed` and `pass_rate`.
- `rounds`, `usd`, `minutes` and `unpriced`.
- `judged`, `matched`, `false_approvals` and `missed_savings`.

`usd` and `minutes` are totals, and they leave out the spend of a scorer. A row with no cell reads `none`.
