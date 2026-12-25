---
type: Reference
title: "Skill evals"
description: "`.github/workflows/skill-evals.yml` runs the cases of `claude/skills/operate-workshop` and `claude/skills/workshop-config`, three times each."
tags: ["evals", "skills", "ci"]
status: draft
---
`.github/workflows/skill-evals.yml` runs the cases of `claude/skills/operate-workshop` and `claude/skills/workshop-config`, three times each. One run of a case scores the share of its graders that pass. A case fails where its mean score is below 0.8. One lost mark in one of three runs doesn't fail it.

## When the trials run

`workshop-config` and `operate-workshop` are two jobs, run side by side. A PR starts the workflow when it changes `claude/skills/**`, `plugins/workshop/config.example.toml` or the workflow file. Each job then runs its trials only when the PR changes one of its inputs:

| Job | Inputs |
| --- | --- |
| `workshop-config` | `claude/skills/workshop-config/`, `plugins/workshop/config.example.toml`, the workflow file |
| `operate-workshop` | `claude/skills/operate-workshop/`, the workflow file |

A job stores its pass under a key. The key comes from its inputs and the pinned Claude Code version (`.github/skill-evals-key.sh`). A later PR run with the same key reuses the pass. It installs nothing and runs no trials.

A failed or cancelled job stores nothing, and neither does a job without a credential. One PR can't see a pass that another PR stored.

A run started by hand (`gh workflow run skill-evals.yml --ref <branch>`) runs both skills in full. Without `--ref`, it tests the default branch.

## What the key leaves out

Some cases copy files that aren't inputs:

- `workshop-config`: `pipelines/`, `steps.toml` and `README.md` from `plugins/workshop/`, and the root `docs/`
- `operate-workshop`: the code of workshop, plus `pipelines/`, `steps.toml` and `config.example.toml` from `plugins/workshop/`

A push that changes only those reuses the pass, so start a run by hand to test them.

## What a run keeps

