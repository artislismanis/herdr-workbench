---
type: How-to
title: "Change a pipeline"
description: "Add your own pipelines and step files, change a pipeline, and change how a step works."
tags: ["pipelines", "steps", "config"]
status: draft
---
## Your own pipelines and step files

Workshop looks for a pipeline in `pipelines/` and a step's prompt in `prompts/`, under each of these folders in turn, and the first with the file wins:

1. `~/.config/workshop/repos/<repo>/`: yours, for one repo, named as in `[repos.<repo>]`. Nothing goes in the repo, so you can work your own way on a team's repo.
2. `<repo>/.workshop/`: versioned with the repo, for everyone who runs it. It's read from the repo's checkout, never a run's branch, so a PR under review can't change its reviewer.
3. `~/.config/workshop/`: yours, for every repo.
4. Workshop's own.

A team takes up your way of working by moving your files from the first folder to the second. `workshop doctor` lists the files in use and where each came from.

A pipeline of yours replaces the shipped one of the same name whole, so a step workshop later adds to its own doesn't reach yours. `workshop doctor` warns of each shipped step yours doesn't list. Name a step in `skips`, such as `skips = ["proof"]` at the top of the file, to leave it out on purpose and silence the warning.

## Changing a pipeline

Write a pipeline with the shipped one's name, in one of the folders above. List the steps in the order you want, put your own steps among them, and change a setting of workshop's step with a `[step.<name>]` table. The rest of the step stays workshop's, so improvements to it still reach you, though steps workshop adds later don't:

```toml
work_item_stage = "Plan and Design"
steps = ["tasks", "build", "qa", "proof", "ai-review", "licences", "open-pr", "ci"]

[step.ai-review]
effort = "xhigh"

[step.licences]
stage = "Test"
prompt = "licences.md"   # e.g. "Check the licence of each new dependency", or /our-licence-scan
fresh = true
read_only = true
verdict = ["PASS", "CHANGES_NEEDED"]
then.CHANGES_NEEDED = { goto = "build", max = 2 }
```

A rule under `then` replaces workshop's for that verdict, and a step given new verdicts drops workshop's rules. A rule with `last` ends its route on that step, and the steps after it don't run: `{ goto = "qa", max = 1, last = "qa" }` jumps to `qa` and stops after it, and `{ last = "reply" }` alone ends the run there. A pipeline of another name is a new one, such as `steps = ["build", "qa", "open-pr"]` for small fixes.

Don't call a delivery pipeline of your own `small`, `medium` or `large`. Those three [prepare a work item](../reference/pipelines.md#pipelines).

A step that isn't one of workshop's is an agent step whose prompt only says what to do, in a `prompts/` folder above. Workshop adds the rest from the step's settings: where the work item and earlier steps' reports are, its report file (`licences.md`, or `output`), the verdict line, that a read-only step edits nothing, what it may commit and push, and that it posts nothing. A `goto` back to an earlier step tells it which step sent the work back and where its report is, unless the rule names its own `prompt`. On the board the step sits under its `stage`, with its report and earlier rounds. A prompt that's in none of the folders stops the run before it starts, and `workshop doctor` names it.

A `[step.<name>]` table under one of workshop's names changes workshop's step, except a `security` table that sets `prompt`: that one is your own step. What you set wins in every cell, workshop's cells included. In the cells that add `security`, workshop fills what you left unset, such as `model`, `effort` and `tools`, from its own step. Elsewhere your step runs as you wrote it. It gets the rules built from its own settings, not workshop's, and its findings aren't routed to hunk or the handover. A table that makes it another `kind`, such as a `command`, is yours alone.

## Which parts of a work item a step prepares

Two steps can cover the requirements, the design or both. `interview-work-item` asks you one question at a time, then writes. `write-work-item` drafts first, and you mark it up. `parts` says what each covers:

```toml
steps = ["write-work-item", "queue"]

[step.write-work-item]
parts = ["requirements"]
```

The first `p` drafts the requirements and ends. The next `p` runs `queue`.

| `parts` | Section on the work item | Label | Stage | Asks about the queue |
|---|---|---|---|---|
| `["requirements"]` | `Requirements` | `planned` | `Plan` | no |
| `["design"]` | `Design` | `designed` | `Design` | yes |
| `["requirements", "design"]`, or not set | `Design` | `designed` | `Design` | yes |

- `parts` decides these four settings, so a pipeline can't set `section`, `label`, `stage` or `queues` on these steps.
- A pipeline can use a name once. To run a step once for each part, add the part to the end of its name. The `large` pipeline lists `interview-work-item-requirements` and `interview-work-item-design`.
- A step with one part writes `requirements.md` or `design.md`, unless you set `output`.
- One prompt of your own serves each value of `parts`. Start a line with `<!-- only design -->` to keep it for `["design"]` alone. `only requirements` works the same way. `only both` means the two together, and `<!-- only design, both -->` names two values.

## Old step names

Your own pipelines can still use these four old names. Rename each one to its new name:

