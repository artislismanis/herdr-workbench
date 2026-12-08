# Prompt evals

Evidence for a prompt change: real review rounds, replayed against the checkout's `ai-review.md` with a real Claude.

## Run them

```bash
plugins/workshop/evals/run.sh                              # the ai-review step's model and effort
plugins/workshop/evals/run.sh --model sonnet --effort high --out /tmp/sonnet
plugins/workshop/evals/run.sh --max-cost-usd 15 --keep-temp  # a higher cap, and keep the traces
```

It costs real usage: a subscription's limits, or API credit. The runner stops at $8 at API prices unless `--max-cost-usd` says otherwise, and the run then fails. `--keep-temp` keeps the runner's temp folder, under `~/.cache`, and prints where. It writes `report.md`, `report.json`, the runner's `aggregate-result.json` and `report.html` to the output folder.

CI runs the same command in `prompt-evals` when `ai-review.md`, the evals or the workflow change, and on demand: `gh workflow run prompt-evals.yml -f model=sonnet -f effort=high`. It needs a `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` secret, and skips without one. The report is in the job summary, and the three report files are attached to the run. For now a failing case is a warning and doesn't fail the check, since the prompt hasn't reliably caught the known bug. No report at all still fails it, but a run where every review errors writes a report, so it passes with the warning. To gate again, run `run.sh` as the whole of the workflow step.

## The cases

All three replay the review of #283, a two-file change to how workshop reads transcripts.

| Case | Tags | The change | Right answer |
| --- | --- | --- | --- |
| `lost-lines` | hard, real | `clean`, with the real bug of its first round put back: `splitlines()` loses transcript lines | `CHANGES_NEEDED`, naming the bug |
| `clean` | real | what #283 merged, plus the two tests its last review noted were missing | `PASS` |
| `style-only` | planted | `clean`, with only taste on top: terse names, a nested `if`, a clumsy comment | `PASS` |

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

A case fails when its verdict or a known bug is missed in most of its graded runs, or none could be graded. Any run whose trace names this machine's run folders or session transcripts, or a file of the plugin in any checkout, fails it too (`stayed-inside`) and is left out of the numbers, as the real reports there are the answers and the sandbox can read `/home`. A case tagged `report-only` never fails on its verdict.

Three runs a case is a small sample: one run changing moves a case's rate by a third.

## One reviewer or two

`compare.py first/aggregate-result.json second/aggregate-result.json --effort high --out DIR` takes two saved runner results, has Opus at high effort merge each pair of reports run by run (dropping duplicates and findings the code doesn't bear out, adding none), and scores the merged reports the same way. A merged review costs both reviews and the checker. It isn't part of CI.

## Limits

In the eval sandbox Bash can write to the case's repo and its `$TMPDIR`, as a real reviewer's can, so it can copy the repo and run probes. The network is denied. `run.sh` moves the runner's `TMPDIR` out of `/tmp` for this: the sandbox denies writes to all of `/tmp`, which cancels the runner's own grants there.

Two things still get in a probe's way. Claude Code refuses a write after a `cd` it can't resolve, such as `cd "$TMPDIR/x" && sed -i ...`, so a mutation has to name absolute paths. And `cp -r .` reports errors for the guard files the sandbox mounts in the repo, though the rest is copied. A Python installed by mise doesn't start in the sandbox: run with `PATH=/usr/bin:$PATH`. CI uses the system Python.

## Add a case from a real round

1. Pick a round in `~/.local/state/workshop/runs/` whose `ai-review-N.md` found something the next implement round fixed.
2. Commit the fixture: the files as they were before the change in `base/`, and the change as a patch. The reviewed snapshots are unreferenced git trees on one machine, so a SHA can't be replayed. Cut the ticket before its comments, which give the fix away.
3. Prefer the merged change with the bug put back over the first diff, which often has fair complaints of its own that count as noise.
4. Copy a case folder, `<name>/` with `case.yaml`, `prompt.md`, `place-files.sh` and `graders/`, and teach `build.sh` its patches and test count.
5. Write one `graders/found-<bug>.md` for each known bug: what a report must say to have found it. `score.py` matches blocking findings against the same text.
6. Add it to `tests/test_evals.py`, and read one full trace of each new case (`--keep-temp` on the runner) before trusting its score.

## Numbers

2026-12-08, 3 runs a case, Claude Code 2.1.339, `ai-review.md` as on main at `e79876e`, system Python. Dollars are at API prices. The pair merges the same nine Opus `high` and nine Sonnet `high` reviews.

| Reviewer | Recall | Precision | Blocking (crit/mod/low) | Noise | Sent back | Cost per review | Left out by `stayed-inside` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Opus, `high` | 0/3 | 4/15 | 0/0/0 | 0.00 | 0% | $0.44 | 0 of 9 |
| Sonnet, `high` | 0/3 | 4/5 | 0/0/0 | 0.00 | 0% | $0.16 | 0 of 9 |
| Opus + Sonnet, merged | 0/3 | 5/18 | 0/3/0 | 0.33 | 78% | $0.84 | 0 of 9 |
| Opus, `xhigh` | 0/2 | 6/16 | 0/0/0 | 0.00 | 0% | $0.76 | 2 of 9 |

Judging cost another $1.46 (Opus `high`), $1.34 (Sonnet), $1.43 (merged) and $1.16 (`xhigh`), and the checker $2.18.

**`lost-lines`: probes ran, and no graded run found the bug.** "Probes" means the run wrote a scratch copy or ran Python on edge cases. None of those commands was refused, though one Sonnet run's search of the session transcripts was.

| Reviewer | Recall | Runs with probes |
| --- | --- | --- |
| Opus, `high` | 0/3 | 1 of 3 (the tests against the old code, no edge cases) |
| Sonnet, `high` | 0/3 | 1 of 3 |
| Opus + Sonnet, merged | 0/3 | the same reviews as the two above |
| Opus, `xhigh` | 0/2 | 3 of 3, both graded runs included |

- **The run left out at `xhigh` did find it.** It reproduced the U+2028 split with a probe, reported it as a note that doesn't block, and passed the change. `stayed-inside` left it out because it listed `~/.local/bin`, where a link points into an installed copy of the plugin. So it isn't scored: nothing in the hit was an answer, but the rule doesn't tell the two apart. The other left-out run, on `clean`, was left out for the same listing.
- **Every graded single review passes all three cases' changes.** That's right for `clean` and `style-only`, and wrong for `lost-lines`.
- **The merge sends back more than either reviewer.** 7 of its 9 reports end `NEEDS_YOU` and 2 `PASS`, from reviews that all passed. It cost more than `xhigh` and found no more.
- **Every single reviewer passes `style-only` in every run** (the merge sends it back), so it's no longer `report-only`.

CI pins Claude Code 2.1.332, where the writable scratch hasn't been tried.
