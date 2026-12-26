# The check of pre-existing findings

`ai-review` and `security` can call a fault `pre-existing`. It was there before the change, and sends nothing back. Workshop checks that label as the review ends. It leaves every other kind alone. It never runs on a review of someone's PR.

## The first rule that fits decides

| Rule | What happens |
|---|---|
| It is a security fault and the repo is public | It becomes `blocking`. No test runs and no work item is filed |
| Its `Breaks:` line names something, or is missing | It becomes `blocking`. No test runs |
| It has a work item from an earlier check | It keeps its label and that work item |
| Its test passes where the branch began and fails on the branch | It becomes `blocking` |
| Its test fails on both sides for the reason in the finding | It gets [a work item](#the-work-item-for-an-old-fault) and keeps its label |
| None of these | [`git blame`](#three-answers-old-touched-or-unchecked) decides |

Each finding of `security` is a security fault. A finding of `ai-review` is one if its summary starts with `Security:`. A repo that won't say if it is public counts as public.

A prompt of your own may not ask for the `Breaks:` line. Its findings then get the first rule and `git blame` alone.

## The Breaks line of a finding

The reviewer gives each `pre-existing` finding one line. It names the requirement of the work item or the part of the plan that the fault keeps from working. `Breaks: none` says there is none.

Case, bold, a list mark and a last full stop don't matter. A finding with two such lines blocks. So does one with an empty line or none. A line in a code block doesn't count.

## Two runs of the test, one a side

A repo with a `test` command and a `qa` step gets this. The reviewer writes a new test file for the finding, as [for a `blocking` one](../../../../docs/reference/pipelines.md#tests-for-blocking-findings). A test from `security` goes under `finding-tests/security/` in the folder of the run.

Workshop puts the files from where the branch left its base into the worktree. It adds the test and runs it. Then it does the same with the files of the branch. Each run has the time limit of a `proof` run. The files of the branch go back after each run and at any stop. No agent works in between.

`git blame` decides where the test shows nothing:

- The file of the test is missing, leads out of the repo or is there already
- The test can't run where the branch began. It ran out of time, or the code it calls isn't there
- The test passes on the branch
- A judge doesn't say both runs failed for the reason in the finding

A test that runs out of time on the branch counts as a failure there. The report says why a test did not decide.

## What stops a run of the test

A commit by the reviewer keeps the test from starting. In a checkout workshop did not make, an edit to a file already there does too. A file that appears during the review does not. In such a checkout, that file still stops the review at its end. In a checkout workshop made, it removes such a file first. It starts no test where that fails. If the run stops during the test, the reason also says whether the reviewer changed files. It can't say so while files of the base are still in place.

Workshop removes and logs a file the test wrote, unless git ignores it. In a checkout workshop did not make, that file stops the run. A commit by the test stops it too.

If workshop can't put the files of the branch back, the run stops. When you retry, workshop tries again. It leaves new files alone, as one can be yours. Before you retry, remove any file the test wrote.

A note while a test runs stops the test. The review then starts again with your note.

## The work item for an old fault

Workshop files the work item before the run goes on. A model writes the title, the fix, the size and the risk. The work item also holds the finding, its place and the whole test. Its done line is that the test passes. On GitHub it gets the `bug` label. It never gets the label that queues it.

Where an open work item holds the same fault, workshop links that one instead. Each work item has a mark in its text. If workshop is cut off after filing, it finds the work item by that mark.

These make the finding `blocking`, and `check_failed` says why:

- The repo is public, and the finding or its test holds a secret, a home folder path or an email address
- Workshop can't file with the tracker or read its open work items
- The text the model wrote for the work item can't be used
- The run is on a PR, and workshop can't trace it to a single delivery run

Workshop tries once a round. The PR text lists each work item under `## Old faults`. The handover gives it beside the finding. After the merge, that finding gets no follow-up work item.

In a public repo, the PR text leaves out the title of a linked work item. The tracker can be private. A GitHub issue keeps its title.

Workshop looks for the fault in all open work items, claimed ones too. A `command` source stops listing a work item once a run claims it. Workshop keeps its own copy, and finds the work item there until it closes it.

## Which lines git blame checks

Workshop reads the lines from the heading of the finding, as in `### F1 (a.py:3-9) pre-existing: one line`. Where the heading gives none, it takes them from the text of the finding. A path with a space needs backticks there.

A finding can give the end of a path, such as `a.py` for `pkg/a.py`. Workshop takes it where one file in the worktree matches.

It compares those lines with the commit where the branch left its base. A fix on an open PR uses the PR branch on `origin`. There, a fault the PR added reads as `old`. Edits with no commit count too.

## A number workshop did not read makes the finding unchecked

Where the heading gives a place, workshop skips the text. Without one, it reads these forms alone in the text:

- `a.py:7`, `:7`, `line 7` or `lines 7-8`
- A list in one pair of backticks, as in `a.py:3, 7`
- A list after `a.py:3` or `:3` in plain text. A `.`, `;` or `)` must end it, or "and" with a place such as `b.py:4`
- A range, as in `:7` to `:9` or "lines 7 to 9"

Any other number there makes the finding `unchecked`, never `old`. In "a.py:7 to 9" the `9` can be a line. In "lines 7-8, 2 callers" the `2` is a count, and it never blocks.

`9th` and `L9` are numbers too. A decimal such as `2.5` is not. Nor are digits joined to other letters, as in `F1` or `30ms`.

Workshop leaves the `4` unread in "line 4 of 9" and "line 4 in `b.py`".

## Which file a line with no file belongs to

A line with no file belongs to the last file given with a line. If the same sentence names another file after that, it belongs to that one. After `a.py:3`, workshop reads `:7` as a line of `a.py`.

## Three answers: old, touched or unchecked

| Lines | What happens |
|---|---|
| all unchanged since that commit, `old` | The finding keeps its label. After the merge it gets [a follow-up work item](../../../../docs/reference/operator.md#follow-up-work-items) |
| one or more changed since, `touched` | The finding becomes `blocking`. Its text names the first changed line of each place |
| not checked, `unchecked` | The finding keeps its label, and gets a follow-up work item as an `old` finding does. The handover says workshop could not check it |

One changed line is enough to block, even where workshop can't check another. Lines in a new file are `touched`. Moved lines can be too. Renaming a whole file leaves its lines `old`.

Workshop can't check these:

- A finding that gives no line
- A file or line that isn't there, or a link that loops
- The end of a path that fits more than one file
- A path that leads out of the worktree
- A place in the heading in a form it can't read
- A text with [a number it did not read](#a-number-workshop-did-not-read-makes-the-finding-unchecked)
- A `git blame` that fails or takes over 10 seconds, which also logs `check_failed`

## A finding that becomes blocking

Next `sonnet` checks it against the code, as for any new `blocking` finding. It can drop it. A [light review](trial.md) keeps it `blocking` without [the three lines](blocking_lines.md).

A verdict of `PASS` is then wrong. Workshop asks the reviewer once to correct it and the notes file. If the verdict stays `PASS`, workshop writes `CHANGES_NEEDED` itself.

At `ai-review` it writes `NEEDS_YOU` instead where another finding is `needs you`. `security` has no such verdict. The finding stays `blocking` for the round, even where the reviewer writes `pre-existing` again.

The test of the finding goes to the builder. `qa` then holds the rework to it, for `security` as for `ai-review`.

Each round checks again. The `blamed` event has each finding id in one list. `old`, `touched` and `unchecked` are the answers of `git blame`. `by_test`, `by_line` and `by_public` name the rule that decided first.

## Why it reads git blame as bytes

`git blame` prints the word `boundary` on its own line for a commit older than the branch. It also prints the subject and author of each commit, and those can hold a carriage return.

Python turns a carriage return into a new line when it reads text. The author of a commit could then fake a `boundary` line. Their changed lines would read as `old` and never block.

## What it can't see

- A deleted line leaves nothing to blame. A fault from a deletion can keep the label.
- An old fault can sit on a line the branch changed for another reason. With no test that shows it on both sides, it blocks. The builder can dispute it.
