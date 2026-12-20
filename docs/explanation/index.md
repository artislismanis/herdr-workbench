# Explanation

* [A code map for the agents](code-map.md) - Research on whether agents should be handed a generated code map, from recorded runs and a paid trial.
* [Memory across runs and repos](memory.md) - Research on what a run should remember across runs and repos, from recorded runs and a small trial.
* [Design: building a large ticket's parts in parallel](parallel-parts.md) - The aim is throughput: build a large ticket's independent, file-disjoint parts at once, each in its own worktree, and still land them as small PRs in dependency order.
* [Peak context against findings, qa failures and rounds](peak-context.md) - The data does not support handing over to a fresh agent past a set share, so file no follow-up ticket yet.
* [Keeping big tool output out of context: a trial](tool-output.md) - Over 17 runs an arm, `implement` cost about 5% less a run with the hook, under the 10% bar set before the runs.
* [Design: keeping a split design or stack aligned as its pieces land](workstreams.md) - A workstream is one design and the PR-sized tickets or stack layers that build it.
* [Voice: how the docs of this repo read](voice.md) - What is particular to the docs of this repo, with before and after pairs from its own pages, and how to check a page.
