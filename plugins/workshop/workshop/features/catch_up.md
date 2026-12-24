# What happened since you last spoke

`workshop catch-up` prints what happened since you last spoke in the Lead chat. It changes no file and calls no model. The Lead runs it as its chat opens.

## When you last spoke

It counts from your last typed message that has a finished reply. So your hello does not count until the Lead has replied. These never count as your message:

- Task notices and messages from other agents
- The handover line that opens a fresh chat
- A command you type with `!`

With no typed message to count from, it covers the last 24 hours. It says so.

## What it prints

| Part | What is in it |
|---|---|
| Merged | Each merged PR |
| Retried | Each retry, why, and who: `rule`, `lead agent` or `person or lead`. A retry rule that reruns red checks counts too |
| Answered | Each answer, yours or from the lead agent, and how it came. Follow-up drafts make one line of counts |
| Still stuck | Each run stopped for you or held on shared files, however old. It gives why and since when |

Where the lead agent left a stop to you, its line adds the suggestion. Words from an agent or a person are on one line, in quotes.

Still stuck leaves out a run that has [settled](../../../../docs/reference/board.md#settled-and-snoozed-runs). It also leaves out a finished run, such as a draft for you to review.

## Each act is one entry

One act can log more than one event:

- A retry by the lead agent logs up to four, and they make one entry.
- A retry you sent as your answer is under Answered alone.
- The run, its helpers and the tick can each log a merge. It comes once, at the first of those.

## JSON output

`--json` prints one object:

| Key | What it holds |
|---|---|
| `since` | The time it counts from, in UTC, as in the log |
| `spoke` | `false` where it found no message of yours |
| `merged` | `ref`, `at` and `pr` |
| `retried` | `ref`, `at`, `by` and `why` |
| `answered` | `ref`, `at`, `ask`, `choice` and `via`. `ask` is empty where no `decided` event was logged |
| `stuck` | `ref`, `at` and `why`. `suggest` is there only where the lead agent gave one |
