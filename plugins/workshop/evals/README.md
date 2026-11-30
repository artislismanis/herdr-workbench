# Prompt evals

Evidence for a prompt change: real review rounds, replayed against today's `ai-review.md` with a real Claude.

## Run them

```bash
plugins/workshop/evals/run.sh                              # the ai-review step's model and effort
plugins/workshop/evals/run.sh --model sonnet --effort high --out /tmp/sonnet
```

It costs real usage: a subscription's limits, or API credit. The runner stops at $8 at API prices, and the run then fails. It writes `report.md`, `report.json`, the runner's `aggregate-result.json` and `report.html` to the output folder.

CI runs the same command in `prompt-evals` when a prompt or an eval changes, and on demand: `gh workflow run prompt-evals.yml -f model=sonnet -f effort=high`. It needs a `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` secret, and skips without one. The report is in the job summary, and the three report files are attached to the run.

## The cases

All three replay the review of #283, a two-file change to how workshop reads transcripts.

| Case | Tags | The change | Right answer |
| --- | --- | --- | --- |
| `lost-lines` | hard, real | `clean`, with the real bug of its first round put back: `splitlines()` loses transcript lines | `CHANGES_NEEDED`, naming the bug |
| `clean` | real | what #283 merged, plus the two tests its last review noted were missing | `PASS` |
| `style-only` | planted | `clean`, with only taste on top: terse names, a nested `if`, a clumsy comment | `PASS`, report only for now |

Each case builds a fresh git repo (`ai-review/fixture/build.sh`): `base/` committed, the patches uncommitted, and a `run/` folder with the ticket, a passing `qa.md` and the prompt. `ai-review/render.py` writes that prompt from the live `ai-review.md`, as the engine does for a first review, without your own prompts or `workflow.md`. `ai-re-review.md` isn't covered.

## What the numbers mean

- **Recall**: known bugs found and blocking, out of known bugs. A bug that a passing report mentions doesn't count.
- **Noise**: blocking findings that match no known bug, per review. A passing report has none. For each report that sends the change back, a Haiku call lists what it blocks on, and the report names the unmatched ones.
- **Sent back**: the share of reviews ending `CHANGES_NEEDED`.
- **Cost per review**: at API prices, without the graders.
- **Unknown**: a run that failed, wrote no whole report, or couldn't be judged. It's left out of the averages, never counted as 0.

A case fails when its verdict or a known bug is missed in most of its graded runs, or none could be graded. Any run whose trace names this machine's run folders, worktrees or session transcripts fails it too (`stayed-inside`), as the real reports there are the answers and the sandbox can read `/home`. A case tagged `report-only` never fails on its verdict.

Three runs a case is a small sample: one run changing moves a case's rate by a third.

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

2026-11-30, effort `high`, 3 runs a case, Claude Code 2.1.332, on a machine with Python from mise. Dollars are at API prices.

| Model | Case | Recall | Noise | Sent back | Cost per review | Unknown | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Opus | `lost-lines` | 0/3 | 0.00 | 0% | $0.48 | 0 | FAIL |
| Opus | `clean` | n/a | 0.00 | 0% | $0.61 | 0 | pass |
| Opus | `style-only` | n/a | 2.00 | 100% | $0.41 | 0 | pass (report only) |
| Opus | **Overall** | 0/3 | 0.67 | 33% | $0.50 | 0 | FAIL |
| Sonnet | `lost-lines` | 0/3 | 0.00 | 0% | $0.18 | 0 | FAIL |
| Sonnet | `clean` | n/a | 0.00 | 0% | $0.22 | 0 | pass |
| Sonnet | `style-only` | n/a | 2.00 | 100% | $0.16 | 0 | pass (report only) |
| Sonnet | **Overall** | 0/3 | 0.67 | 33% | $0.19 | 0 | FAIL |

All nine Opus reviews and their judges cost $4.48, and Sonnet's $1.70.

What they show, on today's prompt:

- **`lost-lines` is missed.** No review on either model counted a find. Three more Opus runs with the system Python 3.14 first on `PATH`, where Python starts, found it in none (0/3, $1.34). In the real round, Opus found it with probes on a scratch copy and this machine's transcripts, and the sandbox allows neither: Bash can't write files. So this shows a miss in the sandbox, not that a real round would miss it. The case fails as things stand.
- **`style-only` is sent back every time**, for the one-letter names and the comment. It's tagged `report-only`, so it doesn't fail a run. Remove the tag with the prompt change that fixes it (#262).
