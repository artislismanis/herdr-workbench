---
type: How-to
title: "See what to fix next"
description: "Import the Six questions dashboard in Grafana, to see what got worse this week and what to do about it."
tags: ["telemetry", "delivery", "cost"]
status: draft
---
The **Six questions** dashboard has six panels on one screen. Each asks a question, gives its figures and says what to do. The **Trials** dashboard compares the two arms of one trial.

## Import both pages

1. Set up the telemetry store, as in [Track Claude Code spend](track-claude-code-spend.md).
2. In Grafana, pick **Dashboards** → **New** → **Import**.
3. Upload `telemetry/questions-dashboard.json`, then `telemetry/trials-dashboard.json`. Upload a file again after each change to it. Grafana doesn't read the repo.

The panels fill after the first tick of a UTC day. Pick a machine with `host`. The list has no All, as medians from two machines don't add up.

For more detail, both pages link to [Delivery over time](see-delivery-over-time.md) and [Claude Code usage](track-claude-code-spend.md).

## Read a panel

The top line gives the time of the last event from that machine, up to 14 days back. An old time means the feed has stopped.

Each figure is for the last 7 whole days in UTC. Spend can be older. The 7 days before are beside it. Amber means a quarter worse than the week before, and the heading of the first column says what to do.

A row with no verdict is there to explain the others, so it never turns amber. A figure with no value is `none`. A grey row has too few merges to judge, as one of the two weeks has under 10 merged tickets.

If a panel scrolls, close the Grafana menu at the left.

To check a figure, run `workshop stats --json` on that machine the same day. [Week figures](../../plugins/workshop/workshop/features/week_figures.md) has the rules for each verdict.

## The figures of each question

- **Do we finish more?** Tickets merged a day, and the median hours to merge. The hours run from the first time a run took the ticket.
- **Where does the time go?** The three slowest steps, in minutes for each merged ticket. `waits on you` counts your working hours, from a stop to the first thing you did.
- **Why is work sent back?** How often a step sent work back, for each merged ticket. Then come the top three causes, and the count with no cause.
- **What stops for me?** Stops for each merged ticket, then the top three kinds.
- **What does a merge cost?** Spend for each merged ticket. Below it is the share spent on dropped runs and closed PRs. Then come the dearest step and the rounds with no price.

## Work left out of the figures

- `qa`, `proof` and `ci` log no minutes. None of them can be a slow step here.
- The waits leave out holds for the usage limit and for the files of another run.
- A wait counts where the stop and your answer are in the same 7 days.
- When you reject work yourself, it is not in the count for each merge. The causes you gave in self-review are in the list.
- Only `ai-review`, Copilot and your self-review give a cause.
- Send-backs, stops and minutes count tickets that did not merge too. "Send-backs per merged ticket" in `workshop stats` counts merged tickets only.

## Spend left out of the figures

The spend comes from the events of workshop. The other two dashboards add up what Claude Code reports, and their totals differ.

- A round with no price counts as $0. With many of them, the real spend is higher.
- A ticket counts in the week it merged or was dropped. It brings all it spent up to the end of that week. One dropped in one week and merged in a later one counts in both.
- A second try after a merge adds no spend to that merge. If you drop the try, its spend goes in the share.
- Stopping the checks after a merge adds no lost spend.
- The share leaves out runs still going, reviews and analysis runs.

## Compare the arms of one trial

**Which trial wins?** has up to five trials. The one with the newest run is first. Its figures give the main arm, then the trial arm. A row takes a colour once its verdict is no longer `Too early`.

Click a trial to open it on the **Trials** page, or pick another there. That page has both arms side by side, the verdict and the runs still needed. The figures are those of [`workshop stats --by-arm`](../../plugins/workshop/workshop/features/trial.md#read-the-verdict).

Wait for the runs still needed. Each look at a trial that is too early risks a false winner.

## End a trial by hand

1. If the trial arm won, copy its `model`, `effort` or `prompt` to the step itself.
2. Delete the `trial` key of the step, whichever arm won.

The row stays on the page until five newer trials push it out.