| Old name | New name | Old model | Old report |
|---|---|---|---|
| `requirements` | `interview-work-item-requirements` | `opus` | `requirements.md` |
| `design` | `interview-work-item-design` | `opus` | `design.md` |
| `grill-plan` | `interview-work-item` | `sonnet` | `grill-plan.md` |
| `draft-plan` | `write-work-item` | `sonnet` | `draft-plan.md` |

- An old name runs as its new step, with the old model and report.
- Your `[step.<old name>]` table still applies.
- So does a `goto` or `report` that names the old step.
- A pipeline with an old name and its new one fails to load.
- A new name takes the defaults of its step. Set `model` to keep `opus`.

`workshop doctor` warns of each old name, and of your prompts under old names. `interview-work-item` and `write-work-item` don't read those prompts. Rename `draft-plan.md` to `write-work-item.md`.

Put your `grill-*.md` prompts in one `interview-work-item.md`. Start each line from `grill-requirements.md` with `<!-- only requirements -->`. Use `<!-- only design -->` for `grill-design.md` and `<!-- only both -->` for `grill-plan.md`.

## Changing how a step works

Every agent runs in the repo, so it sees the repo's `AGENTS.md` or `CLAUDE.md`, skills and agents, and your own under `~/.claude`. It starts in your permission mode, `permissions.defaultMode` in `~/.claude/settings.json`, or Claude Code's default without one, even where the repo sets its own, such as plan. The checks workshop runs keep their temp files in `TMPDIR`, or `CLAUDE_CODE_TMPDIR`, from the `env` in that file, as Claude's own do. That keeps them off a `/tmp` held in memory. They split like this:

- **The repo's conventions apply:** code style and structure, tests, its own commands, domain rules.
- **How the work moves is workshop's:** the steps, branches, stacks, reviews, PRs, anything posted, replies to threads and work item moves. A repo skill, plugin or hook that offers its own flow for these, such as a ticket-to-PR plugin, is declined.
- **Where workshop says nothing,** such as prose style or commit messages, the repo's guidance applies.

**Your workflow choices** change any of that, in a `workflow.md` beside the `prompts/` folders above: `~/.config/workshop/workflow.md` for every repo, and for one repo `~/.config/workshop/repos/<repo>/workflow.md` or else `<repo>/.workshop/workflow.md`. A step reads the shared file first, then the repo's own. Each stays whole under a heading that names it, and where they clash the repo's wins. Plain lines, one per area:

```markdown
- Stacks: use git-spice, as CLAUDE.md says.
- Reviews: analyse with /my-pr-review. Findings still go to hunk.
- Prose: my-prose is my user-level version, which replaces the repo's.
- Copilot threads on my own PRs: reply and resolve, as CLAUDE.md says.
```

Workshop adds the file to every step, under its contract and above the step's own rules, so a choice can't change where the agent writes, the verdict, what it may commit and push, or that it doesn't post. Herdr-workbench's agent rules point your own sessions at the same file, so a choice is made once for both. `workshop doctor` names the file each repo uses.

**Your prose skill.** Agents load `say-less:prose` for decision cards, PR text and replies. Set `prose_skill = "your-plugin:your-skill"` in the config to use another, at the top level or in one repo's table, where the repo's value wins. Where it isn't installed, the agent writes plain and says so in its report, and `workshop doctor` warns.

**Your own skills.** Give them their own names and choose them in `workflow.md`. A user-level skill with the same name as a repo's replaces it in every repo ([Claude Code: skills that share a name](https://code.claude.com/docs/en/skills.md)). Use that only when a repo hook insists on a skill by name, and say so in `workflow.md`, since nothing else shows which one ran. Plugin skills are namespaced and can't be replaced this way. A hook can't be switched off on its own: a repo's hooks go with its `.claude/settings.json`, a plugin's with the plugin, which you can turn off for yourself in the repo's `.claude/settings.local.json`.

**Standards.** `build` builds to a short list of rules, and `ai-review` judges the change against them and the work item, not against the code around it: style is matched to the surroundings, design flaws aren't. The first of these applies, never a merge:

1. `~/.config/workshop/repos/<repo>/standards.md`, yours for this repo.
2. `.workshop/standards.md` in the repo, read from the base branch.
3. Workshop's default, [`standards.md`](../../plugins/workshop/standards.md): changed behaviour has a test, errors are handled or raised and never swallowed, and no new copy of an existing helper.

A file of your own replaces the default, so copy over the rules you want to keep. Write one line a rule, about 15 at most, each with an ID, when it applies, why, and a check a reviewer can apply to a diff. It can name a pattern not to copy:

```markdown
- `S4` No catch-all `except` in new code, though `legacy/` has them. When: the change handles an error. Why: they hide faults. Check: each new `except` names what it catches.
```

Workshop copies the file into the run's folder as `standards.md`, headed by where it came from, each time it prompts an agent that reads it. The repo's is read from `origin/<base>`, never from the worktree or a PR's branch, so a change can't relax the rules it's judged by. In a stack, that's the base the bottom PR sits on. A PR that edits `.workshop/standards.md` is judged by the old copy, and the review's Needs you says to check the edit. Where a break of a standard changes behaviour, the review sends the work back. Other breaks wait as notes.

