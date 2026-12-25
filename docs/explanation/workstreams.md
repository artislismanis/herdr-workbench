---
type: Explanation
title: "Design: keeping a split design or stack aligned as its pieces land"
description: "A workstream is one design and the PR-sized work items or stack layers that build it."
tags: ["workstreams", "stacks", "design"]
status: draft
---
Status: signed off 2026-12-16, with the record in workshop's state folder, escalation as proposed and the Lead in the first build. Layers 1 to 4 are built: the record, reconcile on merge, and reconcile on restack, conflict and a closed layer, with the new `work-item.md` for the layer above, and the Lead. Escalation and the hold on unstarted parts moved out of layer 2 to a layer of their own. Work item 365.

A workstream is one design and the PR-sized work items or stack layers that build it. Today each build makes its own choices and nothing carries them to the others. #278's later parts (#302, #303) had to rediscover what part 1 decided, and the text of both was fixed by hand. In the Sales Tracker build (13 work items, two repos, three stacks, known here only from the work item's account), `DE-1988` changed matching rules, the two work items above it weren't updated, and four runs deployed over one dev schema.

## Summary

- Keep one record per workstream: the design, the work items in order and a deviation log.
- When a part merges or a lower layer moves, one cheap model call reads what changed and proposes notes for the siblings it affects. Nothing reaches a work item without your go.
- The Lead is layer 4 of the build. The shared notes channel and the resource lock come later.
- **Nothing has exercised this path.** `events.jsonl` holds 0 `split` and 0 `restacked` events, so no merge of a split child or stack layer that workshop filed has been recorded. #278 was split at planning and logged no `split` event. The design rests on code that only unit tests and the free lane have run.

## What workshop does today

- **Splitting.** `_split` in `plugins/workshop/workshop/engine_planning.py` files one work item for each `PR:` line after the first. It logs a `part_filed` event with the key of each. Each part's body says to build one PR "from the design of" the original work item. On Jira the part gets copies of the design attachments. On GitHub it gets no copy.
- **Blockers' text.** `_write_work_item` in `engine_steps.py` adds "What the work items before it agreed" from `source.upstream`. Only `JiraSource` implements it (`PrepareSource` passes it through), so on GitHub, where #278 ran, the `work-item.md` of a part holds none of it.
- **When `work-item.md` is written.** When the run's checkout is made, when a reply restarts it, and when a re-claim finds a different PR below. `restack()` updates `run.base` and `run.below` but writes no new `work-item.md`, and nothing rewrites the one of a sibling when another work item changes.
- **Where choices are recorded.** The plan's `## Decisions I made` in `tasks.md`, and the build's `## Departures` in `build.md`. The work item puts "Decisions I made" in `build.md`, but it is the plan's heading. An interface the builder chose freely is in neither.
- **How often.** 41 of 152 `build.md` reports have `## Departures`, but 30 of the 37 last written from 2026-12-15, after the prompt change of 2026-12-14 (by file time, so approximate). 29 of 155 `tasks.md` reports have `## Decisions I made`.
- **Hooks.** `_merged` in `engine_landing.py` logs `merged`. `restack()` in `engine_keeping.py` logs `restacked`, or `conflict` when an agent has to resolve one, and stops a layer whose PR below was closed.

## Where the record lives

### Decision for you: the record's home

| Home | Spans repos | Runs see entries at once | Who may write | Approval and secrets |
|---|---|---|---|---|
| Workshop's state folder, `workstreams/<repo>--<key>/` (recommended) | Yes, one folder for every repo on this machine | Yes | The engine, once the folder is on the deny list | Not reviewed. The engine checks each entry for secrets |
| The parent work item | Yes, by key | Yes, through the work item source | Meant to be the engine only. The deny list refuses agents `gh issue comment`, `close`, `delete`, `create`, `new` and `edit`, but not every way of writing to a work item | What is published can be read by everyone on the tracker, so it needs your go and a secret check |
| `docs/designs/<epic>.md` in a repo | No, one repo holds it | No, an entry is on one branch until it merges | Any agent in its worktree | Reviewed in a PR, which suits `docs/explanation/memory.md`'s rule |
| A Jira epic | Yes, across Jira projects, and GitHub has none | Yes | The engine | As the parent work item |

