# Soft limit

An agent step has a soft limit of 30 minutes. Set `soft_minutes` in its `[step.<name>]` table to change it.

At the limit, workshop sends the agent one message. It says to finish what the ticket needs, name what is left in the report and end the turn. The message does not stop, fail or move the run. The hard limit of the step, `minutes`, is unchanged.

- The clock starts when the step is first prompted. A retry rule that starts the step again keeps it. A wait on a usage limit doesn't count.
- A send-back or a retry after a stop starts the clock again, so it can send one more.
- No message goes to a talk, a blocked or gone agent, or a step that has reported.
- A soft limit at or past `minutes` sends nothing.

Each message logs one `soft_limit` event. `workshop stats` counts them by step. A send that fails logs `check_failed` and is tried again.
