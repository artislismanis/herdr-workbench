---
okf_version: "0.3"
title: "herdr-workshop docs"
description: "Reference pages and design and research notes for the herdr workbench and its workshop plugin."
license: MIT
---

# Explanation

* [A code map for the agents](explanation/code-map.md) - Research on whether agents should be handed a generated code map, from recorded runs and a paid trial.
* [Memory across runs and repos](explanation/memory.md) - Research on what a run should remember across runs and repos, from recorded runs and a small trial.
* [Design: building a large work item's parts in parallel](explanation/parallel-parts.md) - The aim is throughput: build a large work item's independent, file-disjoint parts at once, each in its own worktree, and still land them as small PRs in dependency order.
* [A reading list and a code search tool: a trial](explanation/reading-list.md) - A paid trial of two ways to cut what agents read on a work item, replayed on three finished work items.
* [Peak context against findings, qa failures and rounds](explanation/peak-context.md) - The data does not support handing over to a fresh agent past a set share, so file no follow-up work item yet.
* [Keeping big tool output out of context: a trial](explanation/tool-output.md) - Over 17 runs an arm, `build` cost about 5% less a run with the hook, under the 10% bar set before the runs.
* [Design: keeping a split design or stack aligned as its pieces land](explanation/workstreams.md) - A workstream is one design and the PR-sized work items or stack layers that build it.

# How-to guides

* [Change a pipeline](how-to/change-a-pipeline.md) - Add your own pipelines and step files, change a pipeline, and change how a step works.
* [Connect chat](how-to/connect-chat.md) - `[chat]` connects Slack, or any chat with an MCP server, through a `claude -p` call that may use only the tools you name.
* [Deploy](how-to/deploy.md) - A branch is an environment: a merge to `main` or `master` is prod, and to `dev` or `preprod` is preprod.
* [Review a PR](how-to/review-a-pr.md) - Review a PR with the reviewer's notes in hunk, answer comments on your PR, and fix its CI.
* [Run an experiment](how-to/run-an-experiment.md) - Say what a change to workshop should improve, then test it.
* [Run on a schedule](how-to/run-on-a-schedule.md) - Run workshop on a timer, and what its maintenance sweeps do.
* [Send work back](how-to/send-work-back.md) - Send a run back to an earlier step, conclude a stopped run, and deal with a work item that keeps failing.
* [Set up Windows for herdr](how-to/windows-and-wsl.md) - Open links and show toasts on Windows, keep the distro running, and fix the active tab in Windows Terminal.
* [Write a qa command](how-to/write-a-qa-command.md) - Write the command a repo's qa step runs.

# Reference

* [Board](reference/board.md) - `prefix+shift+b` opens the board in a `workshop` workspace at the top of the list, and opening it costs no tokens or API calls.
* [Commands](reference/commands.md) - Notes on the `workshop` commands, and the JSON the status commands print.
* [Cost and trust](reference/cost-and-trust.md) - What a run costs, the shadow verdict, auto-approve eligibility and the scorers.
* [Events](reference/events.md) - Where to read what each event in events.jsonl means and holds.
* [Feature pages](../plugins/workshop/workshop/features/) - One page beside each feature's file.
* [Field stats](reference/field-stats.md) - `workshop stats --share` writes the file this page explains, so numbers from a work instance can come here, where the trials cite them.
* [Glossary and ADRs](reference/glossary-and-adrs.md) - A repo can keep what its design talks settle in two reviewed files: `docs/GLOSSARY.md` for terms, and short architecture decision records (ADRs) in `docs/adr/`.
* [Install](reference/install.md) - The tools workshop needs, help with a failed step, and the flags, files and keys of `./install.sh`.
* [The Operator](reference/lead-agent.md) - The Operator, what it keeps and proposes, reconcile on merge, follow-up work items, and talking to it.
* [Pipelines](reference/pipelines.md) - The pipelines, their steps and what each step hands on.
* [Run files](reference/run-files.md) - The `work-item.md`, reports and notes of each run live in `~/.local/state/workshop/runs/<repo>--<key>/`, not in the repo, so they outlive the worktree.
* [Safety](reference/safety.md) - What workshop checks, what an agent is kept from, the token that can't act as you, and the limits.
* [Skill evals](reference/skill-evals.md) - `.github/workflows/skill-evals.yml` runs the cases of `claude/skills/operate-workshop` and `claude/skills/workshop-config`, three times each.
* [Terms](reference/terms.md) - The terms workshop uses, and what each means.
* [Work items](reference/work-items.md) - Where work items come from, the backlog, drafts and PRs.
* [Workflow](reference/workflow.md) - How work is meant to move through workshop, from an idea to production and back to the next idea, and what you do at each point.
