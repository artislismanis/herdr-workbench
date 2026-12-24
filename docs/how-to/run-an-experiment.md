---
type: How-to
title: "Run an experiment"
description: "Say what a change to workshop should improve, then test it."
tags: ["evals", "trial", "stats"]
status: draft
---
Treat a change to the prompts, models, steps or board of workshop as a guess. Keep it where a test shows it gains more than it costs. A bug fix needs no experiment where it restores documented behaviour and no more. Its test, which fails without the fix, is the proof.

## Write it down first

Copy this into the plan or the PR. Set the bar before the first run, so the result can't move it.

```markdown
## Experiment

- Story: as <who>, I <see or do what>, so <why>.
- Hypothesis: <the change> will <move what>, with no harm to <what>.
- Measure: <the number>, and what it reads today.
- Test: <offline or field>, and how many runs.
- Bar: keep it if <result>. Otherwise <reword or drop it>.
```

## Test agent output offline

Use the paid eval lane for anything an agent writes. It runs the cases of a step against a real model. Each case grades the output against its rubric, in `graders/`. It costs real usage. A command stops at $8 unless you pass `--max-cost-usd`. The votes of the judge cost extra. Some steps have no cases in `plugins/workshop/evals/`. Add a case for one first, or test it in the field.

```bash
plugins/workshop/evals/run.sh --step tasks --runs 3 --out ~/experiment-before   # on main
plugins/workshop/evals/run.sh --step tasks --runs 3 --out ~/experiment-after    # on your branch
```

Run both from the repo root. Use at least three runs, as one run of a case can flip on its own. To grade two sets of prompts blind, use the [promotion lane](../../plugins/workshop/evals/README.md#promotion-lane). It takes `tasks` and `ai-review`, and needs held-out cases first.

## Test in the field

| Test | Fits | Read it with |
| --- | --- | --- |
| Before and after | a prompt, model or step | [`workshop stats --by-version`](../../plugins/workshop/workshop/features/versions.md) |
| Two arms | a model or a prompt, on a step with `fresh = true` | [`workshop stats --by-arm`](../../plugins/workshop/workshop/features/trial.md) |

A trial sends some runs to each arm over the same weeks.

Each run gets a version hash from its pipeline, prompts and settings. The hash leaves out the code of workshop. Compare a change to code by date. Run `workshop stats --share` before you merge. Later, run `workshop stats --share --since <date of merge>`. Compare the two files.

## Stop when more stops helping

For anything with passes or rounds, test 0, 1 and 2 of them. Keep the lowest count that no higher one beats.

## Record the result

Put the figures and the call in the PR that keeps or drops the change. A lasting finding also gets a page in `docs/explanation/`, listed in its `index.md`.

- Kept: [Review on Sonnet outside the high-risk cells](https://github.com/artislismanis/herdr-workshop/pull/740). Its PR holds the offline figures and what to watch.
- Dropped: [a hook for big tool output](../explanation/tool-output.md). It saved about 5% of the cost of `implement`. The bar was 10%, set before the runs.
