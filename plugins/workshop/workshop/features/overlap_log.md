## Overlap log

Workshop logs when two live builds of one repo change the same code. Use the log to judge if a warning would reach you before a PR opens. Logging sends no message.

A live build delivers a work item. It has a worktree and no PR. A stopped build counts, unlike a dropped or finished one.

Each tick compares the changes in every live build: commits, open edits and new files. It splits them into parts, as the [plan check](plan_check.md) does.

The first time a pair shares a part, workshop logs an `overlap_found` event. The event names both runs and the step of each. It lists the parts shared at that first sighting.

A restarted work item is a new build, so its pairs can log again.

## Whose changes count

A build changed a part if its version differs at all its starting points. This keeps the work of others out of the log.

Each build starts where its branch left its base. A stack layer also starts where it left each base lower down. One more is the commit of the PR below that it last moved onto. That one counts while the branch contains it.

## What counts as shared

A part is shared where it would make one run wait for the other. That wait is the [file hold](../../../../docs/reference/commands.md#json-output). A bare path covers each part of its file. Two builds that only add new members to one class share nothing.

These are left out:

- Two layers of one stack.
- Paths on `never_holds`.
- A Python file that does not parse. A later tick counts it once it parses.

## Figures in `workshop stats`

`workshop stats` counts the overlaps and lists each one. For each, it says how long the sighting came before the first PR. That PR is the first from either build.

An overlap with no PR says `no PR yet`. `--json` has the same figures under `overlaps`.

## What it misses

- A build that edits and opens its PR between two ticks.
- A worktree git cannot read, or one off its branch. A `check_failed` event says why.
- A build with a merge still open. Workshop counts it after the merge commit.

## Where it counts too much

A change outside any named part gives the bare path. The log can then show an overlap where you see none.
