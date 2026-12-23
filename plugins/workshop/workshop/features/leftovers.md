# Leftovers

Once an hour, the tick clears what agents left behind. It looks for runs whose ticket is closed. It also checks each test copy that agents made. The event log has a line for each folder that goes, with its path. Where a check keeps one, `workshop status` has a `kept` line with the reason.

## Runs with a closed ticket

Where nothing keeps the worktree, the tick removes it. A run that is stopped or waits for you also ends, as a drop does. The log gives `The ticket was closed.` as the reason. A finished run that kept its worktree can lose it too.

The branch stays, and so do the scratchpads of the agents. While the branch has commits that aren't merged, `workshop status` has a line for it. The panes of the run close. The workspace stays where another pane is in it.

## Starting again

`workshop retry` on a run that ended this way changes nothing. Open the ticket again and run `workshop start <repo> <key> --restart`. A review, reply, fix or prepare run starts again with its own command.

The new run carries on from the commits on the branch. With no commits of its own, the branch is made afresh from the base. A branch made on top of another PR holds the commits of that PR too.

A restart stops where the PR below changes and the branch has its own commits. That means adding a PR below, swapping it or taking it away. Rename the branch to keep those commits or delete it, then start again.

## What keeps a worktree

The tick leaves a run at work alone, and a worktree that two runs share. A finished run keeps its worktree until its PR merges or closes. A merge closes the ticket too. A run stopped after its merge stays stopped, as it can still have release steps to do.

Any other stopped or finished run keeps its worktree for one of these:

- The worktree has edits, or files from the base that the `proof` step left.
- It has another branch checked out, or none.
- The PR is still open. Or it has merged, and the run has yet to follow it through.
- It holds [work `git status` can't see](../../../../docs/reference/workflow.md#answering), or a commit found nowhere else.
- A process of yours runs in it. One of yours that hides its folder counts wherever it runs. `ssh-agent` does that, and keeps every worktree while it runs.

The shell of the pane and its idle agent don't count. What they started does. The `systemd` manager of your login doesn't count either, as it hides its folder on every machine.

A check that can't run keeps the worktree, as does a refusal from `wt`. Workshop reads the ticket again right before it ends a run. If you have opened it again, the run stays.

Markdown tickets and those of a `command` source always read as open. Their worktrees can go when the PR merges or closes, or at a drop.

## Which commits are safe

The worktree can go if each commit is kept somewhere else. A local branch or a branch on `origin` will do. So will the PR of the run. Git also logs each commit of the branch checked out, in its reflog. That log outlasts the worktree. A commit you amended away stays in it until git clears it out.

## Test copies

An agent makes a test copy to try a merge or another commit:

```bash
workshop test-copy <repo>/<key> <commit> <your name>
```

The command makes a worktree at that commit and prints the folder. The worktree is on no branch. Only a Claude session can run the command. The copy goes in `~/.herdr/worktrees/test-copies`. A JSON file beside it has the name of the agent, its session, the repo and the ticket.

The tick removes the copy and its file once the agent has ended. The ticket must be closed too, or its work merged. For a run on a pull request, that means the pull request. Edits you did not commit are lost with the copy, and so is a merge with no commit.

The tick clears no other folder. A copy you add by hand in a scratchpad stays.

## What keeps a test copy

The `kept` line comes after the next hourly look, and drops once the folder has gone. Any of these keeps a folder:

- The agent is at work, or workshop can't tell whether it has ended.
- The ticket is open, or workshop can't read it.
- The file beside it is missing, can't be read, lacks a field or names another repo. With no file, workshop takes it that a person made the folder.
- It has a commit found nowhere else, or another repo inside, such as a submodule.
- A process runs in it, or one of the checks fails.

A commit counts even if `HEAD` has moved off it. Commits in the pull request of the ticket are safe. If a branch is rebased after you make a copy of it, the old commits count as found nowhere else. Remove such a copy yourself with `git worktree remove --force <folder>`.

## How workshop knows an agent has ended

A session has ended once its process has gone. A helper shares the session of the agent that started it, so workshop looks for the transcript where `test-copy` printed the folder. The helper has ended once a notice of its end comes after the last line there.

Where a script keeps both output streams of `test-copy` to itself, workshop can't find the helper. That copy stays while the session runs.
