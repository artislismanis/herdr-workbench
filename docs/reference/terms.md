---
type: Reference
title: "Terms"
description: "The words a person meets in workshop: how a ticket moves, the steps that carry it, and the files and events that record it."
tags: ["terms"]
status: draft
---
Rewrites of the docs keep these words as written. For commands, see [Commands](commands.md).

## The flow

How a ticket moves, from idea to merged PR.

| Term | Means |
|---|---|
| Ticket | A unit of work in Jira or GitHub |
| Run | One ticket or PR going through a pipeline |
| Pipeline | The ordered steps a run follows |
| Stage | A group of steps on the board, such as Build or Self-review. [Workflow](workflow.md) lists them |
| Claim | A run starts and takes its ticket |
| Tick | One pass of the timer. It moves every run on and may start one ticket |
| Cell | A ticket's size (S, M or L) and risk (low, medium or high), such as `M-low`. It sets steps, models and budget |
| Go | Your yes. Workshop acts only after a go |
| Gate | A stop where you must say yes or no before the run goes on |
| Hold | A reason a run or ticket waits, such as usage limits |
| Park | Workshop stops a run after a failure, or after a no with nowhere to go |
| Retry | Run a stopped step again |
| Pass | Accept a stopped step as good enough and go on |
| Send back | Return the work to an earlier step |
| Drop | End a stopped run without finishing it |
| Land | A run's PR merges or closes with nothing left to follow |
| Needs you | The runs waiting on you. The other groups are With agents, With people and Done lately |
| Status | One word for each run: `fix`, `decide`, `check`, `merge`, `respond`, `review`, `working`, `waiting`, `merged`, `closed`, `dropped` or `done` |
| Draft | A PR not yet marked ready for review |
| Green | Every check on a PR passes |
| Watch | Workshop follows a delivery's PR for CI, conflicts and comments until it ends |
| Lead | The agent that answers a run's question from your standing decisions |
| Workstream | Tickets that make up one piece of work, with one lead |
| Standing decision | An answer of yours kept in `workflow.md` for the lead to reuse |
| Sweep | A scheduled look at a repo that proposes tickets or decisions |
| Quarantine | A ticket kept from starting after runs of it failed in a row |

## Steps

The steps that carry out the flow, in the order a delivery meets them. [Pipelines](pipelines.md) holds the rest.

| Term | Means |
|---|---|
| `tasks` | An agent plans the work as a task list |
| `approve` | A gate where you approve the task list |
| `implement` | A fresh agent builds the task list and writes the PR description |
| `qa` | The repo's own checks, run as a command |
| `proof` | Checks the builder's acceptance criteria |
| `ai-review` | A fresh agent reviews the work before you see it |
| `pr-text` | An agent writes the PR title and description |
| `open-pr` | Opens the draft PR |
| `ci` | Pushes the branch and waits for green checks |
| Self-review | You read the draft in hunk and talk it through with an agent |
| Peer review | Other people review the PR |
| Verdict | The last line of an agent's report, such as `READY` or `BLOCKED`. Workshop reads it to pick the next step |
| Brief | The five lines an agent writes to ask you: what, why, background, bottom line and ask |
| Departure | A place the builder left the task list or a standard, with its reason |

## Detail

Where workshop records what happened.

| Term | Means |
|---|---|
| Run folder | `~/.local/state/workshop/runs/<repo>--<key>/`. It holds the briefs, reports and notes of a run. See [Run files](run-files.md) |
| Event | One line in `events.jsonl` that records something workshop did or saw, such as `claimed`, `parked` or `landed`. See [Events](events.md) |
| Handover | The summary of a run's work and what to check, given to you at its end |
| Worktree | The linked checkout a run works in |
| Hunk | The diff viewer where you review a change with the agent's notes |
