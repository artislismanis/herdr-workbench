---
type: How-to
title: "Write a qa command"
description: "Write the command a repo's qa step runs."
tags: ["qa"]
status: draft
---
## Writing a qa command

`qa` is worth most when it runs what CI runs, including checks against your warehouse or cloud, so a run fixes its own failures before you see them. One line is fine for a small repo. Past that, put a script in `~/.config/workshop/qa/` and point `commands.qa` at it. What a run expects of it:

- **Leave the worktree as it found it.** After `qa`, workshop compares the files with how they were before it, ignored ones aside, and fails the step on any change, naming the files in `qa.md`, as they'd land in the PR. It lists them for a `qa` stopped at its time limit too, where the list may include temporary files its cleanup then removes. It doesn't put them back. A run that stops with such files waits for you, and the Operator leaves it alone. A review stops instead if `qa` changed tracked files. Run tools that rewrite files, such as `terraform init` and its lock file, in a temporary copy.
- **Check logins first.** Set `preflight` beside `qa` to a cheap command that fails on an expired login and says how to renew it:

  ```toml
  [repos.my-app.commands]
  preflight = "aws sts get-caller-identity"
  qa = ["npm run lint", "npm test"]
  ```

  It runs before `qa`, and its output is the report until `qa` starts. If it fails, or hasn't finished in 2 minutes, as a login waiting for you in a browser won't, the run stops as `login` without running `qa` or sending any work back. Renew the login, then `retry`. `workshop doctor` runs it too.
- **Clean up what it builds.** Drop schemas, stop clusters, remove temp files in a `trap … EXIT`. Add `trap "exit 143" TERM INT`: a `qa` past its time limit gets `SIGTERM` (to its whole process group), and without that line the cleanup doesn't run. Whatever is still running 30 seconds later is killed. In a list, each item needs its own traps.
- **Keep runs apart.** Two runs can test at once, so name anything shared by the worktree, such as a schema suffix from `basename "$PWD"`.
- **Expect a wait.** `qa` runs one at a time with every [other full suite](../reference/commands.md) on the machine, and waiting doesn't count against its limit. No config is needed. `workshop status` says which run has the line. It also lists each `qa` that waits, and for how long. Workshop stops a `qa` that [makes no progress](../reference/commands.md#this-machine) for 3 minutes. It counts as past its time limit, and its traps still run. If yours waits longer on a silent remote service, make it print meanwhile.
- **Fit the time limit.** `qa_minutes` under `[repos.<name>]`, else the step's `minutes`, else 45. It covers the whole of `qa`, a list included. A `qa` stopped there that changed no files runs once more, a minute later, before the run stops for you, so a hang can take twice the limit to reach you. One that dies with no exit code and changed no files runs once more after 10 minutes. A new `qa_minutes` counts for a `qa` already running, but workshop wakes itself only at the limit `qa` started with, so after raising it, a hang past the new limit waits for the next `tick` or agent event to be stopped. Build or test less than CI if needed, such as changed models and their direct children, and leave the rest to CI. For pytest, workshop sets `faulthandler_timeout` in `PYTEST_ADDOPTS` to a quarter of the limit, at most 120 seconds, so a test stuck that long leaves a stack dump in `qa.md`. That beats the repo's own ini setting, and one on the command line beats it.
- **Settings arrive through `.worktreeinclude`.** A gitignored `.env` reaches the worktree only if the repo's `.worktreeinclude` lists it, and nothing loads it for you: `set -a; . ./.env; set +a`. In a list, load it in each item that needs it.
- **Decide how it fails.** One string stops where your script does. A list runs every item and fails at the end, so one report shows every problem. Items share nothing, so a `cd` or a variable in one doesn't reach the next.
- **Check values copied by hand.** Where two files hold the same value, such as a route, add `workshop pairs` to `qa`. It checks only the [pairs you list](../../plugins/workshop/workshop/features/pairs.md) in `.workshop/pairs.toml` or in your config folder.

The `proof` step, and [tests for blocking findings](../reference/pipelines.md#tests-for-blocking-findings), need a second command, `test`, which runs one test, such as `test = "uv run pytest \"$TEST\""`. It's one string, and the builder's test id, or a hidden test's, arrives in `$TEST`. Keep the quotes, as the id comes from an agent. It must exit non-zero when the test fails, and leave the files as they were, so send any output it writes to an ignored path.

## Testing only what a change touches

Set `touched` where CI runs the full suite on each PR. Keep the quick checks in `qa`. In `touched`, give each pattern of test files the command that runs them:

```toml
[repos.my-app.commands]
qa = ["./lint.sh", "uv run pytest tests/test_every_file.py"]
touched = { "tests/*.bats" = "bats {files}", "tests/**/test_*.py" = "uv run pytest -n 4 {files}" }
```

Patterns and file names start at the repo root, and `**` crosses folders. Workshop quotes each name, so leave `{files}` bare.

A changed test file always runs if a pattern finds it. Up to 30 more run because they cover changed code, closest first. A test covers a changed file if it shares its name, mentions it or imports it.

If a test only imports something else that uses the file, CI alone runs it. A test that scans every file belongs in `qa`, as nothing links it to the file you changed. In workshop's own repo that is `test_isolation.py`.

With `touched` set or not, the builder runs less than `qa` does. It leaves the rest to `qa` and CI. It runs:

- the tests it wrote or changed
- the tests named after the files it changed
- any test that a report says failed

This holds wherever the builder changes code or looks into a failed fix. `workshop stats` lists [test minutes](../../plugins/workshop/workshop/features/test_minutes.md) by step.

With `touched` set, `qa` runs outside the line for full suites. Several can run at once, so cap the workers of each, such as `-n 4`. Keep any command that takes the line itself out of it: here, `LINT_IN_LINE=1 ./lint.sh`.

- `qa.md` counts the test files and names the covering ones past the 30. A command with no files is skipped, and `qa.md` says that too.
- Prompts tell agents to run test files by name and never the full suite.
- The builder gets your `touched` commands. It puts its own test files in `{files}`.
- A work item won't start on a pipeline with no `ci` step after `qa`.
- The `ci` step waits for each check the base requires. A PR with no checks, or only skipped ones, stops the run.
- `workshop merge` needs at least one required check that it can read, and a pass from each. In a GitHub stack, the branch under the bottom PR sets those checks. Each open PR below must pass them too.
