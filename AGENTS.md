# herdr-workshop

Config and glue for a terminal workbench, installed into `$HOME` by `install.sh`, plus the workshop plugin that takes work items to reviewed draft PRs. Start with `README.md`, and for the docs, with `docs/index.md`: `docs/how-to/` holds the tasks, `docs/reference/` what to look up and `docs/explanation/` the design and research notes. A new page goes in one of those folders with its frontmatter and a line in that folder's `index.md`, and `./lint.sh` fails without them. This file holds repo conventions only: how work moves is set elsewhere (`docs/reference/workflow.md`, "Whose rules apply").

## Checks

Run from the repo root. CI (`.github/workflows/ci.yml`) runs all of these, and none needs a model or credentials.

CI runs them side by side. `.github/ci-part.sh` splits the test files between its jobs. A new test file joins a part by itself.

Run a full suite as `plugins/workshop/bin/workshop suite -- <command>`, so one runs at a time on the machine. A full `./lint.sh` does that itself. Where workshop's prompt says to leave the full suite to CI, run named test files instead.

```bash
./lint.sh
uv run --script lib/docs_tool.py lint --root docs
bats --print-output-on-failure tests/
uvx --with pytest-xdist==3.9.0 pytest@9.2.0 -n auto plugins/workshop/tests
(cd plugins/workshop && PYTHONPATH=. python3 evals/free/replay.py)
uvx ruff@0.17.6 check --select F821 plugins/workshop
```

- `./lint.sh` runs the docs lint too, so it needs `uv`. Given file names it checks only those shell scripts. The line after it runs the docs lint alone.
- Bats tests use a throwaway `HOME` and temp git repos. A real install is tried on a throwaway distro, not the person's daily one (`CONTRIBUTING.md`, "Develop").
- The replay is the free eval lane: the real engine, with stand-in agents and recorded `gh` answers. `--case pr-closed` runs one case.

## Paid evals

These cost real model usage. Read `plugins/workshop/evals/README.md` first; "Cost of a default CI run" there says what CI spends.

```bash
plugins/workshop/evals/run.sh --step tasks --runs 1 --cache ~/workshop-eval-cache
gh workflow run prompt-evals-tasks.yml -f runs=3 -f fresh=true
```

- `run.sh` also takes `--model`, `--effort`, `--out`, `--max-cost-usd` (8 by default), `--keep-temp` and `--fresh`. Exit 3 means a run hit an API error, so nothing graded it.
- `--cache` reuses passing results while a case's inputs don't change, and the folder must be named `workshop-eval-cache`.
- In CI, `prompt-evals-ai-review`, `prompt-evals-security`, `prompt-evals-tasks`, `prompt-evals-build`, `prompt-evals-talks` and `prompt-evals-walk` run when a PR is marked ready for review or labeled `evals`, not on each push, and only when it touches the workflow's `paths:`. Each lists the files every eval prompt is built from, and `EvalTriggers` in `plugins/workshop/tests/test_evals.py` holds them to that list.
- Dispatch those six by name, with inputs `model`, `effort`, `runs` and `fresh`; `prompt-evals.yml` is only called by them.
- `skill-evals` has one job per skill. A PR runs the trials of a skill when it changes the inputs of that skill. A stored pass can be reused, except in a run by hand (`docs/reference/skill-evals.md`, "When the trials run").

## Conventions

- A change in behaviour has a test that fails without it. That and the other standards, S1 to S4, are in `.workshop/standards.md`.
- Each Python test file in `plugins/workshop/tests/` imports `isolation` first, as `import isolation  # noqa: F401`. That import puts a stand-in `gh` first on `PATH`, which refuses each call. A test that needs an answer puts its own fake ahead of it.
- `docs/reference/workflow.md` is updated when what a work item goes through changes (S4). `workshop help` prints command usage and `docs/reference/commands.md` holds notes. A new feature is one file in `plugins/workshop/workshop/features/`, with its page beside it. `docs/reference/commands.md` lists what the file can hold. `plugins/workshop/README.md` links the pages for settings.
- Write Markdown with no em-dashes, and each paragraph or bullet on one line, not hard-wrapped.

## Gotchas

- Every paid case in `plugins/workshop/evals/` has `graders/canary.md` and `graders/stayed-inside.md`, and every grader file carries the case's own `# canary:` line. Skill eval cases in `claude/skills/` have neither. The committed cases share one `stayed-inside` pattern, and `StayedInside` in `plugins/workshop/tests/test_evals.py` checks that and their number. A held-out case also adds its folder to the pattern (`plugins/workshop/evals/README.md`, "Add a case from a real round" and "Held-out cases").
- A hand-written `gh` read in `plugins/workshop/evals/free/` must have only keys and types that a real answer had. `Recorded` in `plugins/workshop/tests/test_free_lane.py` holds it to `plugins/workshop/evals/free/recorded/gh.json`, so a new kind of read needs a real recording there. A hand-written `null` passes that check whatever the real value was.
- A PR's own `gh` record doesn't say which stack it's in. The repo's `stacks` list does, and `stacks/{number}` gives each layer's own base (`stale_below` in `plugins/workshop/workshop/tools.py`).
- Workshop comments as the person, so it marks its own comments, with `[ai]` by default (`PREFIX` in `plugins/workshop/workshop/engine_base.py`), to tell them from theirs. In the PR watch, the person's own comments start nothing (`docs/how-to/review-a-pr.md`, "Keeping a PR green").
- A skill eval's `llm` grader with `focus: trace` sees only a run's first and last 12 messages. Grade a written file by its path, and use a `regex` over the trace for what must never happen (`docs/reference/skill-evals.md`, "Writing a grader").
