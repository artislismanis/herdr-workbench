---
type: Reference
title: "Commands"
description: "Every `workshop` command, and the JSON the status commands print."
tags: ["commands", "cli", "json"]
status: draft
---
## Commands

| Command | Does |
|---|---|
| `workshop tick` | Moves every run on, then starts one ready ticket if there's room |
| `workshop start <repo> <key> [--override] [--restart]` | Starts one ticket now. `--override` skips the last-editor check. `--restart` redoes a ticket that already has a run, in the same worktree and workspace |
| `workshop status [--json]` | Every run, plus what's skipped or held. `--json` for scripts |
| `workshop needs-you [--json]` | The runs the board lists under Needs you: stopped ones, and ones waiting for you to finish, and what to do. Then each go on a merge that ended without you asking, with its PR and why, until the PR merges or closes or you go again |
| `workshop explain [--json] <key>` | One run in detail |
| `workshop resume <key>` | Tries a stopped run's step again |
| `workshop review <key>` | Opens a finished run in hunk, with the reviewer's notes on the diff. A run does this itself when its PR is ready |
| `workshop pr-context <key>` | Writes `pr-context.md` in the run folder: the checks, CI started by hand, every review thread and whether it's resolved, and the comments. Your self-review runs it, as agents can't read threads themselves |
| `workshop merge <url> [sha]` | Merges your PR, as `M` on the board does, only at commit `sha`, or else at the one its checks are read at. A draft named here is marked ready first, and waits for any check that starts. A PR behind its base is brought up to date first, and merges once its checks pass |
| `workshop merge-cancel <url>` | Ends the go that a merge is waiting on, such as a PR brought up to date and waiting for its checks. It says so, and exits 1 where the PR has none. The run that listed the PR is answered, and needs-you holds no notice, as you asked |
| `workshop merge-after <key> [order]` | Sets what must be true before workshop merges the PR of the run, such as a build a design waits for. The detail on the board shows it, and `M` and `workshop merge` refuse until you clear it with no order. A merge on GitHub itself doesn't check it |
| `workshop follow-up <key> <file>` | Files a Jira ticket for work left out of a run: the first line of the file is the title, the rest the body. Lines under the title can set `parent: <key>` or `parent: none`, `size:` (a choice of `[jira] estimate`) and extra `labels:`. Otherwise it lands under the same parent as the ticket of the run. It is linked to that ticket and is not queued. Any agent you talk to runs it when you ask for a follow-up, as agents never see the Jira token |
| `workshop ci <key>` | Starts the repo's `ci_by_hand` command, or else its `ci` command, on the pushed head of the run's branch |
| `workshop prepare <[repo/]key or idea>` | Grills you on a ticket, then writes what you agreed to it. Words create the ticket first: see Backlog |
| `workshop sweep <repo> <name>` | Runs a sweep now: see Maintain |
| `workshop sample` | Saves one reading for the Usage tab. Its timer does this every 5 minutes, and once a day also looks whether the installed workshop is behind `main` |
| `workshop update` | Moves the installed clone to the tip of `main`, fast-forward only, and runs its `install.sh`. It then runs the new commit's `workshop doctor --no-launch` as a new process. If the install or the doctor fails, it resets the clone to the commit it came from with `git reset --keep`, installs that, says why, and exits non-zero. It reads the checks of the commit it will install, and installs that commit, not a later one. It records the commit it installed, in full, once the doctor passes, and compares `main` with that record, so an update cut off by Ctrl+C or a kill is installed again by the next run. A copy with no record counts as installed at its commit only if `install.sh --check` passes. A command that exits non-zero, silent or not, counts as failed. It holds the lock from the first check to the end and never waits for it. Any command that gets the lock after the update changed the code on disk does nothing and leaves the work to the next tick or run. It refuses, with the reason on stderr and nothing changed, when: another checkout runs it, the clone is detached, on another branch or has local changes (an untracked file counts), `main` has commits of its own, a tick or another command holds the lock, an agent of any run not done is working or blocked, or `herdr` can't say, a check on `main` is red or running, or there are no checks. With nothing to update it says so and installs nothing. Only you or `u` on the board start it: the tick, the timer and the agents never do. Reopen the board after, as it runs the old code |
| `workshop finish` | Ends a review from its workspace, on `prefix+shift+u`: see Board |
| `workshop approve <key> [places]`, `workshop reject <key> <note>` | Answers a gate. At the gate of an [analysis report](pipelines.md#analysis-tickets), places replace where it goes, split by `;` |
| `workshop reject <key> <note> --to <step>` | [Sends the work back](../how-to/send-work-back.md#sending-work-back) to a step you choose, at a gate or in your self-review |
| `workshop answers` | Every answer you've given a run, newest first: see [The lead agent](lead-agent.md#the-lead-agent) |
| `workshop reconcile [apply\|skip <number>]` | The notes proposed for the open parts of a workstream when another part merged or changed. `apply` adds the note to the ticket, `skip` leaves it: see [Reconcile on merge](lead-agent.md#reconcile-on-merge) |
| `workshop workstream on\|off\|open <[repo/]key> [<usd>]` | The workstream lead for the workstream a ticket is in: turn it on, with a cap in dollars (default 5) or off, or open a session briefed from the record: see [The workstream lead](lead-agent.md#the-workstream-lead) |
| `workshop decisions [go\|no <number>]` | The standing decisions the lead agent proposes. `go` writes one to `workflow.md`, `no` stops it being proposed: see [The lead agent](lead-agent.md#the-lead-agent) |
| `workshop answer <key> <text>` | Answers an agent's question. At a gate or a push decision, an option's label ("Push it", "Accept it") runs that option, and any other text is the typed answer, as `reject` with it as the note. `Waiting on data` at a `release` gate, or at checks left after the merge, moves the run to With people until you answer again. At a `ci` step that stopped while watching checks, it takes the PR's head as it is now and watches that. Where a fix stopped before its push because someone else had pushed, it merges the PR's head into the fix, pushes, and watches that |
| `workshop retry <key> [note]` | Runs a stopped step again, with guidance if given |
| `workshop pass <key> [note]` | Accepts a stopped agent or command step, or a `ci` step that stopped while watching checks, and moves on |
| `workshop drop <key> [reason]` | Ends a stopped run. The worktree and branch stay |
| `workshop tidy <key>` | Tries again to remove the worktree and workspace of a landed run that kept them, and says why if it still keeps them. If you removed the worktree yourself, it clears it from the run, a dropped one too |
| `workshop fix-ci <url>` | Fixes your PR's failing CI: see Fixing CI on your PR |
| `workshop fix-conflict <url>` | Merges the base into your conflicting PR: see Keeping a PR green |
| `workshop list [--json]` | Ready tickets |
| `workshop schedule [<every>\|off]` | Shows, sets or stops the tick timer |
| `workshop stats [--json \| --share [--since <date>]]` | Tokens, cost, first-pass rates, send-backs, stops and interventions across all runs: see Cost |
| `workshop reset-auto <repo> <source>` | Starts a source's [auto-approve record](cost-and-trust.md#auto-approve-eligibility) again, such as after a revert. Yours alone: every agent is denied it |
| `workshop refresh` | Reads ticket comments on stopped runs, and saves the backlog and PR snapshot, without starting anything new |
| `workshop board` | The board. `prefix+shift+b` in herdr opens it in its own workspace |
| `workshop doctor [--no-launch] [--probe]` | Finds what would stop a run. It first checks that `api.github.com`, and the Jira host where one is set, resolve. Where one doesn't, a line names it and your nameservers, and the checks that need it are skipped. It checks that each repo's checkout is trusted in Claude Code, and runs each repo's `preflight`, launches a real agent, which also shows a change in Claude Code that would fool one, and probes each model the pipelines name. It warns when the installed workshop is behind `main`, with the title of each commit it lacks and `workshop update`, which installs them. It lists the ticket writes in `pending.json` still being retried, and fails on one given up on. It lists the tickets still [quarantined](../how-to/send-work-back.md#a-ticket-that-keeps-failing), with why each run stopped. It warns (a passing line starting `warning:`) when the filesystem holding `/tmp`, or your Claude settings' temp folder, is over 80% full by inodes or by space, naming both figures, and suggests `CLAUDE_CODE_TMPDIR` where `/tmp` is held in memory. Its launch check also fails when the agent's transcript lacks the environment note with `scratchpadDirectory`, which the cleanup below reads. `--no-launch` skips the last two. `--probe` starts one haiku agent as a builder's step does (the run folder added, a prompt read from a file) and has it write a file, which costs one small turn. It also plants a hidden test and has the agent `cat` it, and fails where that isn't refused or the file's contents reach the agent. It reports the time to take the prompt and the turn, and fails with the screen on a trust prompt or plan mode. Run it after an upgrade of Claude Code or herdr. For a repo with [`auto_approve`](cost-and-trust.md#auto-approve-eligibility) on, it warns where marking a PR ready could merge it. With an [agent token](safety.md#a-token-that-cant-act-as-you) set, it checks that too |

A `<key>` can also be `repo/key`, as the board names runs, which you need when two repos each have a run with that key.

### JSON output

`status`, `needs-you`, `explain`, `list` and `stats` take `--json`, before or after their other words, and print one JSON object. A session that drives workshop reads these rather than the text, which changes its wording. The `operate-workshop` skill (see the root README) tells such a session which commands only read and which act for you. The field names are stable: new fields may be added, and none are renamed or removed.

Every run has the same fields wherever it appears: `repo`, `key`, `label`, `status`, `step`, `reason`, `held`, `pr`, `landed`, `branch`, `worktree`, `begun` and `your_turn`.

| Command | Top-level keys | Each entry |
|---|---|---|
| `status` | `runs`, `held`, `skipped` | `runs`: the run fields. `skipped`: ticket to reason |
| `needs-you` | `runs`, `dropped_merges` | `runs`: the run fields, `next` (what to do) and `choices`. `dropped_merges`: `pr` and `why` |
| `explain` | the run fields | Also `files`, `why`, `next`, `report`, `choices`, `left_alone`, `pane`, `agent`, `step_pane`, `step_agent`, `events` and `cost` |
| `list` | `repos` | Per repo: `ready` (keys) and `error` (empty unless a source failed). With [several sources](tickets.md#several-sources), `ready` still lists what the others have |
| `stats` | `tickets_finished`, `first_pass`, `first_pass_machine`, `cost_per_ticket`, `rounds_per_ticket`, `analysis`, `sent_back`, `interventions`, `retried_by_rule`, `stops`, `by_step`, `by_model`, `by_repo`, `by_ticket`, `merged_without_approval`, `watch_calls`, `findings`, `corrections`, `scores`, `risk_review` | `by_*`: name to `rounds`, `tokens_in`, `tokens_out`, `minutes`, `usd`, `unpriced`. `watch_calls`: repo to `ticks`, `calls`, `per_tick`, `fell_back`. `findings`: `by_kind`, `by_model` and `by_month`, each a name to `total`, `fixed`, `dropped`, `disputed`, `accepted`, `open`, `fixed_share`, `noise_share`. `scores`: scorer to `by_repo`, `by_model` (the step model) and `by_week`, each a name to `scored`, `passed`, `pass_share`, `mean_score`. `risk_review`: `rated` and `by_default`, each a rated risk to `compared`, `matched`, `too_low`, `too_high`, and `not_reviewed`, a count of tickets. `analysis`: `finished` and `cost_per_run`, for runs that ended in a report, which no ticket figure includes |

`choices` is `{"options": [{"label", "command", "words"}], "typed": {"label", "command"}}`: the commands that answer a stop. `cost` is `{"rounds": [{"step", "turns", "tokens_in", "tokens_out", "minutes", "usd"}], "total": {...}}`, with `usd` null where a round has no price. `stats --json` has the headline figures, the findings' outcomes, the scores and the rated risk against review's only. Shadow verdicts, outcomes by month, cache writes, setup tokens, peak context, the cost split and prepare cost by size are text only.

A `decide` run stopped as planned, at a gate, with a question or over its budget (see Cost). A `fix` run stopped because something went wrong. Neither counts towards `max_active`, so agents can keep starting tickets while your pile grows. `max_waiting` stops that: with that many items waiting on you, no new tickets or sweeps start, and the board says `held`. Reviews and replies you start yourself still run. It's off by default.

`max_open_prs`, in a repo's table, limits the PRs rather than your pile: while that many of the repo's delivery PRs are open and unmerged, drafts included, the timer starts none of its tickets, and `workshop status` says why. It's counted from workshop's run files, so a run still on its way to a PR doesn't count yet, and as many as `max_active` can start below the limit. Sweeps, reviews, replies, fixes and your own `workshop start` still run. It's off by default.
