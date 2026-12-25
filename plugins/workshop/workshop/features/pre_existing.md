# The check of pre-existing findings

`ai-review` and `security` can call a fault `pre-existing`. It was there before the change, and sends nothing back. Workshop checks that label with `git blame` as the review ends. The check makes no model call. It leaves every other kind alone. It never runs on a review of someone's PR.

## Which lines it checks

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
| all unchanged since that commit, `old` | The finding keeps its label. After the merge it gets [a draft work item](../../../../docs/reference/lead-agent.md#follow-up-work-items) |
| one or more changed since, `touched` | The finding becomes `blocking`. Its text names the first changed line of each place |
| not checked, `unchecked` | The finding keeps its label, and gets a draft as an `old` one does. The handover says workshop could not check it |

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

Each round checks again. The `blamed` event lists the finding ids as `old`, `touched` or `unchecked`.

## Why it reads git blame as bytes

`git blame` prints the word `boundary` on its own line for a commit older than the branch. It also prints the subject and author of each commit, and those can hold a carriage return.

Python turns a carriage return into a new line when it reads text. The author of a commit could then fake a `boundary` line. Their changed lines would read as `old` and never block.

## What it can't see

- A deleted line leaves nothing to blame. A fault from a deletion can keep the label.
- An old fault can sit on a line the branch changed for another reason. It blocks, and the builder can dispute it.
