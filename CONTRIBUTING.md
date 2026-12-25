# Contributing

## Develop

Run these from the root of the repo. CI runs all of them on every PR.

```bash
./lint.sh               # bash -n + shellcheck, and the docs check, which needs uv
uv run --script lib/docs_tool.py lint --root docs   # the docs check alone
bats tests/             # every test uses a throwaway HOME and temp git repos
uvx --with pytest-xdist==3.9.0 pytest@9.2.0 -n auto plugins/workshop/tests
(cd plugins/workshop && PYTHONPATH=. python3 evals/free/replay.py)   # free replayed evals
uvx ruff@0.17.6 check --select F821 plugins/workshop  # undefined names
```

Test an install on a throwaway distro, not your daily one. Read `AGENTS.md` before you change code.

## Other workflows

### `bump-plugins`

It runs on the 1st and 15th of the month. It moves the plugin commits in `pins` to the tip of each upstream repo. Then it opens a draft PR with a compare link for each plugin.

Read those diffs and merge the PR to approve them. To run CI on the PR, close it and open it again. Dependabot bumps the Actions on the same days, after a cooldown of a week.

### `skill-evals`

It runs when a skill or `config.example.toml` changes. It runs eval cases against a real Claude. `workshop-config` and `operate-workshop` each have a job. A job runs its trials when its inputs change, and can reuse a stored pass.

Each run keeps these files for 7 days:

- The HTML report.
- The full result of each case, with the votes of the judges.
- The whole trace of each run, when a case fails.

[Skill evals](docs/reference/skill-evals.md) has the pass rates, the causes of past failures and the cost.

### `prompt-evals-*`

Each one runs when you mark a PR ready for review or label it `evals`. The PR must also change the prompts of its steps, its evals or the harness. Find the reports on the page of the run.

| Workflow | What it does | What it measures |
|---|---|---|
| `prompt-evals-ai-review` | Replays real review rounds against `ai-review.md` | Recall, noise and cost per review |
| `prompt-evals-security` | Reviews a planted security hole and a sound change with `security.md` | Graders passed and cost per run |
| `prompt-evals-tasks` | Plans a clear and a vague work item with `tasks.md` | Graders passed and cost per run |
| `prompt-evals-build` | Builds a small work item with `build.md` | Graders passed and cost per run |
| `prompt-evals-talks` | Holds two `interview-work-item` talks on a work item of build steps. One is on requirements, and one is on requirements and design | Graders passed and cost per run |
| `prompt-evals-walk` | Gives a fresh agent a run folder and asks where the run stands | Graders passed and cost per run |

The [README of the evals](plugins/workshop/evals/README.md) says how they work.

`skill-evals` and the `prompt-evals-*` workflows call a real model. They need a `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` secret in the repo. Without one, they skip.
