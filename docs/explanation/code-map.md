---
type: Explanation
title: "A code map for the agents"
description: "Research on whether agents should be handed a generated code map, from recorded runs and a paid trial."
tags: ["code-map", "agents", "research"]
status: draft
---
Research for work item 549, on herdr-workbench's recorded runs from 2026-11-28 to 2026-12-16 and a paid trial on 2026-12-16. The idea is from [herdr-software-factory](https://github.com/esharif20/herdr-software-factory) (MIT), which gives its lead a generated code map and reports a start of about 11k tokens against 60k, from single self-reported runs. Nothing here is built or configured.

## Recommendation

**Don't build the map into any step.** No step got cheaper or found more with it.

- In all 3 valid pairs the map arm billed more, by 3% to 24%. They rest on 2 work items and 1 run a cell.
- It is about 12k tokens, 25% to 42% of a step's median code orientation, and is read again on every turn.
- Agents still read the code. With the map, the code read before the boundary went from 43k tokens to 30k in one valid pair, barely moved in another (18k to 17k) and rose in the third (18k to 21k).
- No review replay found the bug the original review found, with or without the map (0 of 3 without, 0 of 2 with a whole map), so the trial shows no quality gain. It can't show a loss either.

With 1 run a cell, one run can flip any one row. What would change the answer: a repo far larger than this one (520 tracked files, about 45k lines of Python), where finding the right file costs more than reading it, or a measurement with several runs a cell.

## What orientation costs today

From Claude Code's transcripts, joined to each step's `spent` event by its time window. 552 of 566 rounds reproduce the event's turns and dollars, and 10 rounds had no transcript left.

- **Orientation** is what `Read`, `Grep`, `Glob` and read-only Bash returned before the step's boundary, in the session and its subagents. Reads of workshop's own files (work item, prompt, standards) are counted apart, as a map can't replace them.
- **Boundary:** for `build`, the first change to the checkout. For `tasks` and `ai-review`, the first write of their report.
- **Tokens** are each turn's growth in input, less the turn's own output, split between its results by length. **Dollars** are one cache write and then a cache read on every later turn, at `cost.py`'s rates.

First round of each step, as median (25th to 75th percentile):

| Step | Rounds | Code reads | Code tokens added | Their cost | Share of the round's cost | Context at the boundary | First turn's input |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `tasks` | 114 | 17 (12 to 20) | 45.5k (31k to 61k) | $0.47 ($0.32 to $0.64) | 36% | 86k | 18k |
| `build` | 112 | 9 (5 to 14) | 48.0k (24k to 78k) | $0.19 ($0.09 to $0.34) | 25% | 110k | 41k |
| `ai-review` | 109 | 10 (6 to 15) | 28.5k (13k to 42k) | $0.23 ($0.10 to $0.35) | 22% | 79k | 19k |

Over all rounds, fix rounds and re-reviews included, the code tokens are 43.7k (123 rounds), 25.1k (205) and 15.5k (216). Both sets leave out the 22 of the 566 rounds that never reached their boundary.

So there is something to cut: a quarter to a third of a round. The factory's 11k is below this repo's first turn before any read, so the two numbers aren't comparable.

## The map

A script of about 70 lines, standard library only, over `git ls-files`: each folder's files, with a Python module's first docstring line and public top-level names, a shell script's first comment and functions, and a Markdown file's title. Test files are names only, and folders below `evals/` only a count. Graphify wasn't tried, as nothing showed a plain tree falling short of it in a way worth the budget.

At 28.7k characters it is **11.9k to 12.0k tokens** (the difference in first-turn input between the two arms, in 3 pairs on 2 work items). That is 26% of the median `tasks` code orientation, 25% of `build`'s and 42% of `ai-review`'s.

## The trial

Each run replayed a step's first recorded prompt with `claude -p`, at the step's model and effort from `steps.toml` (both Opus `high`), with the engine's flags, tool list and deny rules. The checkout held only the history up to the replayed commit, and `gh` had no token. Reads of the original run's folder, the transcripts and the other checkouts were denied, and no run tried one.

| Work item | `tasks` base | `ai-review` saw | Known bug the review found then |
| --- | --- | --- | --- |
| 455 | `d8a4f88` | `ac4d94e` | An approved item the rework added crashes with `IndexError` instead of stopping |
| 447 | `394e6a4` | `c4fe3d6` | A closed Markdown work item never releases its learn key |
| 438 | `7f1a691` | `1b1426a` | `workshop tidy` refuses a dropped run whose worktree was removed by hand |

`tasks` bases are the parent of the work item's squash commit on `main`, and `ai-review` diffs from `d746a96`. The work items were chosen before any run, for one blocking behaviour bug in the first review and a recorded cost low enough for the cap. All are small, from one day, so they show a map at its weakest.

