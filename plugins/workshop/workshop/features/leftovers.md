# Leftovers

Once an hour, the tick removes the worktree of each run whose ticket is closed. The event log has a line for each one that goes, with its path. Where a check keeps one, `workshop status` has a `kept` line with the reason.

## Worktrees of closed tickets

The branch stays. For a stopped run, `workshop retry` makes the worktree again.

A run at work keeps its worktree. So does one that shares it with another run, or a finished one whose PR hasn't landed. The rest keep theirs for any of these:

- The tree has edits, or files of the base that the proof left.
- It is off the branch of the run.
- The PR is still open.
- It holds [work `git status` can't see](../../../../docs/reference/workflow.md#answering), or a commit found nowhere else.
- A process of yours runs in it. The shell of the pane and its idle agent don't count. What they started does.

A check that fails to run keeps it too.

Markdown tickets and those of a `command` source always read as open. Their worktrees can go only at a merge or a drop.

## Which commits are safe

A commit is safe on a local branch, on a branch of `origin` or in the PR of the run. The reflog of the branch checked out counts too, as it outlasts the folder.
