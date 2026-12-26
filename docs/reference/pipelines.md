---
type: Reference
title: "Pipelines"
description: "The pipelines, their steps and what each step hands on."
tags: ["pipelines", "steps"]
status: draft
---
## Pipelines

A pipeline is a list of steps, and `steps.toml` says what each step does. Set one per repo with `pipeline = "<name>"`. The shipped ones are in `pipelines/`:

```toml
work_item_stage = "Plan and Design"
steps = ["tasks", "build", "qa", "proof", "ai-review", "open-pr", "ci", "copilot"]
```

| Pipeline | Steps |
|---|---|
| `ticket` | `tasks`, `build` by a fresh agent, `qa`, `proof`, `ai-review` by another, `pr-text`, `open-pr`, then `ci`, which waits for the checks on the draft and sends red back to `build` ([not every red](#a-red-check-the-base-doesnt-require)), and `copilot` when `[review] copilot` is on |
| `gated` | The same, with your approval after `tasks` |
| `ticket-solo` | A trial for small work items: `ticket`'s steps, with one Opus agent for `tasks` and `build`, so nothing is lost between planning and building, and fixes go back to it. Both run at `medium` effort. A repo opts in. There's no plan gate, so `gated` has no solo twin |
| `review` | `qa`, then `ai-review` of a PR by a fresh agent, into hunk with the reviewer beside it. Posting removes the workspace and checkout |
| `reply` | `reply`, then `qa` for a small fix, or for rework your yes, `build` by a fresh agent, `qa` and `ai-review`: an agent answers comments on your own PR. On a low-risk work item, workshop [can build the rework with no yes](../../plugins/workshop/workshop/features/own_rework.md) |
| `fix-ci` | `fix-ci`, an agent finding why your PR's CI fails and fixing it, then `qa`, then `ci`, which pushes and watches the checks |
| `fix-conflict` | `fix-conflict`, an agent merging the base into your conflicting PR, then `qa`, then `ci`, as for `fix-ci` |
| `sweep-deps`, `sweep-docs`, `sweep-backlog`, `sweep-logs` | A read-only agent looks at the repo, then your go on what it proposes |
| `sweep-learn` | The same, from the rounds that failed on the repo, which workshop gathers for it. It proposes guards and standing decisions |
| `small` | `queue` alone, for a work item sized S at low or medium risk. A new work item gets no run and joins the queue, and its delivery starts at `tasks` |
| `medium` | `interview-work-item`, one fresh agent that asks you about requirements and design together, for a work item sized M at low or medium risk, or a high-risk S |
| `large` | `interview-work-item-requirements` and `interview-work-item-design`, two fresh agents that ask you one question at a time, each with your go after it, for a work item sized L, or a high-risk M |
| `prepare-draft` | `write-work-item`, one fresh agent that drafts both for you to mark up, in place of `medium` where [a repo picks the draft](work-items.md#a-draft-instead-of-the-talk) |
| `prepare-staged` | `outline`, then a `light-<n>` draft or an `explore-<n>` talk for each sub-topic not settled, then `join`, in place of `large` where a repo names it |
| `analysis` | `tasks` plans the questions, `investigate` reads the sources in a fresh read-only agent, and `write-up` writes `report.md`. `report-review`, another fresh agent, checks each claim against its source. Then your go at `approve`. A work item with the `analysis` label runs it, and gets no PR. See [Analysis work items](#analysis-work-items) |

`prepare-draft` and `prepare-staged` are other ways to prepare, for a repo to pick.

`prepare` and `prepare-medium` are old names for `large` and `medium`. A config that names one gets the new pipeline. Your own file under an old name wins where the config names it. It also runs where you have no file under the new name. `workshop doctor` warns of each old name and gives the new one.

Your own `small.toml`, `medium.toml` or `large.toml` must have `queue` as its last step. Without it, `workshop prepare` refuses the work item before any label changes. `workshop doctor` fails on such a file where the size and risk of a work item can pick it.

A delivery doesn't run `ticket` as it is, unless the repo sets `pipeline`. It runs the cell of the **profile table** that its work item's size and risk pick, raised to its [floor](#a-floor-for-one-work-item) if it has one, from `profiles.toml`. The table has a cell for each size (S, M, L) and risk (low, medium, high). A cell starts from `ticket` and sets which steps run, each agent step's model and effort, how many times qa, proof, `ai-review`, `security` or a failing CI can send the work back to `build` (`rounds`), the run's budget (`max_usd`), and whether each drafted PR gets an [second AI review](workflow.md#the-path-of-a-work-item) (`second_ai_review`, on from M, and from medium risk). The high cells also have a [reviewer panel](../../plugins/workshop/workshop/features/panel.md) beside `ai-review`. From the second send-back by one step, the builder writes a [design note](../../plugins/workshop/workshop/features/design_note.md) first. The copilot round, CI reruns and the approve gate's revisions keep their own limits. Both are chosen when the work item is [prepared](work-items.md#backlog). Risk is how much could go wrong: changes to auth, data, migrations, rule files and public interfaces raise it. A cell also sets the [effort ladder](../../plugins/workshop/workshop/features/ladder.md) of its builds (`ladder`). A work item never rated is low:

| Cell | Steps | tasks / build / ai-review | Rounds | `max_usd` |
|---|---|---|---|---|
| S-low | `ticket` without `copilot` | sonnet medium / sonnet medium / sonnet high | 1 | 5 |
| S-medium | `ticket` + `security` | opus high / sonnet high / sonnet high | 2 | 8 |
| S-high | `ticket` + `security` | opus high / opus medium / opus high | 2 | 12 |
| M-low | `ticket`, as it is | the same as S-medium | 2 | 10 |
| M-medium | `ticket` + `security`, and [hidden acceptance tests](../how-to/change-a-pipeline.md#changing-how-a-step-works) after `tasks` | the same as S-medium | 2 | 15 |
| M-high | `ticket` + `security`, your approval after `tasks`, then [hidden acceptance tests](../how-to/change-a-pipeline.md#changing-how-a-step-works) | opus xhigh / opus medium / opus high | 3 | 25 |
| L-low | `ticket` | opus high / opus medium / sonnet high | 2 | 20 |
| L-medium | `ticket` + `security`, and [hidden acceptance tests](../how-to/change-a-pipeline.md#changing-how-a-step-works) after `tasks` | opus high / opus medium / sonnet high | 3 | 30 |
| L-high | `ticket` + `security`, your approval after `tasks`, then [hidden acceptance tests](../how-to/change-a-pipeline.md#changing-how-a-step-works) | opus xhigh / opus high / opus high | 3 | 50 |

A second reviewer, `security`, can come straight after `ai-review`. The two then read before any work goes back. This holds where both steps are built in and send work back to the same step. A run on a PR is the exception: there `security` reads only once `ai-review` has passed.

- `security` reads whatever the verdict of `ai-review` is. If either has a `blocking` finding, one send-back gives the builder both reports.
- After a fix, a reviewer with `blocking` findings reads again. A reviewer whose files changed reads again too.
- A reviewer that passed, with no file changed, waits. It reads once the other has no `blocking` finding left. Both must pass before the run goes on.
- A `restack` or `fix-conflict` step between the two does not split the pair.
- Your own `fix-conflict` pipeline can hold a review. It is never one of the two, even as `ai-review`.
- A later step of the pipeline waits for both. Workshop first acts on a `blocking` or `NEEDS_YOU` verdict not yet sent back. A reviewer whose `PASS` is on old files reads again. `restack`, `fix-conflict` and steps after a merge do not wait.
- While a conflict fix is not pushed, the run leaves out `pr-text` and `open-pr`. The added fix steps stay until the push. Once both reviews pass, the run skips them. A no or a retry can still send it to one. Reviews and gates of the repo still run before `ci`, which checks the fix and pushes it.
- A stop comes only after both have read. This covers `NEEDS_YOU` and the cap on rounds, which each reviewer counts alone.
- `workshop override` passes only the reviewer the run stopped at. Findings of the other still go back.
- A round that both sent back is one failed fix. It counts until both have passed.
- `workshop rethink` and the Operator list the findings of both.
- A run already under way at an update of workshop keeps its order of steps.

`security` is a second reviewer, run after `ai-review` in every medium and high cell, on `opus` at `high`. It looks for security faults alone, marks each finding `blocking`, `note` or `pre-existing`, and sends the work back to `build` for a `blocking` one. Its findings are handled like [`ai-review`'s](#pipelines): a new `blocking` one is checked, each gets its outcome in `findings.json`, hunk shows its notes marked `security:`, and the handover lists its `pre-existing` and `note` findings. Its report is `security.md` in the run's folder. Its later rounds read `git diff {since} {now}` through `security-re-review.md`, as `ai-review` does through `ai-re-review.md`. In the high cells, it and `ai-review` are also held to the [high-risk rubric](../how-to/change-a-pipeline.md#changing-how-a-step-works), and `ai-review` runs on `opus`: elsewhere it runs on `sonnet`, which found as much as `opus` in the `ai-review` evals at a third of the cost, though those evals can't yet tell them apart on harder bugs.

Before the agent starts, workshop runs three scanners over copies of the changed files. That takes in uncommitted and new files.

- `gitleaks` looks for secrets. You install it and put it on your `PATH`.
- `zizmor` checks GitHub Actions workflows.
- `ruff` runs its `S` rules on Python, without `S101`.

`zizmor` and `ruff` run through `uvx` at fixed versions. The agent reads the list in `scanners.md` in the folder of the run. `security.md` ends with the same list.

Each finding is a rule and a place, never the text found. The list also says where a scanner found nothing or had no file to check. A scanner that is missing, fails or runs too long counts as skipped. So does a file for `zizmor` or `ruff` that isn't UTF-8.

An ignore comment or a config file in your repo can't hide a finding. A scan can't see a secret that was added and then removed. Workshop has [its own check on commits](safety.md#safety) for some kinds of secret. A scanner hit alone sends nothing back.

The size and the risk are those logged when the work item was prepared. With none logged, each comes from the work item's label, and failing that the size is M and the risk low, so a work item with neither runs M-low, which is `ticket` as it is. Only a repo with [`needs_labels`](work-items.md) off starts a work item with neither. A repo without `[review] copilot` has no `copilot` step in any cell. Each run logs a `profiled` event with its cell, the floor the work item asked for, where the size and the risk came from and whether workshop's or the repo's cell decided, and `workshop doctor` lists a repo's nine cells with the replaced ones marked.

A step can send a share of its runs to a second model, effort or prompt: see [Trial a second model, effort or prompt](../../plugins/workshop/workshop/features/trial.md).

#### Analysis work items

A work item with the `analysis` label ends in a report, not a PR. `[backlog] analysis` renames the label. The label wins over the repo's `pipeline`. The run takes the work item from the queue as any work item does, and its checkout is read-only. Its branch is never pushed.

- The cell comes from `profiles-analysis.toml` by size alone, as a report changes no code. S plans and writes on `sonnet`, M and L on `opus`. The budgets are $4, $8 and $15.
- `investigate` reads code, docs, logs and work items. `analysis_mcp` in the repo's table names the connectors it gets, and no other step gets them. A connector comes whole, so `analysis_deny` lists its write tools by full name, such as `{ "claude.ai Slite" = ["mcp__claude_ai_Slite__create-note"] }`. Workshop puts them in the deny list of the agent, and Claude Code then hides them. A connector that only reads takes an empty list. `workshop doctor` warns of a connector missing from `analysis_deny`. `analysis_deny_commands` blocks CLI writes the same way, as Claude Code rules such as `Bash(gh pr merge:*)`. A rule on a command matches its start only, so the prompt still asks the agent to read alone.
- `write-up` opens `report.md` with `### Summary`. Workshop posts the summary as a comment. Jira gets the whole report attached. Elsewhere it sits folded under the summary.
- `report-review` checks each claim against its source, and sends the report back to `write-up` up to twice. It passes again only on the same report and page.
- At `approve`, the board lists the run under Needs you with the PRs to review, oldest first. It shows the path of `report.md`, the work item, the summary and the places the report proposes under `## Where this goes`. Your go keeps those places. To name others, type `places:` and then the places on the board, split by `;`, or run `workshop approve <key> "<places>"`, with or without `places:` in front. `places.md` in the run folder holds the ones that stand. A no sends the report back to `write-up`.
- On your go, each place goes through the publisher whose name starts it, as `<publisher>: <where>`. `[[publishers]]` in config sets them, and `write-up` gets their names. The gate refuses a place with no publisher, and `places: none` keeps the report to the work item. A command gets the path of the report on stdin and the place in `WORKSHOP_PLACE`, and prints a link last. An agent gets the report and the place in its prompt. It may use its `tools`, and any your own settings allow, and ends its reply with the link. Neither gets the verdict line or `## Where this goes`. `links.json` keeps each link, and a retry posts only to places not yet in it. The work item comment lists every link. A report that belongs in a repo, such as an ADR, needs an ordinary work item and a PR instead.
- `write-up` can save a page in `page/` in the run folder, and `report-review` reads it too. A publisher with `lead = true` has the Principal publish that page as a private artifact. The run posts to the other places first, then waits for the link. The Principal hands it over with `workshop published <key> <publisher> "<link>"`. The gate refuses a place for this publisher with no `page/index.html`. [A page the Principal publishes](../../plugins/workshop/workshop/features/published.md) has the rest.
- `workshop doctor` checks each publisher. It warns of an agent whose tools can delete. It also warns of a `lead` publisher where the Principal has never been opened.
- The work item then moves to `done`, and the run ends with its checkout removed.
- `stats` counts analysis runs on their own line, outside every work item figure.

**Evidence from the running app (off by default).** The `evidence` step goes after `proof`, so no browser is run on a build that `proof` would send back. No shipped pipeline or profile cell has it: list it in a pipeline of your own, or add it to a cell with `insert = { evidence = "proof" }`. A fresh read-only agent starts the app as the repo's README, `CLAUDE.md` and skills say, drives it with Playwright through the bullets or table rows under the plan's `## Done…` heading (or, with none, the rows of the builder's acceptance-criteria table), and saves captures in `captures/` in the run's folder, emptied each round. Its report, `app-evidence.md`, has a row for each criterion that can be seen in the app, and lists the rest as not visible. Workshop reads the rows, not the verdict line: all `shown` goes on; any `not shown` goes back to the builder, counted like other send-backs; any `couldn't run` stops for you, even beside a `not shown`. A criterion left out, or a `shown` row whose capture is missing, is told to the agent once and then stops the run, as does a run with nothing to check. A report with every criterion listed as not visible stops the run at once and names them, unless the task list says `Visible in the app: no`, a line the planner is asked for only in a pipeline with this step, and read as the planning step ends. Where a criterion is about a file the app produces, such as a PDF report or a CSV, the agent saves the file in `captures/` with a PNG of each page beside it, `<file>.page-<n>.png`, or of its first rows, `<file>.rows.png`. It renders PDF pages with `uvx` and `pymupdf`, so the repo needs nothing added. To start the app another way, such as on made-up data, say how in the repo's [`workflow.md`](../how-to/change-a-pipeline.md#changing-how-a-step-works), which every step follows over the repo's own guidance. The handover names the captures folder and each criterion not visible in the app. It counts the captures, with produced files and their page images apart from screenshots. After the step, workshop stops the run where it changed or created a lockfile git can see (put back in a worktree the run owns), or where a process it started is still running: the stop names each by pid and command, and workshop stops none of them. Processes are found by a variable in the environment of the commands the agent runs, which `nohup`, `setsid` and a double fork keep. Not seen: what a daemon starts for the agent, such as a Docker container or a `tmux` window; a program that moves or clears its environment, as Chromium does (Playwright's browser ends with the script that drives it, which is seen, but one started by itself isn't); and an agent herdr brings back with a bare `claude --resume`. The step needs `fresh = true` and `read_only = true`. Nothing is uploaded or posted to GitHub. Playwright and its browser are fetched as needed, and a machine that can't get them stops the run.

#### A floor for one work item

Where a work item needs more care than its size and risk give it, put a line of its own in the work item's description:

```
profile-floor: M-medium
```

The cell is one of the nine, `S-low` to `L-high`. A floor only raises, and each axis on its own: a low-risk L work item with floor `M-medium` runs L-medium, a low-risk S work item runs M-medium, and a high-risk S work item runs M-high. With several floor lines, the highest on each axis counts. Only the description counts, not comments, and only a whole line outside a code block, so a mention inside a sentence or an example sets no floor. A line that names no cell, or a floor that reaches a broken cell, holds the work item unclaimed: `workshop status` and the Backlog say why, `workshop start` refuses, and other work items still start. A repo that sets `pipeline` ignores floors. Preparing the work item doesn't change with its floor.

A repo replaces a whole cell, not single keys, with a table named for it. A cell takes `pipeline` (what it starts from, default `ticket`), `steps` (a whole new list), or `drop` and `insert` to change the pipeline's own list, `step` tables as a pipeline's `[step.<name>]` tables, `rounds`, `max_usd`, `ladder`, `second_ai_review`, `reviewers`, `reviewer_models` and `prepare`. `reviewers` is how many read the change at the first round of `ai-review`, from 1 to 3, and 1 where left out. `reviewer_models` names a model for each one after the first. Nothing acts on what the extra ones find. Two on `sonnet` and the merge call cost about $2.25 a work item: see [the reviewer panel](../../plugins/workshop/workshop/features/panel.md). `second_ai_review` is `true` or `false`, and a cell you replace without it has none, so it is off. `prepare` says how a new work item of the cell is prepared. It takes `small`, `medium`, `large`, `none` or a pipeline of your own. `none` starts no run. `small` starts none either, unless your own `small.toml` lists a step before `queue`. A cell you replace without it keeps the `prepare` of workshop's cell of that size and risk. On your own `ticket` pipeline, a cell's settings for a workshop step you left out are skipped, and so is an `insert` of a step you already have. An `insert` after a step you don't have fails, so M-medium and L-medium need `tasks`, M-high and L-high need `tasks` or your own `approve`, and every medium and high cell needs `ai-review` or your own `security`. A replaced medium or high cell has `security` only where it lists it, and the rubric only where its `step` tables ask for it, with `rubric = "high-risk"`. The other eight cells stay workshop's. A cell with an unknown step, a bad effort, round count, budget or ladder fails `workshop doctor`, and a work item that reaches it won't start.

```toml
[repos.my-app.profiles.S-low]
rounds = 2
max_usd = 6
step.build = { model = "sonnet", effort = "high" }
```

`work_item_stage` names the stage the work item itself stands for. It has no steps yet, so it leads the Workflow panel with the work item, and it counts in the strip. Only `work-item.md`, `answers.md` and `context.md` sit under it. Some files belong to a named step, and appear under it. Most others appear under the step running at the last write. A file written for a prompt, such as `standards.md`, appears under the next step. All rounds of a file stay together. A file with no known place goes under `Other` at the end. Any step can set `stage`, and the Workflow panel groups by it. It's a free name, so use your own, and leave it out for a flat list. The shipped pipelines use Build, Test and Deploy, from [the AI-native SDLC playbook](https://claude.com/resources/articles/the-ai-native-sdlc-playbook).

Every run folder holds a `where.md`, which only workshop writes. It lists the pipeline's steps in order, says which step the run is at and whether it is not started, working, waiting, held or finished, names the last step's result, and says where each result of the current step goes next, with the rounds a send-back has used. A fresh agent reads it to tell what runs next, and every step's prompt points to it. Workshop rewrites it on each save where its text has changed, so a hand edit doesn't last. A failed write is logged as a `check_failed` event and the run carries on. The board leaves it out of a run's reports. A run that has never saved since this was added has none.

`pr-text` writes the PR title and description to `pr.md` in the run folder. A fresh agent fills the repo's PR template from the work item, the builder's report and the review. It uses your own prose style skill, or the repo's where you have none. `open-pr` checks that the title starts with the work item key and that every `##` heading of the template is there. It sends the text back once with what's missing, and stops the run if it's still wrong. The commit takes the same title, and a later round rewrites the open PR's text. When a design splits a work item, the work item takes the name of PR 1, the only PR it builds.

A `command` step runs what the repo sets for that step id under `[repos.<name>.commands]`, with no agent and no tokens. Its output is the report, and a failed `qa` goes back to `build`. If `build` then leaves the files as `qa` failed on them, the run stops before `qa` runs again. Fix the cause, then `retry`. A command is a string, or a list of them: each item runs in its own shell from the worktree root, a failure doesn't stop the ones after it, and the step fails at the end, naming each item that failed. A repo without the command skips the step, shown as `SKIPPED`, and `ai-review` runs the repo's checks itself. With [`touched`](../how-to/write-a-qa-command.md#testing-only-what-a-change-touches) set, `qa` runs its own commands, then tests picked for the change. CI runs the full suite. Commands run as you, with your access, so only set them on repos you trust. A `ci` command starts CI on a draft, for a repo whose CI skips drafts, such as `az pipelines run --id 12 --branch "$BRANCH"`, and is one string, not a list. The `ci` step runs it after each push, so the draft reaches you with green checks. A `ci_by_hand` command runs only on `workshop ci`, so a draft stays quiet until you want CI. A `ci_status` command prints the CI runs for `$BRANCH` that GitHub doesn't show, such as Azure runs started by hand, and `workshop pr-context` adds its output. A repo with no checks at all goes on after 10 minutes. With `touched` set, the run stops instead. Where a round of rework moves the branch onto the base, `open-pr` replaces the branch on GitHub. It does that only while the branch still holds the commit workshop pushed last, or one this worktree has been on, such as an agent's own push. A push by anyone else stops the run.

#### A red check the base doesn't require

The base requires the checks that its rulesets or branch protection list. Where only other checks fail, `ci` doesn't send the work back.

It waits for the required ones to pass and the rest to end. Then it reruns the failed ones, once for each pushed commit.

- Where one fails again, the run still finishes. The report of `ci` and the handover name it, with its link.
- Only GitHub Actions and Azure Pipelines checks can be rerun. An Actions run is rerun only if it is in the repo of the PR and on its commit. A check that can't be rerun is named as not rerun. A refused rerun is named with the reason.
- At the time limit, the run finishes if each required check has passed. A rerun that has not ended doesn't stop this, and the report names that check.
- Each red check goes back where the base requires none, or workshop can't read them. So does one beside a skipped required check, as a failed job can skip one.
- A `fix-ci` or `fix-conflict` run counts every red check, and so does [`workshop merge`](../how-to/deploy.md).

Where a required check fails, every red check goes back. In the report of `ci`, workshop marks the ones the base doesn't require. [When a CI fix stops for you](../how-to/review-a-pr.md#when-a-ci-fix-stops-for-you) says what the agent does with them. Workshop also lists each required check that GitHub skipped.

#### A clash at ci

GitHub starts no pull request workflow while a PR clashes with its base. That is why `ci` looks for a clash before it judges any check. It merges the base in. Where git can't do that alone, an agent runs the `fix-conflict` step, by the rules in [Keeping a PR green](../how-to/review-a-pr.md#keeping-a-pr-green). Then `qa` runs, workshop pushes the merge and `ci` waits afresh. An open PR waits for your go before that push.

- `ci` fixes a clash up to three times in a run. The next clash stops the run. A `restack` conflict is not one of the three.
- The work of an agent here or in `restack` needs a later review. Without one, [the tick](../../plugins/workshop/workshop/features/land.md#landing-from-the-tick) won't merge the PR.
- The run also stops where the agent needs your call, and names the files.
- It stops too where the merge is not committed, or the branch was rebased.
- A stacked PR is left to the restack. The run stops at the time limit if the PR still clashes.

#### Tests for blocking findings

Where the repo sets a `test` command and the pipeline has a `qa` step, `ai-review` may write a test with a `blocking` finding: a new file, in the run's folder under `finding-tests/`, with a `Test:` line and a `Files:` line in the finding. The review is told to follow the test rules of the repo. The rework is told to run each of those tests before it ends its turn. After the rework, `qa` runs the reviewer's own copy of it twice with `test`, at the code the review read, where it has to fail or run past the time limit, and with the change, where it has to pass. This runs after the `qa` command, or with no `qa` command at all, whether or not the work item is a bug. A test that fails with the change, or isn't at its path in the worktree, goes back to `build` under `qa`'s own round cap, unless the builder lists the finding under `## Disputed` that round. A test that passes at the reviewed code proves nothing, so its finding is judged as prose. The next review reads both runs and any difference in the landed copy from `finding-tests.md`. A finding with no test works as it did, and reviews of other people's PRs write none. A test that still fails once the rounds of `qa` run out stops the run. `ai-review` and `security` may write a test for a `pre-existing` finding too. A test from `security` goes under `finding-tests/security/`. Workshop runs it [as the review ends](../../plugins/workshop/workshop/features/pre_existing.md#two-runs-of-the-test-one-a-side). Where that finding becomes `blocking`, `qa` holds the rework to its test in the same way.

The `proof` step, in `ticket`, `ticket-solo` and `gated`, checks the builder's claims. The builder's report, `build.md`, has a table of acceptance criteria, each `pass`, `fail` or `unverified`, with evidence you can rerun. A missing table, a `fail` row, a status outside those three or a `pass` with no evidence goes back to `build`, twice at most. Workshop reads every table under `## Acceptance criteria`. It leaves a row out only where both of these are true. The row is in a table with a `Finding` column. No cell in the row says `fail`, `failed` or `unverified`. A skip, xfail, retry or sleep added to a test file the branch's base already has goes back too: if you mean it, `workshop override` at `proof` lets those lines through for the rest of the run. One written in a string or a comment doesn't count, apart from `--reruns` and a quoted `retries` key, which are config values. In a JS or TS line, a `/` that doesn't start a comment could start a regex or divide, so everything after it counts. The builder reads the rule on these lines in the prompts of `build`, `fix-ci` and `fix-conflict`. A step that a repo sets as its own doesn't get it. `ai-review` judges each criterion itself from `evidence.md`, which has the evidence but not the builder's status. `build.md` is still in the run's folder, so this keeps the statuses out of what the reviewer is pointed to, not out of its reach, and a review step of your own has it listed among the earlier reports. An `unverified` criterion doesn't block: you see it under Needs you in the review and the handover. The PR carries the table, under Testing where `pr-text` writes it, and a `## How to revert` section. A fix for CI, a conflict or a reply gets the same check for skips, xfails, retries and sleeps before `qa`. Where the rounds of this check run out, the run stops for you.

**A short turn to fix the table.** With a `proof` step, workshop reads the criteria table each time the builder finishes. Each fault of the table above is a fault of form, bar a `fail` row. So is a table with no rows. If a table has faults of form alone, workshop gives the same builder one turn. Workshop tells it to fix the report and change no code. The turn is no send-back, as it uses no round of `proof`. A table with a `fail` row gets no such turn. If a fault remains, `proof` sends the work back.

For a bug, the `proof` step also runs the test itself, where the repo sets a `test` command. The task list says `Bug: yes` or `Bug: no`, and a work item the tracker marks a bug counts either way: a GitHub `bug` label or a Jira `Bug` issue type. The `build` prompt gives the command, and asks the builder to try the name in it. The builder names a regression test and its files under `## Regression test`, and workshop runs `test` twice in the run's worktree: first with the files as the base has them, plus those test files, then with the change. The test has to fail, or run past its time limit, at the base and pass with the change, or the work goes back to `build`. Each run gets the step's `minutes`, else `qa_minutes`, else 45. `ai-review` gets both runs' output in `evidence.md`. With the `acceptance-tests` step, `proof` then runs the [hidden acceptance tests](../how-to/change-a-pipeline.md#changing-how-a-step-works), whether or not the work item is a bug. Without a `test` command no test runs and no `## Regression test` is asked for: the bug's proof is `unverified`, which blocks nothing and is listed under Needs you.

**Passed lines.** You can run `workshop override` on a run stopped at `proof`. It also passes each done line whose hidden test failed there. That lasts for the rest of the run, for bugs and other work items. The pass takes every such line, even where only one test is out of date. Read the `proof` report before you pass. A `proof` that stops partway has no report. The reason for the stop then has each done line that a pass would waive. `workshop explain` then gives each passed line and its note one row.

A later `proof` still runs the test. A failure on a passed line sends nothing back. The `proof` report, the event log and Needs you each record it. Workshop matches a line on its text and hidden test. That means the test id given as `$TEST` and what the test files say. The number of the line can change. A reworded line or a rewritten test counts as new. A pass on a line whose test was rewritten replaces the earlier pass, note included. Where two lines have the same text, a pass on one keeps an earlier pass on the other. A `retry` keeps passed lines. A `--restart` drops them.

The task list also has a `FILES:` line: the files the build plans to change, or folders ending in `/`, split by spaces. No globs.

Where a Python, Markdown or shell file exists, an entry names the part to change, as `path#name`. A second part repeats the path, as in `src/a.py#one src/a.py#Store.event`. In any other file, a name holds the whole file. In Python, a name is a function, a class, `Class.method` or a top-level name. `EVENTS.board_ask` is one entry of a top-level dict. In a shell file, a name is a function. Shell files end in `.sh`, `.bash`, `.zsh` or `.bats`. A script with no ending is held whole. In Markdown, a name is the anchor GitHub gives the heading. A name in Python or shell holds all under it, split at the dots. So `Store` holds `Store.event` but not `Storeroom`. A heading covers only the text up to the next heading. A bare path means the whole file, and a folder all its files. Workshop holds the whole file where an unmarked name is not in it. So `one()` or a heading in another case holds it all. So does a top-level function you have not written yet. The word after a `path#name` entry must be a path on its own. That means no `:`, and a `/` or a Python, Markdown or shell ending. Else Workshop holds that whole file. A remark in brackets there does the same. Workshop reads shell names only from [plain shell files](../../plugins/workshop/workshop/features/plan_check.md).

The name of a new class field ends in `+`, such as `store.py#Run.added+`. A new row of a top-level dict takes the same mark, as in `events.py#EVENTS.added+`. So does a new method, as in `tools.py#Tools.read_stack()+`. You can leave out its `()`. Without the mark, each of these holds the whole file. On any other name, Workshop ignores the mark and any `()` before it. Git merges additions where they sit apart. Two at one spot still clash.

A run that names the class or dict doesn't wait for a run that only adds to it. It does wait where the other run:

- Changes or removes a field of that class.
- Changes or removes a method the class had before.
- Has built a new method that [counts as its class](../../plugins/workshop/workshop/features/plan_check.md). One case is where it changed an old member too.
- Changes or removes a row that the plan names, alone or through its dict.
- Adds a field, method or row of the same name.

A run that names the whole file or its folder waits for an addition too. Naming a field that exists holds the whole file, so name the class to change one.

The `tasks` step also compares the plan with the other plans in the repo. Where one sets the opposite rule, the run [waits for the Principal](../../plugins/workshop/workshop/features/plan_clash.md).

Workshop reads the `FILES:` line as the `tasks` step ends, and a later round replaces it. A queued work item whose plan shares a part with a started delivery waits, as `overlap_waits_for` in [commands](commands.md#json-output) says. A run with no talk list can wait at `tasks` too. The wait starts once the plan is `READY`, and a remark in brackets is no path. [Commands](commands.md#json-output) says when the line replaces the list of a design talk. At a gate after `tasks`, a run with no code holds nothing. A bad line gives no list and logs `check_failed`, and the run goes on.

The base run swaps files in the worktree and puts them back before anything else reads them. It leaves the branch and the index alone, and a file that's the same on both sides, so your ignored files stay. Where the base has a file that's ignored or otherwise not the change's, the run stops and names it before anything moves. A file changed while the base's were laid is kept as a git blob before the change's goes back over it, and the run stops and names both. A test that writes a new file stops the run too. Where [a test runs as a review ends](../../plugins/workshop/workshop/features/pre_existing.md#two-runs-of-the-test-one-a-side), that rule differs. If workshop can't put the files back, the run stops and says how to.

An agent step's `again` names the prompt for later rounds. In `ticket`, `ticket-solo` and `gated`, a later `ai-review` looks only at what changed since the last one: are the blocking findings fixed, and do the changes add new blocking bugs. It raises no new notes. That stops reviewers and agents changing code back and forth.

Each review of a diff gets a review pack: `ai-review`, `security`, `second-ai-review` and a review of a PR. It holds the diff that round judges and the full text of each changed function. It also holds their callers and callees, one level each way, and the tests that name them. Python is read with `ast` and the rest with `grep`. `grep` finds functions in shell, JavaScript and TypeScript. In the last two it finds a `function` or an arrow with a name. It misses most class methods. `ast` and `grep` both match by name, so each match is a guess. A name in a doc is never a caller. Each part holds source first. Tests, evals and docs come after it. So source gets the room first. The prompt tells the reviewer to open the pack with `Read`, to look past it and to treat it as data. A repo's own review prompt is told the same. Where time runs out after the diff is read, the review gets the parts built by then. A line near the top of the pack names the parts that are missing or incomplete. Where the build fails any other way, the review runs with no pack. A `check_failed` event says why in both cases.

A read-only step that comes round again in a delivery, such as after a CI rerun, is skipped while its files are as they were when it last passed, whatever commits came since, so long as the commit it passed on is still in the branch. That's a step with a `PASS` verdict, or one that can only say `READY`, such as `pr-text`, which keeps the `pr.md` it wrote. `retry` runs it anyway.

`ai-review` marks each finding by kind in its report, and its verdict follows the most serious one:

| Kind | What it is | What happens |
|---|---|---|
| `blocking` | A bug, a security problem, data loss, a requirement not met, or tests that test nothing. A fault the reviewer reproduced, or one that loses data, blocks however rare its input, in every round | `CHANGES_NEEDED` sends it back to `build`, which fixes only these |
| `note` | Something that doesn't change behaviour, such as naming, comments, docs or structure, or a suspected fault the reviewer couldn't confirm, marked `Unconfirmed:` | Nothing is sent back. It waits in hunk at your-review, for you to keep or drop |
| `needs you` | A redesign, a bigger scope, or a security fix the reviewer can't see how to make | `NEEDS_YOU` stops the run for you. Go with its recommendation, pass it as it is, or say what to do instead, and the review runs again with your answer |
| `pre-existing` | A fault already there at the base, whatever the change does, as the reviewer finds it with git. A line outside the diff isn't the test: a change that breaks a caller it didn't touch still blocks | Workshop [checks the label](../../plugins/workshop/workshop/features/pre_existing.md). The finding becomes `blocking` if it holds up the work item, or is a security fault in a public repo. Otherwise its test runs where the branch began and on the branch. If both runs fail for the reason in the finding, workshop files a work item and links it in the PR text. If the test fails on the branch alone, the finding blocks. If the test shows neither, `git blame` decides, and a changed line blocks. A finding that keeps its label sends nothing back. It is in the handover and the notes. One with no work item gets [a draft](operator.md#follow-up-work-items) once the PR merges, and you choose whether to file it |

The reviewer probes a suspected fault before filing it. One that reproduces is `blocking`. One it can't confirm never blocks: a first review files it as a `note` starting `Unconfirmed:`, saying what was tried, and a later one, which raises no new notes, says it in a sentence under what it checked.

A finding names the class of bug and every place in the diff where it occurs, so that one round of fixes clears it. A builder that thinks a `blocking` finding is wrong changes nothing for it and says why under `## Disputed`, and the next review decides.

Before a new `blocking` finding sends work back, a cheaper model (`sonnet`) checks it against the code, reading callers and guards outside the diff too. It's a call of its own, so the reviewer doesn't judge its own findings, and it runs once a round, only when there's a new blocking finding. When in doubt it keeps the finding, as it does if the call fails. A dropped one moves to `## Checked and dropped` in `ai-review.md`, with the reason. If none is left to send back, the reviewer is asked to finish its report to match.

Each finding gets an outcome, kept in the run's `findings.json` and logged as a `finding` event, once a finding in each claim:

| Outcome | When |
|---|---|
| `fixed` | A later review lists it under `## Addressed` as fixed |
| `dropped` | The check above dropped it, or the reviewer withdrew it |
| `disputed` | The builder or you said it's wrong, and the review agreed |
| `accepted` | Kept as it is: by your answer, by your `override` at the review, or as a `note` still there when the review passes |
| `open` | Still unsettled when the run was dropped or restarted, a `pre-existing` finding handed on at a pass, or a finding a pass says nothing of |

A finding settled as anything but `open` and raised again is moved to `## Checked and dropped`, unless a file it names as `path:line` has changed since the round that settled it, or it names no file that can be found. It's the same finding by its id, or under a new id by place and claim: it names a file that a settled finding named, that file hasn't changed since the round that settled it, and a call of its own to a cheaper model (`sonnet`) says the two claims match. The call answers `SAME | reason` or `DIFFERENT | reason`, and anything but a clear `SAME` keeps the finding, as does a failed call. A finding with new evidence counts as a new claim. The dropped finding's reason names the old id, and the `checked` event lists the new id under `repeats`.

A finding can give its location first, as in `### F1 (a.py:3) blocking: one line` or `- F1 (a.py:3) blocking: one line`.

Each `blocking` finding of `ai-review` or `security` has a `Traced to:` line: `plan`, `build`, `test`, `ticket` or `narrow format`. Workshop logs the cause, or `unknown` where it can't read one. The cause changes nothing a run does: see [odd cases and causes](../../plugins/workshop/workshop/features/odd_cases.md).

A report whose verdict doesn't match its findings goes back to the reviewer once a round, and after that the verdict stands. A report with a finding written some other way than those, or its `###` heading, under `## Findings` isn't checked. When the rounds run out, the report's `## Needs you` lists each blocking finding still open and what each round tried on it, and the stop offers `Rethink the approach` beside `Run it again`. A rethink sends the run back to `build` with a prompt that lists those findings and tries, asks for the approach that failed to be named, and asks for another that settles them at the cause. The review after it is a full first round. It applies to `ai-review` and `security` alike, at their round cap: round 3 of a medium cell. `security` asks for the class of bug and every place, as `ai-review` does. A pipeline that gives `ai-review` its own `verdict` list needs `NEEDS_YOU` in it, with a `then.NEEDS_YOU` rule, or such a verdict stops the run as invalid, and the report isn't checked.

No third fix goes in on a theory that has failed twice. Each fix after a failed `qa`, CI or review states its premise, a line on what it believes is wrong. A fix counts as failed until the check that sent it passes. When the last two failed ones rest on the same premise, which a `sonnet` call judges, the next round may only run a diagnostic: the failing check with more output, a minimal repro or a probe. A second call checks that its output supports a new premise. If it does, the same agent fixes on that premise in the same round, and if not, the run stops for you with both premises and the output. A loop gets one diagnostic, and no limit on rounds changes. It starts again when you retry with a note, answer a question, reject at a gate or ask for rework. A bare retry or resume doesn't, and nor does the Operator.

Agent steps can set `model`, `effort`, `advisor`, `mcp`, `workshop_commands`, `tools`, `skills`, `subagent_model`, `rubric` (`high-risk`, the stricter bar a reviewer is also held to), `minutes` (default 45) and [`soft_minutes`](../../plugins/workshop/workshop/features/soft_limit.md) (default 30). `effort` is how hard the model thinks: `low`, `medium` (the default), `high` or `xhigh`. Claude Code's `max` isn't offered, as its settings refuse it and a resumed agent reads them. `advisor` sets the model behind [Claude Code's advisor](https://code.claude.com/docs/en/advisor.md) for that agent, and wins over the repo's `advisorModel`. Claude Code turns the advisor off on 5 January 2027, so no shipped step names one. A step that names one still loads, and workshop passes it on. `workshop_commands` names the acting commands this step's agent may run, such as `["start", "retry"]`. Every other agent is refused them. The step needs `fresh = true`, and the grant ends with the step. Workshop's steps start with:

| Step | Model | Effort | Agent |
|---|---|---|---|
| `tasks` | `opus` | `high` | shared |
| `build` | `sonnet` | `high` | fresh each round |
| `ai-review` | `sonnet` | `high` | fresh |
| `security` | `opus` | `high` | fresh |
| `pr-text`, `sweep` | `sonnet` | `medium` | fresh |
| `queue`, `explore`, `join` | `opus` | `medium` | fresh |
| `interview-work-item`, `write-work-item`, `outline`, `light` | `sonnet` | `medium` | fresh |
| `reply` | `opus` | `medium` | shared |
| `fix-ci`, `fix-conflict` | `sonnet` | `medium` | shared |

`large` runs its two talks on `opus`. `ticket-solo` runs `tasks` and `build` on `opus` at `medium`, as one shared agent that can edit. The restack agent, which resolves a conflict with the branch below, is a Sonnet. So is the after-merge agent. These use only Opus and Sonnet, which every plan has. A step of your own that names no model starts on your default.

Steps that aren't `fresh` share one agent, so they must agree on the model, the effort, `tools`, `skills`, `subagent_model` and `read_only`. An unset effort counts as `medium`. Two steps that name an `advisor` must name the same one.

One rule saves time in reports:

- No step runs a prose-review agent on a report that only workshop and you read. It runs no prose lint by hand and no rewrite pass on it either. The agent is for repo docs, commit messages and the PR description, `pr.md` included.

Every agent starts trimmed, as each tool, connector and skill it doesn't use is input it pays for on every turn:

- `tools` is the list the agent gets, passed as `--tools`. Workshop's read-only steps get Bash, Read, Write, the web and task tools, and no Edit, and a deny rule stops Write reaching the checkout while it still writes reports in the run's folder. `ai-review` and `security` keep Edit, as reviewers test a finding by changing the code for a moment and workshop puts it back. A step with no `tools` gets Claude Code's default set, and a repo can change any step's list with `[step.<name>] tools = [...]`.
- Skills and slash commands are off (`--disable-slash-commands`), unless the step sets `skills = true`, a prompt it can get opens with a `/skill`, the repo has `.claude/skills` or `.claude/commands`, or a `workflow.md` applies. For the run's own agent that covers every prompt of every step that isn't `fresh`, and `your-review.md`.
- Auto-memory is off, and `subagent_model` (default `sonnet`) is the model the agent's own sub-agents run on.

Settings survive a restart, as they're in `.claude/settings.local.json`, and the flags don't: a resumed agent keeps its tools' deny rule, no auto-memory and its sub-agent model, but loses `--tools`, `--strict-mcp-config` and `--disable-slash-commands`. It keeps the [lock on protected files](safety.md#the-lock-on-protected-files) too. Once a draft is handed over, the worktree keeps only the sub-agent model: a deny on editing its code, the lock or no memory would bind your own Claude sessions there, so a resumed lead loses those too. `workshop doctor` starts a real agent with all of them.

The prompt cache follows from the step. A `fresh` step that isn't `interactive` gets the 5-minute cache. A talk, the shared agent, and the reviewer of someone else's PR, which stays beside hunk to answer you, get the 1-hour one, so a pause while you think doesn't rewrite it.

The first step that isn't `fresh` sets the model your-review talks to, such as `tasks` in `ticket`. A pipeline whose steps are all fresh gets the `tasks` step's settings for it. When an agent comes back on the wrong model, look at `.claude/settings.local.json` in the run's worktree: workshop writes each agent's model, effort, advisor and cache there, and that's what a resume reads.

`workshop doctor` warns when your own Claude settings, or a repo's `.claude/settings.json`, set `opusplan`, which is Sonnet outside plan mode, or `defaultMode: plan`, which stops an agent at its plan. It also warns when a repo's settings run a file in the checkout, from a hook, `statusLine`, `fileSuggestion`, `apiKeyHelper` or another credential or header helper: Claude Code runs these past the deny list, and an agent can edit the file to write workshop's config or state. A command that runs the checkout's code without naming a file, such as `npm run lint`, isn't flagged. It probes each model the pipelines name with one short call, which spends a few tokens, and names the steps where one isn't available or another model answers. It warns of each step that names an `advisor`. It also warns of an `advisorModel` in your settings or the repo's. Agents inherit it. It doesn't probe advisor models.
