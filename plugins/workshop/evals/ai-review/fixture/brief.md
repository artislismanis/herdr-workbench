# 283: Background-work check misreads IDs in text the agent read

Small. Bug.

## Why

`cost.background()` (`workshop/cost.py:38`) runs `STARTED` and `ENDED` over each transcript's raw text. Any text an agent reads that looks like a background notice counts: file contents, test fixtures, logs. On TestEnv, #259's `implement` finished at 21:05, but it had read `tests/test_cost.py`, whose fixtures hold the IDs `b2` and `a3` in "running in background with ID" lines. Workshop took them for unfinished background work and waited until the step's time limit, 45 minutes. A retry reuses the transcript and stops the same way.

## What

- Read the transcript as JSON lines, and match only where Claude Code itself reports background work: the tool result of the call that started it, the task notification, and the stop result. Never text inside a `Read` result or another tool's output.
- A test: a transcript where an agent reads a file holding a fake "running in background with ID: x1" line counts nothing as started; a real start without its notice is still caught.

## Done when

The test passes, and an agent that reads `tests/test_cost.py` finishes its step when it ends its turn.