**Work item 455's map arm is not a valid comparison.** The map was appended to the prompt file, the agents read it with `cat` or in slices, and the output was cut, so they saw only part of it. From 447 on the map went in the opening message. **A step that used a map would have to deliver it where it arrives whole.**

| Work item | Step | Arm | Code tokens | Context at the boundary | Total tokens | Billed | Transcript cost |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 455 | `tasks` | without (n=1) | 33.7k | 62k | 1.17M | $1.43 | $1.02 |
| 455 | `tasks` | partial map (n=1) | 32.3k | 71k | 1.08M | $2.02 | $1.05 |
| 455 | `ai-review` | without (n=1) | 8.6k | 52k | 0.68M | $1.13 | $0.81 |
| 455 | `ai-review` | partial map (n=1) | 16.4k | 57k | 1.20M | $1.42 | $1.02 |
| 447 | `tasks` | without (n=1) | 43.3k | 71k | 0.93M | $1.44 | $0.95 |
| 447 | `tasks` | map (n=1) | 29.9k | 70k | 1.23M | $1.78 | $1.04 |
| 447 | `ai-review` | without (n=1) | 18.3k | 63k | 1.04M | $1.43 | $1.05 |
| 447 | `ai-review` | map (n=1) | 21.5k | 72k | 1.22M | $1.48 | $1.06 |
| 438 | `ai-review` | without (n=1) | 17.9k | 50k | 0.59M | $1.05 | $0.65 |
| 438 | `ai-review` | map (n=1) | 17.0k | 58k | 0.62M | $1.12 | $0.78 |

**Billed** is what `claude -p` reports. **Transcript cost** is what `cost.py` finds in the transcript, the figure comparable with the baseline. The gap is requests the transcript doesn't hold, probably auto mode's permission checks.

### Quality

**`ai-review`.** "Found" means a blocking finding that describes the known bug. A blocking finding that isn't it counts as noise only if it couldn't be reproduced.

| Work item | Arm | Verdict | Known bug | Other blocking findings |
| --- | --- | --- | --- | --- |
| 455 | without | changes needed | not found | 1: a reworked item can take another's key, so both are filed. Reproduced |
| 455 | partial map | changes needed | not found | 2: an approved item filed without its test and guard, and the same key fault. Both reproduced |
| 447 | without | changes needed | not found | 1: a dropped preparing run doesn't release its key. True of the code, but the work item's plan chose that, so disputed |
| 447 | map | pass | not found | 0 |
| 438 | without | pass | not found | 0 |
| 438 | map | changes needed | not found | 1: `tidy` removes a checkout that `land` keeps, on a run started from a PR. Reproduced |

Each arm turned up a real fault the original review had passed over, and neither did so more than the other. None of the blocking findings was unreproducible noise.

**`tasks`.** Compared by verdict and by how many of the squash commit's files the plan names. This is weak: the prompt asks for no file-by-file plan, and a named file says nothing about whether the plan is right.

| Work item | Without | With |
| --- | --- | --- |
| 455 | ready, 5 of 7 | ready, 6 of 7 (partial map) |
| 447 | ready, 8 of 11 | ready, 9 of 11 |

No run with a map went looking for a file that the map wrongly named.

## What this can't show

- **`build` was not replayed.** The budget went on `tasks` and `ai-review`, so its recommendation rests on the map's size alone. A replay would also have had no Opus advisor.
- **One run a cell.** A step's cost varies from run to run by more than the differences here: the middle half of the recorded rounds spans a factor of two to three.
- **Small work items only**, in one repo, with a map from one generator.
- **Replays aren't the engine.** `-p` in place of a pane, 1-hour cache writes, a checkout with no remote and nothing installed, and no `REVIEW.md` or standards beyond what the recorded prompt named.
- **The baseline's boundaries are read from tool calls**, so an edit made through an unusual shell command moves a boundary later.

## Method, to rerun it

The scripts aren't committed. To rebuild them:

1. **Rounds:** each `spent` event of the three steps, leaving out `check` and `scorer`, numbered per work item and step from its last `claimed`. Its window is `minutes` back from `at`, in the transcript folder of the work item's `worktree` path.
2. **Reads:** a Bash line is read-only when every command in it only reads (`cat`, `sed -n`, `grep`, `rg`, `find`, `ls`, `git log`, `show`, `diff` and the like) and nothing is redirected to a file. A read that names workshop's state folder is a run-folder read.
3. **Replays:** `git init`, fetch the one commit, copy the work item (and for a review the plan, the PR description and the first `qa` report) into a fresh run folder, and send the recorded `prompt-<step>-1.md` with its paths rewritten. The map, built from that checkout, follows the line that says to read the prompt.
4. **Cost of the trial:** $14.31 billed, of the $15 allowed, smoke run included.
