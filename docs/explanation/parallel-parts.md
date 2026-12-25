---
type: Explanation
title: "Design: building a large work item's parts in parallel"
description: "The aim is throughput: build a large work item's independent, file-disjoint parts at once, each in its own worktree, and still land them as small PRs in dependency order."
tags: ["splits", "parallel", "design"]
status: draft
---
Status: signed off 2026-12-16. Steps 1 and 2 of [Next step](#next-step) are built, the rest is not. Work item 550.

The aim is throughput: build a large work item's independent, file-disjoint parts at once, each in its own worktree, and still land them as small PRs in dependency order. The idea comes from [herdr-software-factory](https://github.com/esharif20/herdr-software-factory) (MIT), which calls them lanes. Its figures are single, self-reported runs, so they show that the idea can be run, not what it gains.

## Summary

- Workshop already does most of this. The design closes gaps in the split and stack path it has, and adds no second system.
- The expected gain is small. On the proxy data below, two parallel parts save roughly 2 to 22 minutes of agent time and add $2.56 to $8.54, against a median of 6.29 hours from claim to PR.
- **The estimate rests on a proxy.** No L run has been recorded, and the split and stack path has never run in production (0 `split` and 0 `restacked` events).
- The recommendation is to build the first two steps under [Next step](#next-step), record a few real splits, and only then decide on the rest.

## What workshop does today

- **Splitting.** A talk that asks about the queue and signs off a design also asks for the split, one PR per work item, as `PR: <title> | <size> | alone` lines (`estimating` and `part` in `plugins/workshop/workshop/engine_base.py`). That covers `interview-work-item-design` and `join` for L, and `interview-work-item` and `write-work-item` for M, not the queue step. `_split` in `engine_planning.py` files one work item for each part after the first, blocked by the nearest earlier part that isn't `alone`, or else by part 1.
- **Parallel start.** An `alone` part has no blocker, so it starts at once in its own worktree, beside the rest.
- **Stacking.** With `stack = true`, a part with exactly one open blocker starts on top of that blocker's PR (`stack_on` in `launch.py`), up to `STACK_DEPTH = 5` layers. Restack keeps it on top, and `M` refuses a layer until the one below has merged, so a stack lands layer by layer.
- **Concurrency.** `max_active` (default 2) and the throttle's `hold_new` cap how many runs go at once (`no_room` in `launch.py`).
- **Budget.** Each part is its own run with its own profile-cell budget from `profiles.toml`.
- **Landing order.** Blockers, the free-text `workshop merge-after`, and the check that a PR's base is current at merge.

So parts run in parallel today only where their blockers allow it, which in practice means `alone` parts. A stacked part starts once its blocker's PR is open, which is after the blocker's whole run.

The gaps:

- Sign-off checks that parallel parts own disjoint files (`OWNS:` lines, [How parts are chosen](#how-parts-are-chosen)). Nothing yet acts on a part leaving its files, so a stray file shows up late, as a conflict for restack or `fix-conflict`.
- A part has at most one blocker, so dependencies can't be a general graph.
- Nothing reviews the parts together as one change.
- Nothing bounds a split work item's total budget, or how many `max_active` slots its parts take. The parts are queued right behind the original, so with the default of 2, one work item can fill both.

## How parts are chosen

A work item qualifies when it is L, or M with clear seams: at least two parts that each deliver something safe to merge alone, and at least two of them with no dependency on each other. S work items never split. A chain of dependent parts is still a valid split, but it gains nothing in speed.

The talk declares ownership and dependencies on lines of their own, keyed by PR number. The `PR:` line stays as it is, because `part` would read any new field on it as the size. This is a proposal for the build work item:

```text
PR: Parse the new lines | S
PR: Show the split on the board | S | alone
PR: Say which parts are still to build | S
OWNS: 1 plugins/workshop/workshop/engine_planning.py plugins/workshop/tests/test_split.py
OWNS: 2 plugins/workshop/workshop/boardview.py plugins/workshop/tests/test_board.py
OWNS: 3 plugins/workshop/workshop/chat.py
AFTER: 3 1 2
```

- `OWNS:` lists files, or folders ending in `/`. No globs, so that overlap is a simple prefix test.
- `AFTER:` lists the parts a part depends on. Without one, today's rule applies.
- **Overlap is a planning failure.** At sign-off, before anything is written to the work item, workshop compares every pair of parts where neither depends on the other, directly or through others. A shared path stops the sign-off and names the two parts and the path. The person fixes the split, or makes one part depend on the other.
- **Shared files.** `README.md`, `docs/reference/workflow.md`, `config.example.toml` and lock files have one owner like any file. Parts that both need one aren't disjoint, so they run in sequence. A separate docs part isn't the way out, since standard S4 wants `docs/reference/workflow.md` updated in the same diff as the behaviour. In this repo that will rule out many splits.

A list of owned files is a guess, and builders touch files nobody planned. After `build`, workshop compares the changed files with the part's `OWNS:` list:

| The stray file is | What happens |
|---|---|
| Owned by no part | The run goes on, and the PR description names the file |
| Owned by a part this one depends on, or that depends on it | The same, as they already run in sequence |
| Owned by a part running in parallel | The pair falls back to sequence: workshop sets `merge-after` on the higher-numbered part, tells the person, and restack or `fix-conflict` settles the overlap once the other merges |

Refusing the work would throw away a finished build over a guess, and re-planning mid-run needs a talk. `merge-after` already holds `M`, though not a merge made on GitHub.

### Decision for you: where the split happens

| Option | For | Against |
|---|---|---|
| The design talk (recommended) | Reuses `_split`, the work item per PR and stacking. A person agrees the split before any spend | The talk has read less of the code than `tasks` will, so its file lists are rougher |
| `tasks`, as the work item proposes | The plan is made against the code, so file lists are better. Covers work items that skip the talk | A run builds one branch and one PR today, and `tasks` can only say in its report that more are needed. It would have to file work items or run several builders, mid-run, with no person agreeing |
| Both | The talk proposes and `tasks` corrects | Two places can disagree, and it carries the cost of changing the run model |

The recommendation is the design talk. Each part's own `tasks` step still checks its file list against the code, and the table above covers what it gets wrong.

## Mapping to PRs

| The part | `stack = true` | No `stack = true` |
|---|---|---|
| Depends on nothing | Separate PR on the base | Separate PR on the base |
| Depends on one part | Stack layer on that part's PR, once it's open | Waits for that PR to merge, then a PR on the base |
| Depends on several | Waits for all of them to merge, then a PR on the base | The same |

- A part with several dependencies can't stack: `stack_on` takes one blocker, and a stack is a single line. Filing several blockers per part is a proposal for the build work item. Stacking it on one and merging the others in is left out, as its PR would show their changes too.
- Keep the guidance in `claude/rules/workbench.md`: aim for three layers, never more than five. The talk should not agree a chain longer than three. `STACK_DEPTH` stays at 5, and a part past it waits, as today.
- Without `stack = true`, independent parts still build in parallel. Only dependent ones are slower.
- "Tests after each" needs nothing new. Each PR runs its CI, and `M` brings a PR up to date first where it shares a file with its base. A failed run on the base stops the next merge.

## Budget and throttle

**Budget: the sum of the parts' cells, with no cap for the whole work item.** Each run already stops at its own cell's `max_usd` and asks. A shared cap would need new state, and would stop one part for what a sibling spent. Instead:

- Each part gets its own size label, so a part agreed as S gets an S cell. This is a proposal for the build work item, and it matters: today two parts of an L-low work item may spend $20 each, where one builder had $20 in all.
- The talk shows the sum of the parts' `max_usd` before the person agrees.

**Throttle: no new cap.** `max_active` stays the only limit on parallel builders.

- One work item's parts may fill every slot. With the default of 2, holding one back for other work would leave no parallel building at all. The cost is that other work items wait, which the queue order already lets the person change.
- `hold_new` applies to each part's start as to any work item. With old or missing usage data it lets one run go at a time, so parts then run in turn.
- `hold_steps` pauses every part before its next step. Parallel builders reach the 5h limit sooner and then wait together. All 107 `held` events that give a reason were usage limits.
- `max_open_prs` and `max_waiting` can hold later parts, since each part adds a PR and may add an item to the person's pile. That stays.

## One part fails

| Part | What happens |
|---|---|
| Independent siblings | Carry on. They are separate runs, and nothing links them |
| Dependents not yet started | Wait while the failed part is held or waiting |
| Dependents already open as PRs | Carry on while it's held. Restack stops them once its PR is closed or its run dropped |
| Siblings already open as PRs | Stay open and can merge, which is why each part must be safe to land alone |

**The person** sees each part as its own run, with its stop on the board and in the handover. They retry, answer or drop it as any run. After 3 failed runs that one work item is quarantined, and removing the label releases it.

One gap needs closing, as a proposal for the build work item. Dropping a GitHub work item leaves the issue open, so its dependents wait with nothing saying why. On Jira, where `[jira.moves]` maps `dropped` to a status that counts as finished, its dependents are unblocked and start from the base without the code they need. Closing a blocker by hand does the same on either. The fix is to treat a part whose blocker was dropped as still blocked, and to tell the person, naming the dependents, so they can drop them or rewrite them to stand alone.

## Review

**Each part** is reviewed as today: `ai-review`, then the person's your-review of its draft PR.

**The whole change** gets one more review, read-only, because two parts can each be right and still not fit: a name they both add, a caller neither updated.

- **When:** once every part has an open or merged PR. If a part is dropped, it runs on what's left.
- **What it sees:** the design, the list of parts, and a throwaway merge of their heads onto the base, with the repo's checks run on it. A conflict there is a finding.
- **Who gets it:** the person, as a report on the original work item's run. Nothing is posted to GitHub without their go. A fix goes back to the part that owns the file.
- **Holding the merge:** it sets `merge-after` on each unmerged part until the person has read it. That delays parts that would otherwise land early. The other choice, a review after the last merge, finds problems already on the base.

It runs only for work items split into parallel parts. A chain is already reviewed layer on layer.

## Estimate

**No L run has been recorded.** All 22 `profiled` events are cell `M-low`, sized by default. The figures below stand in with the 20 most expensive herdr-workbench deliveries that reached a PR, read from `events.jsonl` on 2026-12-16. Spend and agent time count every round logged on the work item, including any after its PR, while wall time ends at the PR.

| Measured | Runs | Median spend | Median agent time | Median wall time, claim to PR |
|---|---|---|---|---|
| All finished deliveries | 110 | $3.94 | not taken | 0.9 h |
| The proxy for L | 20 | $8.55 | 57 min | 6.29 h |

Per step, over the proxy without one outlier that logged 582 agent-minutes, mostly outside `build` (19 runs):

| Step | Minutes | Spend |
|---|---|---|
| `tasks` | 10.2 | $2.36 |
| `build` | 31.8 | $2.50 |
| `ai-review` | 13.5 | $2.99 |
| `pr-text` | 1.8 | $0.20 |
| Sum of the medians | 57.3 | $8.05 |

`build` is a median 0.53 of agent minutes in these 19 runs, and 0.52 in all 110.

The model below is arithmetic on those medians, not a measurement. `build` divides evenly between the parts. `tasks` and `pr-text` repeat in full for each. `ai-review` is the unknown: the low end divides it, the high end repeats it. The whole-change review is taken as one more `ai-review`, after the parts. It assumes equal parts, a free slot for each, and no rework, `qa` or CI.

| Shape | Agent wall time | Spend |
|---|---|---|
| One builder | 57 min | $8.05 |
| 2 parts, in turn (today's chain) | 69 to 83 min | $10.61 to $13.60 |
| 2 parts, parallel | 35 to 41 min | $10.61 to $13.60 |
| 2 parts, parallel, plus whole review | 48 to 55 min | $13.60 to $16.59 |
| 3 parts, parallel | 27 to 36 min | $13.17 to $19.15 |
| 3 parts, parallel, plus whole review | 41 to 50 min | $16.16 to $22.14 |

What this says:

- With the whole review, two parts save 2 to 9 minutes of agent time for $5.55 to $8.54 more. Without it they save 16 to 22 minutes for $2.56 to $5.55 more.
- Agent time is a small share of wall time. The proxy's median is under an hour of agent work in 6.29 hours, and much of the rest is waiting on the person or the usage limits. More PRs mean more to your-review, which this model doesn't count.
- Under the 5h limit, parallel builders spend the window faster, and spend more of it, so they may finish no sooner.
- The case would be stronger for a real L work item, whose `build` is likely much longer than the proxy's 32 minutes. Nothing recorded shows that yet.

So the gain does not yet justify building all of this. Smaller PRs are a reason to split with or without parallel building.

## Next step

The build, in order. Each is one PR of at most 300 lines, and each that changes what a work item goes through updates `docs/reference/workflow.md` (S4).

1. **A part gets its own size.** `_split` labels each part with the size agreed for it. Useful with today's splits, and depends on nothing.
2. **Ownership and overlap.** `OWNS:` lines, the talk prompts that ask for them, the overlap check at sign-off, and each part's files in its work item body.

Stop here and record at least three real splits: parts, wall time, spend, and the files each touched outside its list, which `workshop stats` now counts when each part's PR is opened. Go on only if parts were disjoint often enough and the time saved is worth the spend.

3. **Dependencies and failure.** `AFTER:` lines, several blockers per part, and a dropped blocker that keeps blocking.
4. **Straying.** The check after `build`, and `merge-after` for a parallel pair.
5. **Whole-change review.** The review run, its combined merge and its hold.

Step 2 follows step 1, as both change `_split`: by this design's own rule they aren't disjoint. Steps 3 to 5 all build on step 2 and share the engine's files, so they form a stack of three.
