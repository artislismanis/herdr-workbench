# Leftovers

Once an hour, the tick removes the worktree of each run whose ticket is closed. The event log has a line for each one that goes, with its path. Where a check keeps one, `workshop status` has a `kept` line with the reason.

## Worktrees of closed tickets

The branch stays, and so do the scratchpads of the agents. The panes of the run close. The workspace stays where another pane is in it.

`workshop retry`, `pass`, `rethink`, `review` and `apply-edit` make the worktree again first. At a `ci` step, `answer` and `approve` do too. Where that fails, the command changes nothing and says why.

Other commands that set a run going make the worktree again too. They do that before a step needs the folder, or the run ends. If that fails, the run stops and gives the reason.

A drop makes the worktree again too, to check it for work. If it holds none, the worktree and the branch both go. If workshop can't make the worktree, the run ends and the branch stays.

Any command that sets a run going again drops it once its ticket is closed. The same check then applies.

To make a worktree for a drop, workshop runs `wt switch` with `--no-hooks`. A setup hook can run a script an agent wrote, such as `postinstall`. If that worktree stays, it has no packages installed.

Once the hourly look has taken a worktree, workshop reads the commits of the run from its branch. The run then [holds the same files](../../../../docs/reference/commands.md#json-output) as before.

A run at work keeps its worktree. So does one that shares it with another run, or a finished one whose PR hasn't landed. The rest keep theirs for any of these:

- The tree has edits, or files of the base that the proof left.
- It is off the branch of the run.
- The PR is still open.
- It holds [work `git status` can't see](../../../../docs/reference/workflow.md#answering), or a commit found nowhere else.
- A process of yours runs in it, or one anywhere hides its folder. `ssh-agent` does that, and keeps every worktree while it runs.

The shell of the pane and its idle agent don't keep a worktree. What they started does. The `systemd` manager of your login is let off too. It hides its folder on every machine.

A check that fails to run keeps the worktree too.

Markdown tickets and those of a `command` source always read as open. Their worktrees can go only at a merge or a drop.

## Which commits are safe

A commit is safe on a local branch, on a branch of `origin` or in the PR of the run. The reflog of the branch checked out counts too, as it outlasts the folder. There, a commit you amended or reset away is safe until git expires it.
