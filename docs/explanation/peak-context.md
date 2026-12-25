---
type: Explanation
title: "Peak context against findings, qa failures and rounds"
description: "The data does not support handing over to a fresh agent past a set share, so file no follow-up work item yet."
tags: ["context", "review", "research"]
status: draft
---
**The data does not support handing over to a fresh agent past a set share, so file no follow-up work item yet.** Work items whose `build` step held more context were blocked in review far more often: 32 of 45 in the top third against 11 of 44 in the bottom third. But peak context moves almost in step with diff size (rank correlation 0.83), and with diff size held constant the link is near zero and could be either sign. This history can't tell a full context from a big work item, shows no peak where quality drops, and says nothing about what a handover would change.

## How the numbers were made

A one-off script, run on 2026-12-16, rebuilt each round from `events.jsonl` and Claude Code's transcripts, reading only their times, ids and token counts. A round's window ran from its `spent` event's time less its minutes (with 8 seconds' slack before and 2 after), in the run's worktree. Peak context is as `workshop stats` records it: the largest input to any one turn of the step's own sessions, subagents left out.

- A work item is one finished delivery run with a `build` step: 134 runs of 132 work items, 130 in herdr-workbench and 4 in wt-test-uv. All but one were claimed from 2026-11-28 to 2026-12-16. Another 23 runs are left out for want of a peak.
- A work item's peak is that of its first `build` step, so that later rework, which more findings cause, can't raise it. All used `claude-sonnet-5-5`, with a fresh agent each round.
- **First review blocked** is the first `ai-review` or `security` verdict after that step being `CHANGES_NEEDED`. **qa failed** is any `qa` `FAILED` after it. **Rounds** are every `build` round of the run. **Diff lines** are those added and deleted at first handover, from the `shadow` event, which 116 runs have.
- 261 of 300 `build` rounds were rebuilt. Of the rest, 34 ran before 2026-11-28, 4 had no turn and 1 is unexplained. The windows are approximate: only 149 rebuilt rounds match their logged input tokens within 2%, mostly from one extra turn. Tightening the window moved the peak by over 5% in only 5 rounds.

## Peaks seen

The first `build` step peaked at a median of 270k input tokens (quarter 195k, three quarters 363k, highest 634k). The window's size isn't in the transcript, so these aren't shares. A peak over 200k means that session's window was larger than that, and 40% of a 1M window is 400k, which 24 work items reached.

## By third of peak context

| Peak | Work items | First review blocked | Blocked review rounds a work item | qa failed | Rounds a work item | Median diff lines |
| --- | --- | --- | --- | --- | --- | --- |
| 46k to 212k | 44 | 11 (25%) | 0.32 | 0 | 1.64 | 81 |
| 214k to 324k | 45 | 20 (44%) | 0.49 | 0 | 1.64 | 239 |
| 334k to 634k | 45 | 32 (71%) | 0.89 | 5 | 2.62 | 612 |

Blocking findings a work item rose the same way, 0.35, 0.66 and 1.10, over the 26, 35 and 20 work items claimed since `finding` events began on 2026-12-13.

## Holding diff size constant

The plan was to compare work items of the same size, but the log has no `sized` events, so diff lines stand in. Within each quarter of diff size, the half with the higher peak was blocked at first review more often every time, 31 of 60 in all against 21 of 56:

| Diff lines | Lower peak half | Higher peak half |
| --- | --- | --- |
| 6 to 104 | 2 of 14 | 3 of 15 |
| 106 to 257 | 5 of 14 | 6 of 15 |
| 258 to 515 | 6 of 14 | 10 of 15 |
| 520 to 1,659 | 8 of 14 | 12 of 15 |

The higher halves also had 20% to 140% bigger diffs within each quarter (medians 70 against 29, 181 against 146, 453 against 368, 858 against 621), so this alone doesn't separate peak from size. Taking diff lines out statistically (partial rank correlation over the 116 runs with them, 95% bootstrap interval):

| Against peak context | Partial correlation | 95% interval |
| --- | --- | --- |
| First review blocked | -0.05 | -0.21 to 0.12 |
| Blocked review rounds | -0.09 | -0.26 to 0.11 |
| `build` rounds | -0.14 | -0.32 to 0.08 |
| qa failures | -0.01 | too few to say |

## Limits

- The diff is measured after rework, which findings add to. So taking it out can hide part of a real effect. The result is "not shown", not "shown to be none".
- qa failed for only 5 of 134 work items, all in the top third. That's too few to take size out of, so it shows nothing either way.
- A compacted step reads lower than what it worked through.
- Only `build` was compared. Shared agents carry context from earlier steps, and the review steps' own peaks weren't tested against what they missed.

## What would settle it

`workshop stats` now shows peak context by step. Telling size from context needs a size fixed before the build, or a trial: the same recorded work items built with and without a handover at a set peak.

Until then the answer on part 3 is no: the data doesn't support it, and no peak to hand over at can be named.
