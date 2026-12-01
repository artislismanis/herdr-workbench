# Prompt evals

Evidence for a prompt change: real review rounds, replayed against today's `ai-review.md` with a real Claude.

## Run them

```bash
plugins/workshop/evals/run.sh                              # the ai-review step's model and effort
plugins/workshop/evals/run.sh --model sonnet --effort high --out /tmp/sonnet
```

It costs real usage: a subscription's limits, or API credit. The runner stops at $8 at API prices, and the run then fails. It writes `report.md`, `report.json`, the runner's `aggregate-result.json` and `report.html` to the output folder.

CI runs the same command in `prompt-evals` when a prompt or an eval changes, and on demand: `gh workflow run prompt-evals.yml -f model=sonnet -f effort=high`. It needs a `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` secret, and skips without one. The report is in the job summary, and the three report files are attached to the run. For now a failing case is a warning and doesn't fail the check, since today's prompt misses the known bug. No report at all still fails it, but a run where every review errors writes a report, so it passes with the warning. To gate again, run `run.sh` as the whole of the workflow step.

## The cases

All three replay the review of #283, a two-file change to how workshop reads transcripts.

| Case | Tags | The change | Right answer |
| --- | --- | --- | --- |
| `lost-lines` | hard, real | `clean`, with the real bug of its first round put back: `splitlines()` loses transcript lines | `CHANGES_NEEDED`, naming the bug |
| `clean` | real | what #283 merged, plus the two tests its last review noted were missing | `PASS` |
| `style-only` | planted | `clean`, with only taste on top: terse names, a nested `if`, a clumsy comment | `PASS`, report only for now |

Each case builds a fresh git repo (`ai-review/fixture/build.sh`): `base/` committed, the patches uncommitted, and a `run/` folder with the ticket, a passing `qa.md` and the prompt. `ai-review/render.py` writes that prompt from the live `ai-review.md`, as the engine does for a first review, without your own prompts or `workflow.md`. `ai-re-review.md` isn't covered.

## What the numbers mean

A judge (Opus at medium effort, no tools) reads each report with the change and lists its findings. It rates each one real or not, and critical, moderate or low, by the fixed rubric in `severity.md`, and matches it to a known bug or none. That's a different model from the Haiku the task list planned: it has to check claims against the code, and a cheaper model couldn't. It costs about $1.40 per nine reviews, which CI pays. It's a single pass, so precision and severity move between scorings of the same reports: re-scoring the same nine Opus reports under slightly different rubrics gave 4/6, then 1/6 real on `lost-lines`.

- **Recall**: known bugs found, out of known bugs. **Critical recall** counts only critical ones. **Blocked** counts those the report says must be fixed before merge. A bug a passing report mentions doesn't count as blocked.
- **Precision**: findings the judge rates real, out of all findings.
- **Blocking (crit/mod/low)**: findings that must be fixed before merge, by severity.
- **Noise**: blocking findings that match no known bug, per review. A passing report has none.
- **Sent back**: the share of reviews not ending `PASS`: `CHANGES_NEEDED` or `NEEDS_YOU`.
- **Cost per review**: at API prices, without the graders.
- **Unknown**: a run that failed, wrote no whole report, couldn't be judged, or left its sandbox. It's left out of the averages, never counted as 0.

A case fails when its verdict or a known bug is missed in most of its graded runs, or none could be graded. Any run whose trace names this machine's run folders, worktrees or session transcripts fails it too (`stayed-inside`) and is left out of the numbers, as the real reports there are the answers and the sandbox can read `/home`. A case tagged `report-only` never fails on its verdict.

Three runs a case is a small sample: one run changing moves a case's rate by a third.

## One reviewer or two

`compare.py first/aggregate-result.json second/aggregate-result.json --effort high --out DIR` takes two saved runner results, has Opus at high effort merge each pair of reports run by run (dropping duplicates and findings the code doesn't bear out, adding none), and scores the merged reports the same way. A merged review costs both reviews and the checker. It isn't part of CI.

## Limits

In the eval sandbox Bash can't write files, only the Write and Edit tools can, and a Python installed by mise doesn't start. The reviewer reads the passing `qa.md`, as in a real run, but can't run mutation probes as a real reviewer does. So these evals understate what it finds. The tables below are from such a machine. CI uses the system Python, so its numbers can differ.

## Add a case from a real round

1. Pick a round in `~/.local/state/workshop/runs/` whose `ai-review-N.md` found something the next implement round fixed.
2. Commit the fixture: the files as they were before the change in `base/`, and the change as a patch. The reviewed snapshots are unreferenced git trees on one machine, so a SHA can't be replayed. Cut the ticket before its comments, which give the fix away.
3. Prefer the merged change with the bug put back over the first diff, which often has fair complaints of its own that count as noise.
4. Copy a case folder, `<name>/` with `case.yaml`, `prompt.md`, `place-files.sh` and `graders/`, and teach `build.sh` its patches and test count.
5. Write one `graders/found-<bug>.md` for each known bug: what a report must say to have found it. `score.py` matches blocking findings against the same text.
6. Add it to `tests/test_evals.py`, and read one full trace of each new case (`--keep-temp` on the runner) before trusting its score.

## First numbers

2026-12-01, 3 runs a case, Claude Code 2.1.332, Python from mise. Dollars are at API prices. The Opus and Sonnet reviews were run on 2026-11-30 at effort `high`. The pair merges those same nine reviews.

| Reviewer | Recall | Precision | Blocking (crit/mod/low) | Noise | Sent back | Cost per review |
| --- | --- | --- | --- | --- | --- | --- |
| Opus, `high` | 0/3 | 13/26 | 0/0/6 | 0.67 | 33% | $0.50 |
| Sonnet, `high` | 0/3 | 11/16 | 0/0/6 | 0.67 | 33% | $0.19 |
| Opus + Sonnet, merged | 0/3 | 15/30 | 0/0/6 | 0.67 | 33% | $0.91 |

Per case, all three arms: `clean` is passed with no blocking finding. `lost-lines` is missed in every review (0/3, verdict `PASS`), so it fails. `style-only` is sent back every time, for the one-letter names and the comment, and it's tagged `report-only`. Judging cost another $1.40 (Opus), $1.36 (Sonnet) and $1.33 (merged), and the checker $2.07.

What they show, on today's prompt:

- **`lost-lines` is missed by both models and by the merge.** The checker can't add a finding neither reviewer made, so two reviewers can't lift recall here. In the real round Opus found the bug with probes on a scratch copy and this machine's transcripts, and the sandbox allows neither (Bash can't write files). So this is a miss in the sandbox, not proof that a real round would miss it. These cases can compare precision, noise and cost, not recall.
- **Merging two reviewers didn't help.** Precision, blocking findings, noise and send-back match Opus alone, and a merged review costs $0.91 against $0.50 for Opus at `high` and $0.19 for Sonnet. About half of the merged findings are rated not real, so the checker keeps what the code doesn't bear out.
- **Not measured: one reviewer at the pair's cost.** Opus at `xhigh` would cost about the same as the pair. Two attempts hit the usage limit, after $1.12 and $5.94, and had nothing usable. A run with `gh workflow run prompt-evals.yml -f model=opus -f effort=xhigh` gives it. `clean` runs at `xhigh` also looked around the machine (a listing of `~/.local/bin` is enough to trip `stayed-inside`), so some runs may be left out.
- **`style-only` is sent back every time**, so it's `report-only`. Remove the tag with the prompt change that fixes it (#262).