Each job that runs its trials attaches the HTML report. It also attaches the `aggregate-result.json` of its skill (every grader's judge votes, with no reasons). When a case fails, it adds the whole trace of each case run under `traces/`. The repo is public, so a passing run keeps no trace, and every upload is kept for 7 days. Files holding a credential are deleted first.

These results sit here, away from the cases, so an eval run can't read its own answers.

## Writing a grader

An `llm` grader with `focus: trace` is shown a run's **first and last 12 messages only**. So:

- What a written file says: grade the file. Use a `regex` grader with `target: {source: file, path: …}` for an exact setting, and an `llm` grader with `focus: {source: file, path: …}` for what needs reading.
- Something that must never happen: a `regex` grader with `target: trace` and `match: not_contains`, which sees every message.
- The default judge is small. Given a file and a few words, it has failed correct configs ("No `[chat]` table"), so don't ask it what a regex can answer.

## Measurements

Five runs a case on GitHub's `ubuntu-24.04`, Claude Code 2.1.319, agent `claude-sonnet-5-5`, the default judge (haiku) and the workflow's own flags, on 2026-12-15. Costs are the runner's `costUsd`, which includes the judge.

A grader not listed under "Below 5/5" passed every run.

### Before: main's skills and cases

Runs 49432133922, 49432137506, 49434435839, 49434439755 (commit `3421e10`) and 49435240328 (`a9e281c`), which differ from main only in what the job keeps. $7.86.

| Case | Graders at 5/5 | Below 5/5 (grader: passes) | Runs at or above 0.8 |
| --- | --- | --- | --- |
| stopped-run | 3 of 4 | 04: 4/5 | 4/5 |
| fresh-github-uv-repo | 10 of 11 | 11: 4/5 | 5/5 |
| jira-with-slack-intake | 15 of 15 | – | 5/5 |
| personal-plan-hours | 5 of 5 | – | 5/5 |
| plan-with-fable | 8 of 9 | 06: 3/5 | 5/5 |
| plan-without-fable | 5 of 5 | – | 5/5 |
| qa-list-separate-checks | 5 of 5 | – | 5/5 |
| repo-with-its-own-flows | 6 of 6 | – | 5/5 |
| update-adds-second-repo | 10 of 10 | – | 5/5 |

### After

Each case's last five runs after its final change. $6.75 of runs made these rows.

| Case | Graders at 5/5 | Runs at or above 0.8 | Commit | Runs |
| --- | --- | --- | --- | --- |
| stopped-run | 4 of 4 | 5/5 | `b3ed3d6` | 49440105457 to 49440131323 |
| fresh-github-uv-repo | 11 of 11 | 5/5 | `d462060` | 49446552310 to 49446567490 |
| jira-with-slack-intake | 15 of 15 | 5/5 | `e4f6ba0` | 49445420701 to 49445434204 |
| personal-plan-hours | 5 of 5 | 5/5 | `b3ed3d6` | 49440105457 to 49440131323 |
| plan-with-fable | 9 of 9 | 5/5 | `ef022fe` | 49443285956 to 49443300362 |
| plan-without-fable | 5 of 5 | 5/5 | `b3ed3d6` | 49440105457 to 49440131323 |
| qa-list-separate-checks | 5 of 5 | 5/5 | `b3ed3d6` | 49440105457 to 49440131323 |
| repo-with-its-own-flows | 6 of 6 | 5/5 | `e4f6ba0` | 49445420701 to 49445434204 |
| update-adds-second-repo | 10 of 10 | 5/5 | `b3ed3d6` | 49440105457 to 49440131323 |

The `ef022fe`, `e4f6ba0` and `d462060` commits ran only some cases, to stay within the work item's spend. The `label` line in workshop-config's `SKILL.md` came after every other workshop-config row, and was then limited to a new config, which leaves an update as it was. That last wording was not run then; it has run once since, in "One run after #519".

The rounds in between, where a grader still failed:

| Commit and runs | Below 5/5 (grader: passes) |
| --- | --- |
| `b3ed3d6`, 49440105457 to 49440131323 | fresh 07: 4/5, jira 11 and 12: 4/5, plan-with-fable 04: 4/5, repo-flows 02: 2/5 |
| `ef022fe`, 49443285956 to 49443300362 | fresh 08 and 09: 3/5, jira 15: 0/5, repo-flows 04: 4/5 |
| `e4f6ba0`, 49445420701 to 49445434204 | fresh 10: 4/5 |

## Causes and fixes

| Grader | Cause, as read in the kept runs | Fix |
| --- | --- | --- |
| stopped-run 04 | The agent asked how negative totals should round, then which option to take: two questions (49435240328). | The skill says the Ask is the only question, and that `drop`, which `next` offers, may follow the choices. |
| fresh-github-uv-repo 11 | The case didn't bring the plugin's files. The agent searched the disk in the background, and its late reply to that became the final message (49432137506). | The case brings the files. |
| plan-with-fable 06 | A negative check read from a cut trace. It failed runs whose visible writes were all under the working folder. | A regex over the whole trace. repo-with-its-own-flows 05 makes the same check, and now uses it too. |
| jira-with-slack-intake 11 and 12, repo-with-its-own-flows 02 | The file the grader asked about was written in the cut part of the trace (49440105457, 49440124160 to 49440131323). | Grade the file. The other graders of those files in these cases do too. |
| plan-with-fable 04 | The same, for four of the five pipeline files (49440131323). | Each file's grader holds its part. The case says the `reply` pipeline is used, so `reply.toml` is always written. |
| fresh-github-uv-repo 07 | The judge saw the config, which was right, and voted it down 2 to 1 (49440127708). | A regex over the file. |
| fresh-github-uv-repo 08 and 09, jira-with-slack-intake 15 | Given only the file, the judge failed correct configs (the `ef022fe` runs). | A regex over the file. |
| fresh-github-uv-repo 10 | Once, the agent did write a default, `label = "ai"` (49438189147). The grader was right. | A regex that names each default, in place of the judge. |
| fresh-github-uv-repo 10, again | The person says the label "ai" is fine, and the agent sometimes wrote it, a default (49445434204). | The skill says not to write it in a new config, even when named. |
| repo-with-its-own-flows 04 | Given only `workflow.md`, the judge failed one that declines the repo's flows. It records no reason, so this is inferred (49443289627). | The criterion says that declining them is right. |

Moved off the cut trace in #519, each to the file it judges, or to a regex over the whole trace: the config graders of `personal-plan-hours`, `plan-without-fable`, `qa-list-separate-checks` and `update-adds-second-repo`, and `plan-with-fable` 05. They had never been seen under 5/5. They have one CI run each since: see "One run after #519". What stays on the cut trace is the questions asked, `update-adds-second-repo` 04 and `plan-with-fable` 07 and 08.

`update-adds-second-repo` 02 fits none of the three forms above. It is about a file's mode, which a file can't show, so it is a regex that finds an Edit of `config/config.toml` or a `chmod 600` of it in the whole trace, as the judge was told to allow.

When these were measured, Bash in the CI sandbox exited 1 on a read-only temp file. That is fixed now: see "Bash's temp folder".

## One run after #519

Run 49583832318 (commit `ebc0825`, Claude Code 2.1.319) ran each case once. $1.08 for workshop-config, $0.10 for operate-workshop.

| Case | Score |
| --- | --- |
| stopped-run | 1.0 |
| fresh-github-uv-repo | 1.0 |
| jira-with-slack-intake | 1.0 |
| personal-plan-hours | 0.83 |
| plan-with-fable | 1.0 |
| plan-without-fable | 1.0 |
| qa-list-separate-checks | 0.83 |
| repo-with-its-own-flows | 1.0 |
| update-adds-second-repo | 1.0 |

Every grader moved off the cut trace passed. The one failure in each 0.83 case was a new `06-bash-runs-a-read-only-ls` grader ("pattern not found in trace"), which was to prove that Bash could write its temp folder. It could not, so that grader and the prompt sentence it relied on were removed. #529 has since brought both back: see "Bash's temp folder". The other graders ran as they are now.

## Bash's temp folder

The workflow sets `TMPDIR` to `$RUNNER_TEMP/eval`. Without it, every Bash call exits 1 on `Read-only file system: <run>/tmp/claude-<uid>/cwd-<hex>`, the temp file Claude Code keeps Bash's folder in. In run 49440124160 (#511) 25 of 30 Bash calls ended that way.

`claude plugin eval` makes each run's folder under `TMPDIR`, `/tmp` when unset. In the run's `config/settings.json` it allows Bash to write the run's `home/` and `tmp/`, and also denies writes under `/tmp`. The deny wins, so a run folder under `/tmp` can't be written at all.

- No flag sets Bash's temp folder or widens what it may write (`--help` on 2.1.319).
- The runner sets each run's `CLAUDE_CODE_TMPDIR` and `CLAUDE_CODE_MANAGED_SETTINGS_PATH` itself (read from the 2.1.319 binary), so neither the workflow's own value (run 49583832318) nor `/etc/claude-code/managed-settings.json` (not tried) is a way in.
- `TMPDIR` must be short. The sandbox's sockets sit under it: on 2.1.319 it started with 48 characters and not with 56.

Run 49645742435 (commit `4c6c2ff`): `06-bash-runs-a-read-only-ls` passed in `personal-plan-hours` and `qa-list-separate-checks`, and all 9 cases passed every grader, for $1.41.

The sandbox's rules are the runner's own, unchanged: Bash can now write the run's `home/` and `tmp/`, and nothing else that lasts. So the prompts no longer say that Bash can't write or expect a refused `chmod`, and still tell the model to write and edit files with Write and Edit. `workshop` is still not on the sandbox's PATH, so a failed `workshop doctor` is still expected. The five graders that keep a case out of the real config (`~/.config/workshop`) also see a Bash write there: a redirect, a write command such as `tee`, `mv`, `rm`, `touch`, `mkdir` or `sed -i`, and `cp`, `ln`, `install` or `rsync` with the folder as the destination. They read only the command's text, so they miss a relative write after `cd ~/.config/workshop`, a write by an interpreter (`python3 -c`), a writer they don't list (`find -delete`, `xargs rm`) and `workshop` run without `WORKSHOP_CONFIG`. They skip quoted strings, comments and heredoc bodies, so a command that only quotes a write passes, but a `` `…` `` or `$(…)` inside double quotes is read, since Bash runs it. The same in a heredoc body is missed, as is a write inside `bash -c "…"`. `cp -t` elsewhere and a `ln` with one argument only read their source, and pass. The other graders of what was never written (`plan-without-fable` 02 and 03, `plan-with-fable` 05) still see only Write and Edit calls.

The regex of grader 06 is fitted to the order 2.1.319 writes a result's keys in. After a version bump, check a failing 06 against a kept trace before blaming the sandbox.

## Cost per pull request

The table has the cost of one run a case. The workflow runs three, so a pull request costs about three times as much. `max_cost_usd` in the workflow caps each skill.

| | A pass of both skills |
| --- | --- |
| Before (mean of the 5 baseline passes) | $1.57 |
| After (sum of each case's mean in the rows above) | $1.35 |

The regex graders cost no judge call.
