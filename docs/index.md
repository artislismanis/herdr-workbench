---
okf_version: "0.3"
title: "herdr-workbench docs"
description: "Reference pages and design and research notes for the herdr workbench and its workshop plugin."
license: MIT
---

# Explanation

* [A code map for the agents](explanation/code-map.md) - Research on whether agents should be handed a generated code map, from recorded runs and a paid trial.
* [Memory across runs and repos](explanation/memory.md) - Research on what a run should remember across runs and repos, from recorded runs and a small trial.
* [Design: building a large ticket's parts in parallel](explanation/parallel-parts.md) - The aim is throughput: build a large ticket's independent, file-disjoint parts at once, each in its own worktree, and still land them as small PRs in dependency order.
* [Peak context against findings, qa failures and rounds](explanation/peak-context.md) - The data does not support handing over to a fresh agent past a set share, so file no follow-up ticket yet.
* [Keeping big tool output out of context: a trial](explanation/tool-output.md) - Over 17 runs an arm, `implement` cost about 5% less a run with the hook, under the 10% bar set before the runs.
* [Design: keeping a split design or stack aligned as its pieces land](explanation/workstreams.md) - A workstream is one design and the PR-sized tickets or stack layers that build it.

# Reference

* [Events](reference/events.md) - Each event workshop logs to events.jsonl, with what it means, when it's logged and what it holds.
* [Field stats](reference/field-stats.md) - `workshop stats --share` writes the file this page explains, so numbers from a work instance can come here, where the trials cite them.
* [Skill evals](reference/skill-evals.md) - `.github/workflows/skill-evals.yml` runs the cases of `claude/skills/operate-workshop` and `claude/skills/workshop-config`, once each.
* [Workflow](reference/workflow.md) - How work is meant to move through workshop, from an idea to production and back to the next idea, and what you do at each point.
