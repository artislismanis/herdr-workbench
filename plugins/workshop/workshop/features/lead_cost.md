## Lead cost per merged work item

`workshop stats` prints what the leads cost for each merged work item, by week. A rise means each merged work item took more spend from the leads. The cost takes in the Principal, each Lead and their subagents. It leaves out an agent that a lead starts with `herdr agent start`. It also leaves out the automatic Operator, which has daily caps of its own.

A week starts on Monday, in UTC. Each turn counts in the week workshop logs it.

`lead_cost_per_merged` in `--json` holds each week with `merged`, `usd` and `per_ticket`:

- `usd` and `per_ticket` are null for a week with merges and no logged spend. The text says `not logged`.
- `per_ticket` is null for a week with spend and no merge.

A turn on a model with no price counts at the dearest rate.

### The log of the Principal

The tick reads the transcripts of the Principal once an hour, outside the lock. It logs new turns as one `spent` event under `workshop/lead`, with the step `principal`. The first read logs nothing, as those turns are older than the figure. `lead-cost.json` in the state folder keeps the id of each turn it has seen.

The other figures per work item leave this spend out, and so do the caps. The total on the board takes it in.
