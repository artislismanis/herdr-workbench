# Soft limit

An agent step has a soft limit of 30 minutes. Set `soft_minutes` in its `[step.<name>]` table to change it.

At the limit, workshop sends the agent one message. It asks for what the work item needs, a note in the report of what is left and an end to the turn. The message does not stop, fail or move the run. The time limit of the step applies too. That is `minutes`, or `qa_minutes` for `qa` where the repo sets it.

- The soft limit counts only time the agent works on the step. Its own background jobs count.
- Waits on a usage limit, a question or the line for full test suites don't count. Nor does diagnosing a failed fix.
- A retry rule that restarts the step keeps that count. A send-back or a retry after a stop resets it, so a second message can follow.
- A talk gets no message.
- Nor does an agent that is blocked, gone or of unknown status.
- Nor does a step that has reported, asked a question or is only diagnosing a failed fix.
- A soft limit at or past the time limit sends nothing.

Each message logs one `soft_limit` event. `workshop stats` counts them by step. A send that fails logs `check_failed` and is tried again.
