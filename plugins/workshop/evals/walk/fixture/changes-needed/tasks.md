# Tasks: 283, background-work check misreads IDs in text the agent read

Bug: no

## Goal and why

`cost.background()` counts a background start or end only where Claude Code itself reports it, so text an agent reads no longer stalls its step.

## Done when

| Outcome | How it's shown |
| --- | --- |
| A file holding a fake start line counts nothing as started. | A test with a `Read` result. |
| A real start without its notice is still caught. | A test with a real start. |

Tests: `python3 -m unittest discover -s tests`

VERDICT: READY
