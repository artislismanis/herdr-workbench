# Leftovers

Once an hour, the tick clears what agents left behind. It looks for runs whose work item is closed. It also checks each test copy that agents made. The event log has a line for each folder that goes, with its path. Where a check keeps one, `workshop status` has a `kept` line with the reason.

## Runs with a closed work item

Where nothing keeps the worktree, the tick removes it. A run that is stopped or waits for you also ends, as a drop does. The log gives `The work item was closed.` as the reason. A finished run that kept its worktree can lose it too.

The branch stays, and so do the scratchpads of the agents. While the branch has commits that aren't merged, `workshop status` has a line for it. The panes of the run close. The workspace stays where another pane is in it.

## Starting again

`workshop retry` on a run that ended this way changes nothing. Open the work item again and run `workshop start <repo> <key> --restart`. A review, reply, fix or prepare run starts again with its own command.

The new run carries on from the commits on the branch. With no commits of its own, the branch is made afresh from the base. A branch made on top of another PR holds the commits of that PR too.

A restart stops where the PR below changes and the branch has its own commits. That means adding a PR below, swapping it or taking it away. Rename the branch to keep those commits or delete it, then start again.

## What keeps a worktree

The tick leaves a run at work alone, and a worktree that two runs share. A finished run keeps its worktree until its PR merges or closes. A merge closes the work item too. A run stopped after its merge stays stopped, as it can still have release steps to do.

Any other stopped or finished run keeps its worktree for one of these:

- The worktree has edits, or files from the base that the `proof` step left.
- It has another branch checked out, or none.
- The PR is still open. Or it has merged, and the run has yet to follow it through.
- It holds [work `git status` can't see](../../../../docs/reference/workflow.md#answering), or a commit found nowhere else.
- A process of yours runs in it. One of yours that hides its folder counts wherever it runs. `ssh-agent` does that, and keeps every worktree while it runs.

The shell of the pane and its idle agent don't count. What they started does. The `systemd` manager of your login doesn't count either, as it hides its folder on every machine.

A check that can't run keeps the worktree, as does a refusal from `wt`. Workshop reads the work item again right before it ends a run. If you have opened it again, the run stays.

Markdown work items and those of a `command` source always read as open. Their worktrees can go when the PR merges or closes, or at a drop.

## Which commits are safe

The worktree can go if each commit is kept somewhere else. A local branch or a branch on `origin` will do. So will the PR of the run. Git also logs each commit of the branch checked out, in its reflog. That log outlasts the worktree. A commit you amended away stays in it until git clears it out.

## Test copies

An agent makes a test copy to try a merge or another commit:

```bash
workshop test-copy <repo>/<key> <commit> <your name>
```

The command makes a worktree at that commit and prints the folder. The worktree is on no branch. Only a Claude session can run the command. The copy goes in `~/.herdr/worktrees/test-copies`. A JSON file beside it has the name of the agent, its session, the repo and the work item.

The tick removes the copy and its file once the agent has ended. The work item must be closed too, or its work merged. For a run on a pull request, that means the pull request. A test merge with no commit goes with the copy. Save what you want to keep outside the copy.

The tick clears no copy you add by hand, such as one in a scratchpad.

## What keeps a test copy

The `kept` line comes after the next hourly look, and drops once the folder has gone. Any of these keeps a folder:

- The agent is at work, or workshop can't tell whether it has ended.
- The work hasn't merged, and the work item is open or workshop can't read it.
- The file beside it is missing, can't be read, lacks a field or names another repo. With no file, workshop takes it that a person made the folder.
- It has a commit found nowhere else, another repo inside, or edits or new files with no test merge.
- A process runs in it, something is mounted there or a check fails.

A commit counts even if `HEAD` has moved off it. Commits in the pull request of the work item are safe. If a branch is rebased after you make a copy of it, the old commits count as found nowhere else. Remove such a copy yourself with `git worktree remove --force <folder>`.

These two keep a copy even with a test merge:

- An edit to a file marked `assume-unchanged` or `skip-worktree`. The mark alone keeps nothing.
- A file in a submodule folder that was never checked out. Empty folders keep nothing.

A test merge needs an index that differs from `HEAD`. After `git reset -- .` the two match, though `MERGE_HEAD` stays. Your edits and the files from the merge then keep the copy.

Workshop looks at the files last, right before it removes the copy.

## Losses that no check stops

These go with a test copy:

- Files that git ignores, such as an `.env` you changed.
- Most edits and new files in a copy with a test merge, even from before it.
- Edits after you reset only part of a merge. Staging a file after `git reset -- .` has the same effect.
- A bare repo, which has no `.git` folder. It goes where git ignores it, or with a test merge.
- A file or a commit made while the last checks run.

## How workshop knows an agent has ended

A session has ended once its process has gone. A helper shares the session of the agent that started it, so workshop looks for the transcript where `test-copy` said it made the folder. The helper has ended once its answer, or a notice of its end or stop, comes after the last line there.

Where a script keeps both output streams of `test-copy` to itself, workshop can't find the helper. That copy stays while the session runs.

With no transcript of the session at all, the copy stays. Claude Code deletes old transcripts, and the work item can outlast them. Remove such a copy yourself.

The name an agent gives goes into the `kept` line with its control characters, such as escape codes.
