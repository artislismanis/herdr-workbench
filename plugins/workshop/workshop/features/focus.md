## What workshop focus says

`workshop focus` prints only what needs action, worst first, and `Nothing neglected` otherwise. [The wait of a lead](lead_wait.md) runs the same checks every 5 minutes. The command reads runs, logs, the last poll and GitHub. It changes no run and nothing on GitHub.

`workshop focus --top <repo>/<key>` sets the top item. The top item is the work item that matters most. A run agent or a Lead can't set it. `--json` prints `top` (`item`, `step` and `minutes`) and `lines` (`check`, `text` and `unread`).

The state, checks and clashes of PRs come from [the shared read](github_limit.md#one-read-of-the-open-prs-serves-focus-and-the-tick).

A line that starts `Can't tell` means a read failed. Treat it as unchecked, never as a pass.

These count as failed:

- an empty or wrongly shaped source
- a missing `board.json` or `events.jsonl`
- a missing `known_marketplaces.json`, with plugins installed

These are fine: a torn line and having no Claude plugins. A missing `top.json`, `snoozed.json` or `settled.json` counts as empty. So does a missing or empty `events.jsonl` with no saved run.

### The lines, worst first

| Check | It prints when | What to do |
| --- | --- | --- |
| `top` | The top item has landed or has no live run. A run at work on it has not moved for longer than `top_item`. An [open PR built outside a run](#a-pull-request-built-outside-a-run) stops `has no live run`. It stays quiet while [the item waits on you](#when-the-top-item-waits-on-you). With none set, a run is going or waiting, or a work item is queued | Unblock it, start it or set the next |
| `red_base` | A base branch has a failed check. A failed update job of Dependabot [doesn't count](../../../../docs/how-to/deploy.md) | Fix it before any merge |
| `stopped` | A run has been stopped for longer than `stopped`, and isn't snoozed, settled or waiting on data. A run [on hold or named by an open question](hold.md) is left out | `workshop retry` with a note |
| `quiet` | An agent and its helpers have logged nothing for longer than `quiet`. Its run isn't waiting for a usage limit | Read its pane |
| `double` | Two running runs are on one pull request | Stop one |
| `clash` | A pull request clashes with its base. No unsent reply, live fix or live build holds it. No run on it is stopped and it isn't snoozed | `workshop fix-conflict` |
| `held` | A run has been held for a file for longer than `held` | `workshop override`, if they share little |
| `not_asked` | A plan waits on the files of another run, so `workshop needs-you` leaves it out | Lift the hold or tell the person |
| `send_backs` | A running run was sent back `send_backs` times or more. Its PR has not merged | Ship it, change the design or drop it |
| `growing` | A review sent a run back with `growing` blocking faults or more. You have not answered, retried, passed, rejected, overridden or talked to it since. Your own `send-to` counts too. A run with a merged PR is left out | Change the design |
| `rework` | More than `rework` send-backs in the last hour | Find what they share |
| `slow_step` | A step that writes code has run for longer than `slow_step`. Its run isn't waiting for a usage limit | Read its pane |
| `cap` | More runs are going than `max_active` | Start nothing |
| `load_high` | Load is over the number of cores | Start nothing |
| `early` | A pull request has a pass while another review or fix of it runs | Wait |
| `ready` | The pull request has no clash, and a second AI review or a second check passed its head commit. Checks have been green for longer than `ready` | `workshop merge` at that commit |
| `unreviewed` | The last tick left a PR to you because no AI review counts at its head. A snoozed PR is left out | Read it, then `workshop merge` |
| `not_installed` | Merged commits of workshop aren't installed. The line gives the reason where [the install from the tick](install.md#a-fault-on-the-machine) failed, or a fault on the machine holds it while `[lead] act` has `install` | `workshop update` |
| `old_plugins` | A plugin from a repo in your config has a newer version | `claude plugin update` |
| `unlabelled` | A queued work item lacks a size or risk label | Add them |
| `queue` | Queued work items would take the runs past `max_active` | Check you want them all |
| `free_slot` | A slot is free, the load is low and nothing is queued | Start the next work item |

### When the top item waits on you

The runs of the top item are its work item or planning run, the reply and fix and review runs on its PR and its second check. A run at work counts first, then a stopped one. One that waits on you comes after those.

`top` prints nothing where that run is at a gate or a question, has its turn open or holds a draft for you. Nor does it where the work item is finished and its PR is open, green, free of clashes and yours to merge. That means a draft waiting on your look, or a PR GitHub has approved or needs no review for.

It still prints `has no live run` where:

- a run is stopped or dropped
- workshop will merge the PR itself
- the PR waits on another person

`ready` and `early` count only the second AI reviews and [second checks](second_check.md) workshop ran. A check by another agent is not seen. `unreviewed` reads what [the tick saved](land.md#where-the-board-lists-it), and counts a missing `landing-verdicts.json` as empty.

### A pull request built outside a run

`top` drops `has no live run` where a pull request meets all of these:

- It is open in the repo of the item.
- Its title holds the key as a whole word. The title can drop a prefix such as `gh:`. `12660` does not count for `1266`, nor `0.17.6` for `17`.
- No run that builds a work item has it as its own.

`top` reads the last poll, which holds pull requests you wrote, reviewed or were asked to review. Any other one is not seen, so the line still prints. A failed poll prints `Can't tell`.

### Limits

Set any of them in a `[focus]` table. Most limits are in minutes. `send_backs`, `rework` and `growing` are counts.

| Setting | Default |
| --- | --- |
| `send_backs` | 2 |
| `quiet` | 15 |
| `held` | 10 |
| `stopped` | 10 |
| `top_item` | 10 |
| `slow_step` | 30 |
| `ready` | 5 |
| `rework` | 6 |
| `growing` | 6 |
