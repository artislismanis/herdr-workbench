## Free slots

`workshop stats` lists the minutes each day, in UTC, with at least one slot free. Two free slots count once. It splits them in two:

- The queue was empty.
- A ready work item waited. Under it are the three reasons that held one longest.

A tick looks at the slots once it has started what it can. It logs a `slots` event when the answer changes. The minutes are as exact as the time between ticks. A slot that frees and fills between two ticks counts as full.

The first held work item gives the reason, or the first queue a tick could not read. A limit on all work items goes by name: `usage limits`, `max_waiting` or `max_load`. Under one, the tick looks for a waiting work item in the queue saved for the board.

A wait of over 30 minutes between two ticks is left out. The machine was asleep, or the timer was off. A day has no line if no slot stood free, or if it came before the first `slots` event.

The text lists the last 14 days that have a line. `--json` has them all under `free_slots`.
