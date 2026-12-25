---
type: Reference
title: "Terms"
description: "The terms workshop uses, and what each means."
tags: ["terms"]
status: draft
---
## Terms

Anyone who rewrites these docs keeps each term here as written.

| Term | Means |
|---|---|
| Pipeline | The ordered steps a run follows, in a TOML file |
| Stage | A group of steps, such as Build, and nothing else |
| Step | One piece of work in a pipeline, by an agent, a person or workshop |
| Round | One attempt at a step. A failed review sends the work round again |
| Status | One word per row. Waiting on you, what you do: `held`, `fix`, `check`, `merge`, `respond` or `review`. Otherwise `working` with an agent, `waiting` on people, or how it ended: `merged`, `closed`, `dropped` or `done` |
| Column | How far a work item on the Backlog has got: `new`, `planned`, `designed` or `queued`. Each is a section of the list, and `queued` has the heading `Next, in order` |
| Move | What workshop does to the work item as a run goes on: `working`, `blocked`, `review`, `approved` or `merged` |
| Your review | You reading the change in hunk, before anyone else sees it |
| Peer review | Other people reviewing the PR |
| QA | The `qa` step: the repo's own tests, run as a command |
| AI review | The `ai-review` step: a fresh agent checks the work before you see it. Only a blocking finding sends it back, and a call only you can make stops the run |
| Second AI review | A fresh agent reads the draft PR after the run ends. The cell turns it on |
| Second check | A fresh agent reads one commit and says `safe` or `not safe`. The repo turns it on for risky work |
| Work item | One piece of work, such as a GitHub issue or a Markdown file |
| Size | How big a work item is: S, M or L |
| Risk | How much can go wrong with a work item: low, medium or high |
| Cell | The settings for one size and risk, such as `M-low`: steps, models, rounds and budget |
| Run | One trip through a pipeline, for a work item, a PR or a sweep |
| Slot | Room for one run at work. `max_active` sets the number |
| Tick | One pass by workshop over all its work. It moves runs on and starts new ones |
| Sweep | A scheduled look at a repo that proposes upkeep, such as new work items |
| Talk | A chat with an agent about what to build or how a stopped run goes on |
| Gate | A step where the run waits for your go |
| Go | Your yes to what workshop asks or proposes |
| Hold | You put a run aside while you decide. Workshop won't retry or merge it |
| Snoozed | You hide a row from Needs you for a while. Workshop still acts on its run |
| Quarantined | A work item that won't start, as its runs kept failing |
| Card | A question for you on the board, with the options to pick from |
| Verdict | The word a step ends on, such as `PASS` or `CHANGES_NEEDED` |
| Finding | One fault a review lists: `blocking`, `needs you`, `note` or `pre-existing` |
| Override | You take a failed step as good enough, and the run moves on |
| Handover | What you get with a finished draft: what changed, and what to check before you approve |
| Standing decision | An answer of yours that settles later questions like it. Your own `workflow.md` file holds it |
| Principal | The chat beside the board, about every run |
| Operator | The agent that looks first at most stopped runs. It can answer from your standing decisions |
| Lead | The chat for one workstream |
| Workstream | One design, and the work items or stack layers that build it |
