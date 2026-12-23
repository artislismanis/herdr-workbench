# Soft limit

An agent step has a soft limit of 30 minutes. Set `soft_minutes` in its `[step.<name>]` table to change it.

At the limit, workshop sends the agent one message. It asks for what the ticket needs, a note in the report of what is left and an end to the turn. The message does not stop, fail or move the run. The time limit of the step still applies. That is `minutes`, or `qa_minutes` for `qa` where the repo sets it.

- The clock starts when the step is first prompted. A retry rule that starts the step again keeps it. A wait on a usage limit doesn't count.
- A send-back or a retry after a stop starts the clock again. The agent can then get a second message.
- A talk gets no message.
- Nor does an agent that is blocked, gone or of unknown status.
- Nor does a step that has reported, asked a question or is only diagnosing a failed fix.
- A soft limit at or past the time limit sends nothing.

Each message logs one `soft_limit` event. `workshop stats` counts them by step. A send that fails logs `check_failed` and is tried again.
