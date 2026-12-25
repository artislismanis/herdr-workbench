# Explanation

* [A code map for the agents](code-map.md) - Research on whether agents should be handed a generated code map, from recorded runs and a paid trial.
* [Memory across runs and repos](memory.md) - Research on what a run should remember across runs and repos, from recorded runs and a small trial.
* [Design: building a large work item's parts in parallel](parallel-parts.md) - The aim is throughput: build a large work item's independent, file-disjoint parts at once, each in its own worktree, and still land them as small PRs in dependency order.
* [A reading list and a code search tool: a trial](reading-list.md) - A paid trial of two ways to cut what agents read on a work item, replayed on three finished work items.
* [Peak context against findings, qa failures and rounds](peak-context.md) - The data does not support handing over to a fresh agent past a set share, so file no follow-up work item yet.
* [Keeping big tool output out of context: a trial](tool-output.md) - Over 17 runs an arm, `build` cost about 5% less a run with the hook, under the 10% bar set before the runs.
* [Design: keeping a split design or stack aligned as its pieces land](workstreams.md) - A workstream is one design and the PR-sized work items or stack layers that build it.
