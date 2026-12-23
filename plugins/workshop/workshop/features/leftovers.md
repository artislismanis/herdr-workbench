# Leftovers

Once an hour, the tick looks for runs whose ticket is closed. Where nothing keeps the worktree, it removes the worktree and ends the run if it was stopped. The event log has a line for each worktree that goes, with its path. Where a check keeps one, `workshop status` has a `kept` line with the reason.

## Runs with a closed ticket

A run that is stopped or waits for you ends as a drop does, unless something keeps its worktree. The log gives `The ticket was closed.` as the reason. A finished run that kept its worktree can lose it too.

The branch stays, and so do the scratchpads of the agents. While the branch has commits that aren't merged, `workshop status` has a line for it. The panes of the run close. The workspace stays where another pane is in it.

## Starting again

`workshop retry` on a run that ended this way changes nothing. Open the ticket again and run `workshop start <repo> <key> --restart`. A review, reply, fix or prepare run starts again with its own command.

The new run carries on from the commits on the branch. With no commits of its own, the branch is made afresh from the base. A branch made on top of another PR holds the commits of that PR too. Where it also has commits of its own, a restart anywhere else stops. That goes for the base and for a different PR. Rename the branch to keep its commits, or delete it. Then start again.

## What keeps a worktree

The tick leaves a run at work alone, and a worktree that two runs share. A finished run keeps its worktree until its PR merges or closes. A merge closes the ticket too. A run stopped after its merge stays stopped, as it can still have release steps to do.

Any other stopped or finished run keeps its worktree for one of these:

- The worktree has edits, or files from the base that the `proof` step left.
- It has another branch checked out, or none.
- The PR is still open. Or it has merged, and the run has yet to follow it through.
- It holds [work `git status` can't see](../../../../docs/reference/workflow.md#answering), or a commit found nowhere else.
- A process of yours runs in it. One of yours that hides its folder counts wherever it runs. `ssh-agent` does that, and keeps every worktree while it runs.

The shell of the pane and its idle agent don't count. What they started does. The `systemd` manager of your login doesn't count either, as it hides its folder on every machine.

A check that can't run keeps the worktree. The same goes where `wt` refuses to remove it. In both cases a stopped run doesn't end. Workshop reads the ticket again right before it ends a run. If you have opened it again, the run stays.

Markdown tickets and those of a `command` source always read as open. Their worktrees can go when the PR merges or closes, or at a drop.

## Which commits are safe

The worktree can go if each commit is kept somewhere else. A local branch or a branch on `origin` will do. So will the PR of the run. Git also logs each commit of the branch checked out, in its reflog. That log outlasts the worktree. A commit you amended away stays in it until git clears it out.
