---
type: How-to
title: "See delivery over time"
description: "Import the Delivery over time dashboard in Grafana, to see speed, waits, review quality and spend by day."
tags: ["telemetry", "delivery", "cost"]
status: draft
---
The **Delivery over time** dashboard shows how workshop does, day by day. It sets the events of workshop beside the spend from Claude Code.

## Import it

1. Set up the telemetry store, as in [Track Claude Code spend](track-claude-code-spend.md).
2. In Grafana, pick **Dashboards** → **New** → **Import**.
3. Upload `telemetry/delivery-dashboard.json`. Upload it again after each change. Grafana doesn't read the repo.

Pick machines with `host`, as on the spend dashboard. Days are in UTC. The first day of the range is a part day.

## Marks on the charts

Each chart over time has two sorts of mark. You can turn each off at the top.

- A merge to `herdr-workshop`, at the time workshop saw it. It needs the repo to have that name in your config.
- [A model new to a step](../../plugins/workshop/workshop/features/model_mark.md). Past rounds logged no event for it, so they have no mark.

The panels **Merges to herdr-workshop** and **New models** list the same marks.

## Are we faster?

**Hours from start to merge** is a median, on the day of the merge. Start is the first time a run took the work item. **Merges** counts the work items merged each day.

- The hours chart drops a work item that started too long ago. It looks back 30 days.
- Both charts skip a merge with no time from GitHub.

## Where does the time go?

**Median minutes by step** is the middle time of a round, for each agent step. **Agent rounds by step** counts the rounds behind it.

- Command steps such as `qa`, `proof` and `ci` log no rounds.
- Neither chart counts your review.

**Minutes held or stopped** adds up the waits, on the day each began. A stop lasts until the run next moves or ends. An open wait runs to the last event in the range.

- The chart misses a stop that began before the range.
- It leaves out `files_held`, a wait on the files of another run. That event has no end.
- It pairs the `held` events of a run in order. A new plan can end a hold with no event. Later pairs are then wrong.

## Is the quality holding?

**Reviews that sent work back** gives the share of review rounds, by step and model. A review is a round of a step that gives a verdict such as `PASS`. It sent work back where it ended in `CHANGES_NEEDED`, `NOT_SAFE` or `NOT_SHOWN`.

**Rounds per merged work item** counts the times any step sent work back. It is the mean for that day of merges.

- A second look at review findings is no new review.
- Your own rejections don't count in either chart.
- The rounds chart reads the 30 days before the end of the range.

## What does it cost?

**Spend per merged work item** and **Spend per review** add up the `cost_usd` of each request. The first falls on the day of the merge. The second divides the spend of a step in a day by its rounds.

The spend of a review counts that second look. It also counts a look by the Operator at a stop of that step. It leaves out the Principal and the Leads.

- **Spend per merged work item** leaves out the Principal and the Leads. It counts each time the Operator looks at the work item.
- It skips the talk that prepared the work item.
- It skips runs on its PR, such as `ci-12`.
- It reads the 30 days before the end of the range.
- It skips a work item with no requests.

## Slowest and dearest steps

**Slowest and dearest steps** lists ten of each. Each slow row is one round, without your review. Dear rows add up a step in one session. They leave out the Principal, the Leads and the Operator.

To read a row, run its `Resume` line on the machine under `host`. Claude Code may need you to be in the folder the session ran in. Workshop removes a worktree after its merge.

- The session log stays under `~/.claude/projects/`, in a file named for the `session_id`.
- A `-` for `session_id` means the round logged none, so there is nothing to resume.
- The table skips a row whose `session_id` is neither blank nor a UUID. Anything else can hold a command, so it never reaches `Resume`.

## Long ranges

The default range of 7 days works as it is. Over longer ones, Loki can refuse a chart past `max_query_series`. **Minutes held or stopped** and **Reviews that sent work back** hit that limit first.

To raise it, edit `telemetry/loki-config.yaml` and copy it to the telemetry machine. Run `docker compose restart lgtm` there.
