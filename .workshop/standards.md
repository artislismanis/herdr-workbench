# Standards

A pack holds about 15 rules at most: past that, nobody checks each one. A repo's own file takes this one's place.

- `S1` Changed behaviour has a test that fails without the change. When: the change alters what the code does. Why: an untested change breaks unnoticed. Check: each changed behaviour has a test, and that test would fail on the old code.
- `S2` Errors are handled or raised, never swallowed. When: the change adds or edits code that can fail, or handles a failure. Why: a swallowed error turns a fault into a wrong answer. Check: no new bare or catch-all `except`, or the like in another language, that carries on.
- `S3` No new copy of logic an existing helper already does. When: the change adds a function or a block of logic. Why: copies drift apart, and a fix reaches only one. Check: search for a helper that does the job before accepting new code for it.
- `S4` A change to what a work item goes through also updates the docs. When: the diff adds, removes or reorders a step in `plugins/workshop/pipelines/*.toml` or `plugins/workshop/steps.toml`, changes a step's verdicts or `then` routes, adds a stop, gate or hold, or changes what reaches the person, such as a board status, key or handover list. Why: the overview is what people read first, and it drifted when only the reference was updated. Check: a stop, gate or hold is on the page of its feature. Any other such change is in `docs/reference/workflow.md`, such as a stage of "The path of a work item".
