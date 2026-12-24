# The check of pre-existing findings

`ai-review` and `security` can call a fault `pre-existing`. It was there before the change, and sends nothing back. Workshop checks that label with `git blame` as the review ends. The check makes no model call. It leaves every other kind alone. It never runs on a review of someone's PR.

## Which lines it checks

Workshop reads the lines from the heading of the finding, as in `### F1 (a.py:3-9) pre-existing: one line`. Where the heading gives none, it reads each `path:line` in the text. A path with a space needs backticks there.

It compares them with the commit where the branch left its base. A fix on an open PR uses the PR branch on `origin`. There, a fault the PR added reads as `old`. Edits with no commit count too.

## Three answers: old, touched or unchecked

| Lines | What happens |
|---|---|
| all unchanged since that commit, `old` | The finding keeps its label. After the merge it gets [a draft ticket](../../../../docs/reference/lead-agent.md#follow-up-tickets) |
| one or more changed since, `touched` | The finding becomes `blocking`. Its text names the first changed line of each place |
| not checked, `unchecked` | The finding keeps its label, and gets a draft as an `old` one does. The handover says workshop could not check it |

One changed line is enough to block, even where workshop can't check another. Lines in a new file are `touched`. Moved lines can be too. Renaming a whole file leaves its lines `old`.

Workshop can't check these:

- A finding that gives no line
- A file or line that isn't there
- A path that leads out of the worktree
- A place in a form it can't read
- A `git blame` that fails or takes over 10 seconds, which also logs `check_failed`

## A finding that becomes blocking

Next `sonnet` checks it against the code, as for any new `blocking` finding. It can drop it. A [light review](trial.md) keeps it `blocking` without [the three lines](blocking_lines.md).

A verdict of `PASS` is then wrong. Workshop asks the reviewer once to correct it and the notes file. If the verdict stays `PASS`, workshop writes `CHANGES_NEEDED` itself.

Each round checks again. The `blamed` event lists the finding ids as `old`, `touched` or `unchecked`.

## What it can't see

- A deleted line leaves nothing to blame. A fault from a deletion can keep the label.
- An old fault can sit on a line the branch changed for another reason. It blocks, and the builder can dispute it.
