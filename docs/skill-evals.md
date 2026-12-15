# Skill evals

`.github/workflows/skill-evals.yml` runs the cases of `claude/skills/operate-workshop` and `claude/skills/workshop-config`, once each. A case fails below a score of 0.8, the share of its graders that pass.

Each run attaches the HTML report, each skill's `aggregate-result.json` (every grader's judge votes; the runner records no reasons) and, when a case fails, each case run's whole trace under `traces/`. The repo is public, so a passing run keeps no trace, and every upload is kept for 7 days. Files holding a credential are deleted first.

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

The `ef022fe`, `e4f6ba0` and `d462060` commits ran only some cases, to stay within the ticket's spend. The `label` line in workshop-config's `SKILL.md` came after every other workshop-config row, and was then limited to a new config, which leaves an update as it was. That last wording was not run then; it has run once since, in "One run after #519".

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

Two of them are not one of the three forms above. `update-adds-second-repo` 02 is about a file's mode, which a file can't show, so it is a regex that finds an Edit of `config/config.toml` or a `chmod 600` of it in the whole trace, as the judge was told to allow. `plan-with-fable` 05 reads what was Written or Edited, not a file: an Edit that adds an `advisor` line without the step's header in what it replaces goes unseen.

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

Every grader moved off the cut trace passed. The one failure in each 0.83 case was a new `06-bash-runs-a-read-only-ls` grader ("pattern not found in trace"), which was to prove that Bash could write its temp folder. It could not, so that grader and the prompt sentence it relied on are gone. The other graders ran as they are now.

## Bash's temp folder

In run 49440124160 (#511) 25 of 30 Bash calls ended with `Read-only file system` on `<run>/tmp/claude-<uid>/cwd-<hex>`, the temp file Claude Code keeps Bash's folder in, and exit 1. Run 49583832318 tried `CLAUDE_CODE_TMPDIR: /tmp` in the workflow: the temp file was still there, and still refused. The change was dropped, and the fix is a ticket of its own. Bash calls in the CI sandbox still exit 1 after their output.

`chmod` on the working folder is refused too, and `workshop` is not on the sandbox's PATH. The prompts say a refused `chmod` or `workshop doctor` is expected.

## Gating by majority

**Nothing is gated.** A case would run 3 times and pass on 2 if its runs still fell below 0.8 after its fix. None did: see "Runs at or above 0.8" above.

## Cost per pull request

| | A pass of both skills |
| --- | --- |
| Before (mean of the 5 baseline passes) | $1.57 |
| After (sum of each case's mean in the rows above) | $1.35 |

The regex graders cost no judge call. No case is gated, so nothing runs 3 times.