The plan from `tasks` gives the goal and why, the constraints, what done looks like with its tests, and the risks, with steps only where order matters. Constraints are labelled `**Non-goal:**`, `**Invariant:**` or `**Limit:**`, and what was inferred is marked `(high confidence)`, `(medium confidence)` or `(needs review)`, as is the work item text the `prepare` talks write. Unmarked means a person said it. The builder chooses the approach, and the reviewer judges the change against what done looks like, not against the plan's steps. A change that alters an `**Invariant:**`, or the scope, needs you.

A builder may depart from the surrounding code, a standard or the plan, and lists each departure with its reason under `## Departures` in its report. For the plan, that's what it said, what was done instead and why. A departure that changes the scope or what done looks like isn't built: the builder asks first. The reviewer gets that section, and the PR text carries it. A reason can soften a code-quality finding, such as naming, structure or duplication, never a correctness, security, edge-case or test one. `workshop doctor` names the file each repo uses.

**Rules that hold for every input.** `tasks` names each such rule of a change as an `**Invariant:**` with its kind. There are four kinds: round trip, same result when run twice, a rule that always holds and old and new code agree. `build` writes a property test for each, which tries many generated inputs. It uses the repo's property library. Where there is none, it uses a fixed seed and adds no dependency. A refactor gets a differential test, which runs old and new code on the same inputs. A hidden acceptance test, below, may be a property test too. `ai-review` blocks a change where a named rule has no test on generated inputs.

**Hidden acceptance tests.** The `acceptance-tests` step goes after `tasks`, or after `approve` in a pipeline with a gate, so a rejected plan is revised before its tests are written. A fresh agent writes tests from the bullets or table rows under the plan's `## Done…` or `## What done…` heading before anything is built. They're kept in `hidden-tests/` in the run's folder, never in the worktree or git: `manifest.json` gives each done line, by number, its test files and the id for `$TEST`, or the reason it has none, and `tree/` holds the files at their paths in the repo. Where a done line has neither, or the step's report holds test code, the agent is told once and then the run stops. The M-medium, M-high, L-medium and L-high [profile cells](../reference/pipelines.md#pipelines) have the step, and no shipped pipeline file does. A repo that sets `pipeline` gets it only by listing it there, with `proof`, and a cell you replace has it only where you add it. A pipeline with the step but no `proof` writes tests that nothing runs. `proof` runs only the newest set, and [sending work back](send-work-back.md#sending-work-back) says where older sets go.

In such a run `proof` copies the tests from the run's folder into the worktree and runs each through `test`, after a bug's two runs. Any non-zero exit or timeout sends the work back to `build`, naming the done line but holding no test code or output. The exception is a test that fails twice in a row. Workshop [checks it first](../../plugins/workshop/workshop/features/hidden_check.md). A wrong test is written again and sends nothing back. Each run has the same limit as a bug's, so in the worst case `proof` takes that limit times the number of done lines with tests. The logs are in `hidden-tests/runs/` in the run's folder. It never writes over a file it didn't copy: where one is in the way, such as one the builder added at that path, the run stops, and you move it and retry, or `workshop override`, which runs no hidden test. A committed file at a test's path that differs from it stops the run the same way, and one that matches it byte for byte is run as it is. When proof ends, whether it passes, fails, stops or is passed by hand, it takes its copies out and puts a committed file back as committed, so the tests never reach the PR or CI. A pass by hand at `proof` also [passes the done lines](../reference/pipelines.md#pipelines) whose hidden test failed. That lasts for the rest of the run. Done lines with a reason are listed in `proof.md` and `evidence.md`. Without a `test` command or a usable manifest the tests are `unverified` under Needs you, and fail nothing.

The copies stay in the PR as ordinary tests, apart from any at a path git ignores, which you're told of. To drop them, delete them on the draft or ask for that at your-review. A later round of `proof`, such as after a CI fix or a rework, copies them again, so delete them after the last one.

**Replacing a step's whole method.** Put a file with its prompt's name, such as `ai-review.md`, in a `prompts/` folder above. It replaces workshop's method for that step, so it can be just `/our-review`, and the skill does the rest. A first line that's a skill command is typed as one, so the skill runs. A skill can hand work to a subagent. Workshop always adds its part underneath: where the agent reads and writes, the verdict, how to ask you, what it may commit and push, and that it doesn't post. Your file can't change those. To start from workshop's own, copy it from `workshop/prompts/`: only the part above `<!-- workshop -->` counts. Skill choices that aren't a whole method belong in `workflow.md`.

**The high-risk rubric.** In the high cells, `ai-review` and `security` are also held to a stricter bar. It's the `## High risk` section of the repo's `REVIEW.md`, or where there's none, of workshop's [`rubric-high.md`](../../plugins/workshop/rubric-high.md). Like the standards, it's copied into the run's folder, as `rubric.md`, and read from `origin/<base>`, so a change can't relax the rubric it's judged by. Keep the section to what should block a risky change: reviewers in every cell read `REVIEW.md`, high risk or not.
