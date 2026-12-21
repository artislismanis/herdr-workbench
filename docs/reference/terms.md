---
type: Reference
title: "Terms"
description: "The terms workshop uses, and what each means."
tags: ["terms"]
status: draft
---
## Terms

| Term | Means |
|---|---|
| Pipeline | The ordered steps a run follows, in a TOML file |
| Stage | A group of steps, such as Build, and nothing else |
| Step | One piece of work in a pipeline, by an agent, a person or workshop |
| Round | One attempt at a step. A failed review sends the work round again |
| Status | One word per row. Waiting on you, what you do: `held`, `check`, `merge`, `respond` or `review`. A `held` run gives a word for why, such as `asks`, `gate`, `talk` or `failed`, from [the list](workflow.md#why-a-run-is-held). Otherwise `working` with an agent, `waiting` on people, or how it ended: `merged`, `closed`, `dropped` or `done` |
| Column | Where a ticket sits on Backlog: New, Planned, Designed or Queued |
| Move | What workshop does to the ticket as a run goes on: `working`, `blocked`, `review`, `approved` or `merged` |
| Self-review | You reading the change in hunk, before anyone else sees it |
| Peer review | Other people reviewing the PR |
| QA | The `qa` step: the repo's own tests, run as a command |
| AI review | The `ai-review` step: a fresh agent checks the work before you see it. Only a blocking finding sends it back, and a call only you can make stops the run |
