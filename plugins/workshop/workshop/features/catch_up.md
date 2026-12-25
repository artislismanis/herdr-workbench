# What happened since you last spoke

`workshop catch-up` prints what happened since you last spoke in the Principal chat. It writes no file and calls no model. The Principal runs it as its chat opens.

## When you last spoke

It counts from your last typed message with a finished reply. A hello with no reply yet does not count. These never count as your message:

- Task notices and messages from other agents
- The handover line that opens a fresh chat
- A command you type with `!`

With no typed message to count from, it covers the last 24 hours. It says so.

## What it prints

| Part | What is in it |
|---|---|
| Merged | Each merged PR |
| Retried | Each retry with its reason and source: `rule`, `Operator`, `the Principal, an agent`, `person or lead`, or `unknown` where no sender is saved. A retry rule that reruns red checks counts too |
| Answered | Each answer and how it came: from you, the Principal, the Operator or workshop. Follow-up work items make one line of counts |
| Still stuck | Each run stopped for you or held on shared files, however old. It gives why and since when |

Where the Operator has a suggestion for a stopped run, `stuck` gives it. The board shows the same one. Words from an agent or a person are on one line, in quotes.

Still stuck leaves out a run that has [settled](../../../../docs/reference/board.md#settled-and-snoozed-runs). It also leaves out a finished run, such as a draft for you to review.

## Each act is one entry

One act can log more than one event:

- A retry by the Operator logs up to four, and they make one entry.
- A retry you sent as your answer is under Answered alone.
- The run, its helpers and the tick can each log a merge. It comes once, at the first of those.

A retry or an answer takes in events for under a minute. Later events make a new entry. Say you approve a merge, and its checks run for an hour. Your approval is one entry. The answer workshop sends the run after the merge is another.

## JSON output

`--json` prints one object:

| Key | What it holds |
|---|---|
| `since` | The UTC time it counts from, written as in the log |
| `spoke` | `false` where it found no message of yours |
| `merged` | `ref`, `at` and `pr` |
| `retried` | `ref`, `at`, `by` and `why` |
| `answered` | `ref`, `at`, `ask`, `choice` and `via`. `ask` is empty where the log has no `decided` event |
| `stuck` | `ref`, `at` and `why`. Where the Operator has a suggestion, `suggest` holds it |