The recommendation is the state folder. It is the only home that both kinds of tracker share, that every run sees at once and that costs no write to anyone else's system.

- **The deny list must change with it.** `own_folder_rules` in `tools.py` names what agents can't write, because the state folder is never denied whole. A new `workstreams/` folder is writable by agents until it is added there.
- **Approval.** `docs/explanation/memory.md` keeps what is remembered in reviewed files, on your go. The log is a working record of one piece of work, not memory: it changes no rule, and it reaches a work item only on your go. When the workstream closes, workshop offers to post the log on the parent work item. Anything worth keeping as a rule goes through the usual learn proposal.
- **Secrets.** Every entry comes from agent prose, so it passes `leaks.kind_of` first, as `add_decision` in `learn.py` does.
- **What it gives up.** Teammates can't see the log until it is posted, and it is lost with this machine's state. If others run workshop on the same workstream, choose the parent work item.

## What the record holds

- **The design**, copied at sign-off, when the engine has the report in hand. A design signed off again replaces it, and the one it replaces goes to `older`, with no design that looked to hold a secret.
- **The work items**, each as `repo/key`, in order, with what each is blocked by or stacked on. Their state is read from the runs, not stored.
- **The deviation log**, appended only. Each entry has the work item, the PR, the kind (interface, order or scope), one or two sentences, and whether you have applied or skipped its edits.
- **"Now"**, SpaceTerran's current-state section, is generated from the runs and the log when asked for, so it can't go stale and no model writes it.
- **No notes channel yet.** [See below](#notes-channel-and-the-shared-lock).

**How a child finds its record.** `_split` writes the record after it files the parts. The record lists the original and every part. A stack that workshop didn't split gets a record when a run starts on top of another (`run.below`), named for the bottom layer. An engine lookup by `repo/key` finds it. Adding a work item by hand, which work across repos needs since `_split` files parts in one repo, is a later command.

**How it reaches `work-item.md`.** `_write_work_item` reads the record itself and adds the design, the log entries for that work item, and the `interface` entries of the work items below it, which it finds from the record's `after` chain, not from `run.below`, as that moves on when a layer merges. Its `order` and `scope` entries stay out, as does anything of a work item above. When reconcile logs an `interface` entry, it writes `work-item.md` again for each open work item above the landed one, so a running layer's next prompt says it changed. This works the same on GitHub and Jira, with no change to any source, and closes the `upstream` gap for workstreams. Blockers outside a workstream keep today's behaviour.

## The reconcile step

It is not a pipeline step. It is a pass in the tick that reads new events, like the Operator's looks, so no work item's route changes.

**When.** On a part's first `merged` event. On `restacked` or `conflict` for a layer, meaning the layer below changed under it. A layer held because the PR below was closed counts as a change of scope. `restack()` itself doesn't change. `restack()` waits while the upper layer's agent works, so that flag can come late.

**What it reads.**

| Input | For | Against |
|---|---|---|
| The plan's `## Decisions I made` | Short, and already written | Says what was planned, not what was built |
| The build's `## Departures` | Says where the build left the plan | Misses choices the plan left open |
| A new `## Others rely on` section in `build.md` | Catches the freely chosen interfaces, which siblings rely on most | A prompt change, and the builder may not know who relies on what |
| The PR's diff | What really changed | Long and costly to read, and the why is missing |

The recommendation is the first three, plus the PR's list of changed files. The new section is asked only of a run that is in a workstream. The diff is read, cut to a cap, only where the section is missing. For a restack, it reads the lower layer's newer report and what changed since `run.below_head`.

**What it writes.** Log entries for what differs from the design, or "nothing differs".

**Judging a sibling.** One call covers every open sibling of that landing, reading each one's `work-item.md` where its run has one, as that holds what the work items below it changed, and its work item body on the tracker where not, as a split's body is only a pointer. What the work items before it agreed is cut from that text, and so are the design, each design in `older` and the attached `design.md` unless the sibling builds on the part that landed, as one design sentence would otherwise pass the quote guard for every sibling. On Jira the attached `requirements.md` that every part carries is cut the same way. The cut at the heading for blockers starts after the design, or after the original work item line where an edited design doesn't match the record. To propose an edit it must quote the sentence that is now wrong and name the log entry that makes it so. The engine drops a proposal whose quote isn't in the text, which is a cheap guard against false ones. A sibling the model doesn't quote gets nothing.

**Your go.** One card per affected sibling, with the quote, the change and apply or skip. Apply appends a "Since the design" note to the sibling's work item and never rewrites the design. It needs a source method for both trackers: today only `JiraSource` has `hand_on`, which does nearly this.

**Siblings already running.** Once you apply, the engine writes `work-item.md` again, and the next step's prompt says it changed, so an agent that carries over between steps reads it again. A working step isn't interrupted. A sibling already in review shows the note on its card, and you send it back or not. A layer above a restack gets the same: a new `work-item.md` and a line in its next prompt.

**Model and cost.** `claude-sonnet-5-5` by default, through `Tools.claude`, the helper the Operator uses, and settable. One call per landing. The nearest recorded step, `pr-text`, has a median of $0.20 and 1.8 minutes ([parallel-parts.md](parallel-parts.md#estimate)). That is an analogy, not a measurement. Its spend is logged as `spent` on the landed work item's run under `reconcile`, and it has a daily cap like the Operator's. It waits while `hold_steps` holds.

## Escalation

The log records each entry's kind. These mean the design may now be a different one:

| Kind | Counts when | Asks you to reopen the design |
|---|---|---|
| Order | A part must land before one it was planned after | At once |
| Scope | A part's work moved to another part, was dropped or was added | At once |
| Interface | A name, shape or behaviour that a sibling relies on changed | When one landing makes 2 or more open siblings wrong, or at the third such entry since the design was signed |

The numbers 2 and 3 are starting guesses: one wrong sibling is a normal edit, and several say the design is what is wrong. Revisit them after three real workstreams.

The ask appears under Needs you on the board, naming the parent work item and quoting the entries. **Until you answer, parts not yet started stay unclaimed**, so they don't drift further. Running parts carry on. Your answers are to reopen the design (a design talk on the parent work item, whose sign-off replaces the record's copy and resets the count) or to keep going, which also resets it.

## The Lead

It is called the Lead, and it is neither of the two other leads. The Operator (`lead.py`) is automatic, looks once at each stop or question, and spends at most $5 a day by default. The Principal is one chat beside the board about every run. The Lead is a session you open for one workstream, briefed from the record: it answers questions about the whole design, drafts realignments and proposes sibling edits, all on your go.

It is built, as layer 4, by the person's choice to put it in the first build. It is off by default and turned on per workstream with `workshop workstream on`.

- **Briefed from** the design, "Now", the work item list and the log, read on each start.
- **Cost.** It is not a run, so neither `max_usd` nor `hold_new` sees it by itself. Its spend is logged as `spent` on the parent work item under `lead`, and the record carries its own `max_usd`, summed with the same `total` as a run's. It doesn't start while `hold_new` or `hold_steps` holds.

| SpaceTerran's idea | When | Why |
|---|---|---|
| No state of its own | Now | The record is the state, so it costs nothing extra |
| Hand over at about 150k tokens, between steps | Later, with the Lead | Nothing long-lived exists to hand over yet |
| One at a time, through a claim | Now, as a plain claim in the record | Two Leads could propose clashing edits |
| Heartbeat and a watchdog that starts a new one | Never | No merge or check depends on a Lead being alive |
| A short prompt | Now | It is read on every start |

## Notes channel and the shared lock

**Later, in a work item of their own.** The Sales Tracker comment asks for one notes file that every run reads and adds to, and a lock on a shared dev schema. Both are real, but they are about runs seeing each other, not about keeping a design aligned.

- **Notes** need a write path for agents, which the deny list rightly refuses on the record. A `workshop note` command, with the engine writing and checking for secrets, would be that path. Nothing approves a note, so others' runs must read it as data, never as instructions.
- **The lock** belongs to the resource, not the workstream, as any run can use a dev schema. The engine holds it, and frees it when the holding run has landed, been dropped or held, or its agent is gone. That needs no model and no heartbeat. A run waiting on you keeps it, so the board shows its age and you can free it by hand.

## Fit with parallel parts

[parallel-parts.md](parallel-parts.md) is left as signed off. It owns how a work item splits (`PR:`, `OWNS:`, `| alone`), how parts start and stack, their budgets, straying files, a failed part and the review of the whole change. This design adds what happens between landings. The two meet in one place: its whole-change review can read the deviation log to know where to look. Its steps 1 and 2 are built. If steps 3 to 5 go ahead, they also touch `_split` and the `work-item.md` of each part, so the two builds are then coordinated.

It also says to stop after its steps 1 and 2 until three real splits are recorded. Those splits are the first chance to see whether the log below catches anything.

## Tests for the build

| Acceptance test | Shown by | PR |
|---|---|---|
| A child merge with a deviation updates the log and proposes an edit to the affected sibling, not to the unaffected one | A unit test, and a free-lane case with three work items where one quotes a changed name | 2 |
| Deviations past the threshold ask you to reopen the design | A unit test for each row of the escalation table, including just under it | 2 |
| A restack that changes a lower layer flags the layer above | A unit test on the `restacked` and `conflict` events, and a free-lane case | 3 |

A case in `plugins/workshop/evals/free/` runs the real engine with stand-in agents, git and model calls (`FakeTools`), so it tests the wiring: what is logged, proposed, asked and written. `replay.py` knows `start`, `answer`, `tick`, `merge_listed` and `expect` actions, so the build adds a way to seed a record, to start a run on top of another and to apply or skip a card. Any new kind of `gh` read needs a real recording in `recorded/gh.json`. Whether the model judges a sibling well is not something this lane can show. That needs a paid eval, which is a later choice.

## Next step

The build, as a stack of four, each at most 300 lines. PRs 2 and 3 change what a work item goes through (a hold, cards and flags that reach you), so they update `docs/reference/workflow.md` (S4). PR 1 adds no step, stop or status, so S4 doesn't ask it to.

1. **The record.** The `workstreams/` folder, its deny rule and secret check, written by `_split` and by a stacked start, and read by `_write_work_item`. What `work-item.md` holds changes on both trackers.
2. **Reconcile on merge.** The `## Others rely on` prompt, the tick pass, the cards with apply or skip, the note on GitHub and Jira, the escalation and the hold on unstarted parts. This is the biggest, and if it passes 300 lines, escalation moves to the next layer.
3. **Reconcile on restack.** The `restacked`, `conflict` and closed-below cases, and the new `work-item.md` for the layer above.
4. **The Lead.** As [above](#the-lead). Built.

Then run one real split or stack through it, as the work item asks, and record what the log caught and what it wrongly proposed. None has been recorded yet. The notes channel and the lock are later work items, filed only if that run shows the need.

Ideas are credited to [SpaceTerran's manager loop](https://spaceterran.com/posts/herdr-loop-claude-code-manager/) and to [OpenSpec](https://github.com/Fission-AI/OpenSpec), whose deltas folded into a living spec are what the log is for. No text or code is taken from either.
