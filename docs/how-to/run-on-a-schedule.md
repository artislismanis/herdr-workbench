---
type: How-to
title: "Run on a schedule"
description: "Run workshop on a timer, and what its maintenance sweeps do."
tags: ["schedule", "sweeps"]
status: draft
---
## Running it on a schedule

Nothing runs by itself by default: without a schedule, a run moves only on agent events or a `tick`, so held runs stay held and new work items wait. A systemd user timer is installed but off. Turning it on means ready work items start unattended:

```bash
workshop schedule 5m    # on, ticks now and then every 5 minutes. Run it again with a new value to change the frequency
workshop schedule off
workshop schedule       # shows on or off, and how often
journalctl --user -u workshop-tick.service
```

The frequency takes a number and `s`, `m`, `min` or `h`. A shorter time means work items start, and held runs carry on, sooner. It's kept in a systemd drop-in, so reinstalling doesn't reset it. `off` clears it.

A tick by itself costs no tokens. Where `needs_labels` is on, it may start [an AI read for a missing label](../../plugins/workshop/workshop/features/rate.md). That read costs tokens.

It only runs while the distro is up.

## Keep checkouts level

After a tick finishes its work, it brings the main checkout of each repo in the config level with GitHub, so new worktrees start from the current default branch. It fetches a repo once an hour, and at the next tick after a PR of it merges. The default branch is the one `origin/HEAD` names, or `base` where there is none.

It moves a checkout only by `git merge --ff-only`, and only when the checkout is on the default branch, has no edits or untracked files, holds no commit GitHub lacks, and has no ignored file that an incoming commit would overwrite or delete, such as a local `.env`. That covers a commit that adds the same path, a file inside an ignored file, or a file in place of an ignored folder. The notice names the files. Then it logs `checkout_moved`. Any other checkout stays as it was. If GitHub has new commits, you get one notice and one `checkout_left` event for each reason. A failed fetch or fast-forward logs `check_failed` once, until it works again.

Fetches run together and end within two minutes, with the lock free. `update_checkouts = false` keeps the fetch and stops the moves. The installed clone of workshop is never touched.

## Maintain

Sweeps are scheduled looks at a repo that keep the backlog full and tidy. Set them per repo with `sweeps = { deps = "weekly", docs = "monthly" }`. A tick starts one when it's due, behind the same limits and `max_active` as work items, so they need the timer on. `manual` instead of a cadence makes one you only run yourself. Enter on a sweep on Operate, or `workshop sweep <repo> <name>`, runs one now.

| Sweep | Looks at |
|---|---|
| `deps` | Dependabot alerts and PRs, and lock files |
| `docs` | Where the docs and the code disagree |
| `backlog` | Work items done, duplicated, overtaken or too vague |
| `logs` | Output of the repo's `logs` command under `[repos.<name>.commands]`, for repeating or growing failures. Without one it proposes nothing |
| `learn` | What keeps failing: review findings, failed `qa`, your rejections, people's comments on PRs, reverts and follow-up fixes, to propose the guard that would stop it |

The `learn` sweep turns what recurs into checks. Workshop, not the agent, works out what recurs over the last 90 days, under a key that stays the same from sweep to sweep: `review:<kind>:<file>` for `blocking` and `needs you` findings, `stop:<kind>` for why runs held, `qa:<file>` for failed `qa`, and `escape:<file>` for a file changed by a revert or a follow-up fix of a merged PR. A finding, stop or failure that names none of these gives no key. A revert or fix counts under the PR it followed, even on a run with no failed round. One PR that reverts or fixes counts once, however many commits or PRs it touches. A shared file alone isn't enough: the agent reads both faults and proposes nothing where their causes differ. Where one `escape:` key has every PR of another, and at most one more, you're asked about one guard for the two. Your answer is saved on both keys. Each key then follows the rules below, even as its list of PRs grows. A revert or fix that can't be read gives no key: its line in `rounds.md` or `rounds-earlier.md` says why, and so does a `check_failed` event. Some faults clear by themselves, so the sweep stops and a retry reads again. These are a lost connection, a rate limit on your account and an error on the side of GitHub, such as a 5xx. A key counts once it shows on two PRs. The agent proposes at most one guard for it, the cheapest that enforces it: a lint rule, a test, a command in `qa`, a rule with a check in the [standards file](change-a-pipeline.md#changing-how-a-step-works), or, only with a reason why none of those fits, a prompt line. The work item's `## Done when` asks for the failing test and the guard. Each key is proposed once: the ledger is the `correction` events in the [event log](../reference/events.md). A key waiting for you, approved and not landed, or landed, isn't proposed again. A work item closed or dropped before its guard merges, or a run on it you drop, releases its key, which then comes back only after it shows on two PRs again, as a rejected one does. One you rejected comes back only after it shows on two PRs again, and a sweep you drop releases its keys. `workshop stats` lists those still open. The sweep can also file a work item to delete a rule nothing has matched in 90 days or you keep overruling. It can also propose a standing decision, to add or to delete, which is the one thing written on your go rather than filed as a work item: into the `workflow.md` in use, which the card names, saying where that's the one every repo reads. With no `workflow.md`, or where a line to delete isn't there, the sweep says it left it alone, and why. So does a line your guidance had the agent rewrite, as you weren't shown it, with the line to add by hand. Workshop gathers the last 90 days of rounds into the run's folder, from what it kept: a PR you answered by hand, with no reply run, isn't in it. Each report is copied there whole, and `rounds.md` and `rounds-earlier.md` index the copies. It counts a work item's preparing, delivery, fixes and replies as one PR, and counts a review of someone else's PR only once you've posted it. It checks each proposal against its key or the runs it cites, drops one they don't back without asking, logged as `not_asked`, and lists the runs on the card and in the work item. After your guidance only what the agent changed or added is checked again, and an approved proposal the agent changed is never dropped: if its rewrite isn't backed, the sweep stops and says why. One the rework added that you approve, and that isn't backed, is skipped, and the sweep lists it as left alone, with its reason. A rule nothing matched has no runs to cite, so it's asked only once workshop's log goes back 90 days.

Any `sweep-<name>` pipeline works, so a repo can add its own. `learns = true` on its proposing step gathers the rounds and checks what's cited, as for `learn`. What a sweep reaches is set by the repo's table: see [the workflow](../reference/workflow.md).

A sweep is a run in its own read-only checkout. It proposes work items to create, close or comment on, then asks about them one at a time, unless there's nothing to say. Nothing changes until you've answered them all. Each one offers do it or skip it, or your own words as guidance. Then a fresh agent acts on your guidance and it all goes ahead, with no second ask unless the agent has a real question. What it writes from your guidance isn't shown to you first. Skipped ones are remembered, so the next sweep won't ask again. Sweeps never add the delivery label, and can't touch a queued work item or one with a run that's still going. Nor can they touch one that's closed or claimed. Queued work items show in a sweep's list of open work items, marked as queued, so it doesn't propose them again. The board says what a sweep left alone, and why. On Jira, `[jira]` needs `project` to create and `moves.dropped` to close.
