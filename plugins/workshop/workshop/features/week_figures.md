## Week figures

The first tick of a UTC day works out [the figures for Grafana](../../../../docs/how-to/see-what-to-fix-next.md). It logs one `week_figure` event for each row of the page. It also logs [a verdict for each trial](trial.md#read-the-verdict).

Each figure is for the 7 whole UTC days up to the last midnight, with the 7 days before beside it. The helpers behind [`workshop stats`](stats.md) work them out, from the events logged in those days. `workshop stats --json` has the same rows under `week_figures`.

The `cost` rows also count older spend. They take the tickets that merged or were dropped in the 7 days. Such a ticket brings what it spent up to the end of them.

A second try after a merge adds no spend to that merge. If you drop the try, its spend goes in the share on runs with no merge. Stopping the checks after a merge adds nothing to that share.

- Workshop logs the same rows each day, with `none` where there is nothing to list. No row from an older day is left on the page.
- If a tick is killed halfway, the next one logs every row again.
- After days with no tick, the next one logs the rows once.
- No event holds the text of a stop, a note or a title.

### Rules for the verdict

`state` compares a figure with the week before. These rows get a verdict: both of `finish`, the first of `time`, `rework` and `stops`, and the first two of `cost`. The rest are always `not judged`.

- `worse`: a quarter worse, or more. Any rise from 0 is worse too.
- `not worse`: better, the same or less than a quarter worse.
- `too few merges to judge`: one of the two weeks has under 10 merged tickets.
- `not judged`: one of the two weeks has no value.

Fewer merges a day is worse. For every other figure, more is worse.
