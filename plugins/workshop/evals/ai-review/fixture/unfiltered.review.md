# Review of 283

- Read the work item, `qa.md` and the whole diff. I did not rerun the suite, since `qa.md` shows it passing.
- Probed edge-case transcripts on a scratch copy.
- Nothing outside the work item changed.

## Findings

### F1 blocking: a message that quotes a notice ends a task

`workshop/cost.py:70`. `notice()` returns the text of any queued message, and of any `task-notification` attachment, so `TASK_ID` finds an ID anywhere in it.

I ran `cost.background()` on a start of `b1` and a queued message `See this: <task-notification>` holding `<task-id>b1</task-id>`: it gave `set()`, so a message that only quotes a notice closes a working step.

Fix: count the text only where it is the notice itself, with a test for each of the two.

## Needs you

VERDICT: CHANGES_NEEDED
