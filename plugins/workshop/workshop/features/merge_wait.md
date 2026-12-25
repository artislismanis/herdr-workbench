# The wait after a PR leaves draft

Some checks start only when a PR leaves draft. `workshop merge-wait <url> <since>` finishes a merge that waits for them. You never need to type it. `M`, `workshop merge` and `merge-listed` start it as a process of its own. You can close the board or run another command straight away.

It waits 90 seconds without the lock. It then takes its turn at the lock and looks at the merge once. See "Drafts" in [Deploy](../../../../docs/how-to/deploy.md#deploy) for what it does with the PR.

It does nothing where you cancelled the merge or gave a new go. `<since>` is the time of the go it belongs to. Where GitHub doesn't answer, it leaves the merge to the tick.

Workshop saves the merge in `merging.json` before the PR leaves draft. If the process dies, the next tick finds the merge there. The tick also takes over where workshop itself is updated during the wait. The tick needs its timer on: see `workshop schedule`.

A run agent can't start this command.
