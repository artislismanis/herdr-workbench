---
type: Reference
title: "Commands"
description: "Notes on the `workshop` commands, and the JSON the status commands print."
tags: ["commands", "cli", "json"]
status: draft
---
## Commands

A run agent is refused each command that acts for you: those under "Acts for the person" in the `operate-workshop` skill, but `follow-up`, and `talk`. It is also refused `herdr pane run`, `herdr pane send*` and `herdr agent prompt`. The Lead tab and `talk` sessions may run them, and a step can lift some for its own agent ([safety](safety.md)).

Commands that act on a run take the lock in the order they asked, `workshop advance` from an agent included. A command that has to wait says on stderr which command holds the lock, the ticket or PR it acts on, and for how long. Where the holder isn't known it says only that workshop is busy. A `workshop refresh` never goes ahead of a command that waits. A tick that finds the lock busy waits its turn for up to 3 minutes, then gives up quietly.

`workshop help` prints the commands and their arguments. `workshop <command> --help` or `-h` prints the forms of that command and does nothing else. It must be the first word after the command. `rerequest <url>` asks for a review again after changes or a lost approval. The notes below add what `help` does not say. A feature keeps its notes beside its file in [`features/`](../../plugins/workshop/workshop/features/).

### Feature files

A file in `features/` can hold any of these names:

- `COMMANDS` and `EVENTS`: a dict of name to `Command` or `Event`. Mark a command `reads=True` where it changes nothing, or acts for nobody but the agent that runs it. Run agents are [refused](safety.md#safety) the rest.
- `check_settings(table)`: checks the config table with the same name as the file. It returns what is wrong, or an empty string.
- `check_config(cfg)`: the same for the whole config, such as a setting in the table of each repo.
- `doctor(cfg)`: a list of results, printed after those of workshop.
- `consult(engine, cfg)`: work on each tick, outside the lock.
- `settle(engine, found)`: gets what `consult` returned, inside the lock. An empty return skips it.
- `tick_ended(engine, cfg)`: work at the end of each tick, inside the lock, once it has started what it can.
- `tick_last(engine, cfg, root)`: work after all else in a timed tick, outside the lock. `root` is the folder of the lock.
- `pr_opened(engine, run, work)`: work as a run opens its PR. Workshop calls it again for a new PR.
- `sent_back(engine, run, step, target, verdict)`: a verdict has sent the work from `step` back to `target`. It is `REJECTED` for your no.
- `prompt_added(engine, run, step)`: text to add to the end of the prompt of `step`, or an empty string.
- `turn_ended(engine, run, step)`: what to tell the agent before its step ends, or an empty string.
- `step_finished(engine, run, step)`: work once a step's agent has finished.
- `stats_lines(events)` and `stats_figures(events)`: lines for `workshop stats`, and a dict to add to its `--json`.

An error in a hook costs that feature alone. This holds for `consult`, `settle`, `tick_ended`, `tick_last`, `pr_opened`, `prompt_added`, `turn_ended`, `step_finished` and `sent_back`. Workshop prints it and logs `check_failed`. For `consult`, `settle`, `tick_ended` and `tick_last`, a repeat of an error is not logged. Workshop logs again when the message differs, or when it comes back after the hook has worked. An error in `doctor` is a failed result, and the rest still print. An error in `check_settings` or `check_config` stops most commands. Workshop prints the file and the error. `workshop doctor` carries on and shows a failed result. A file that won't import still stops `workshop` commands with its name.

### Starting work

`workshop rate`: Has an AI [add the size or risk label](../../plugins/workshop/workshop/features/rate.md) that a ticket lacks. A tick starts it too.

`workshop tick`: Moves every run on, then starts ready tickets while there's room. Those labelled [`priority`](tickets.md#putting-a-ticket-first) go first. It also fast-forwards the main checkout of each repo that is behind GitHub: see [Keep checkouts level](../how-to/run-on-a-schedule.md#keep-checkouts-level). With `install` in `[lead] act`, it [installs a new `main` of workshop](../../plugins/workshop/workshop/features/install.md) last.

`workshop start`: Starts the tickets you list now, in the order given. `--override` skips the last-editor check but not the one for [size and risk labels](tickets.md), and `--restart` redoes a ticket that already has a run, in the same worktree and workspace. Both apply to every ticket in the call. A restart sets the old plan aside and writes the brief again from the ticket. It stops an old agent that is mid-turn. It tells the planner to plan afresh. Each ticket takes its own turn at the lock. One that fails is named with its reason, the rest still start, and the command exits 1.

`workshop prepare`: Grills you on a ticket, then writes what you agreed to it. Words create the ticket first: see Backlog. Yours and the Lead tab's: other agents are denied it, as it rates the ticket as yours. [The command checks this too](safety.md#checks-where-the-act-happens), so a run agent can't get past with a script.

`workshop queue`: Adds the delivery label to a ticket, and makes the move in Jira. It queues the tickets split off from it too. It holds the Lead tab to [what the repo lets it queue](../../plugins/workshop/workshop/features/without_me.md).

`workshop follow-up`: Files a Jira ticket for work left out of a run: the first line of the file is the title, the rest the body. Lines under the title can set `parent: <key>` or `parent: none`, `size:` (a choice of `[jira] estimate`, else `S`, `M` or `L`), `risk:` (`low`, `medium` or `high`) and extra `labels:`. Where the repo has [`needs_labels`](tickets.md) on, it needs both a size and a risk. With no `parent:` line, it lands under the same parent as the ticket of the run. It is linked to that ticket and is not queued. Any agent you talk to runs it when you ask for a follow-up, as agents never see the Jira token.

`workshop refresh`: Reads ticket comments on stopped runs, and saves the backlog and PR snapshot, without starting anything new.

`workshop sweep`: Runs a sweep now: see [Maintain](../how-to/run-on-a-schedule.md#maintain).

`workshop schedule`: Shows, sets or stops the tick timer.

`workshop fix-ci`: Fixes the failing CI on your PR: see [Fixing CI on your PR](../how-to/review-a-pr.md#fixing-ci-on-your-pr).

`workshop fix-conflict`: Merges the base into your PR where the two clash: see [Keeping a PR green](../how-to/review-a-pr.md#keeping-a-pr-green).

### Reading runs

`workshop status`: Every run, plus what is skipped or held. `--json` prints it for scripts.

`workshop test-copy`: Makes a worktree at a commit for an agent to [try a merge in](../../plugins/workshop/workshop/features/leftovers.md#test-copies), and prints its folder.

`workshop explain`: One run in detail.

`workshop list`: The tickets each repo has ready.

`workshop focus`: [What needs action, worst first](../../plugins/workshop/workshop/features/focus.md), or `Nothing neglected`. `--top <repo>/<key>` sets the top item.

`workshop stats`: Tokens, cost, first-pass rates, send-backs, stops, the times you stepped in, the [minutes a slot stood free](../../plugins/workshop/workshop/features/slots.md) and the [clashes the file hold let through](../../plugins/workshop/workshop/features/plan_check.md). It counts [denied calls](../../plugins/workshop/workshop/features/denied.md) too, and [soft limit messages](../../plugins/workshop/workshop/features/soft_limit.md) by step. It lists [test minutes](../../plugins/workshop/workshop/features/test_minutes.md) by step. It compares rounds with and without a [design note](../../plugins/workshop/workshop/features/design_note.md). It covers all runs: see [Cost and trust](cost-and-trust.md). `--by-arm` splits each step on [trial](../../plugins/workshop/workshop/features/trial.md) by arm, and counts the bugs found after the review.

`workshop board`: Draws [the board](board.md). `prefix+shift+b` in herdr opens it in its own workspace.

`workshop finish`: Ends a review from its workspace, on `prefix+shift+u`: see [the board](board.md).

`workshop needs-you`: The runs the board lists under Needs you, and under Snoozed, as you asked for the full list: stopped ones, and ones waiting for you to finish, and what to do. A settled run, such as a helper waiting on a PR that has merged, is left out. Then each go on a merge that ended without you asking, with its PR and why, until the PR merges or closes or you go again. Then each [red base](../how-to/deploy.md#deploy), with the last merged PR that turned it red. Last comes [each open decision](../../plugins/workshop/workshop/features/asks.md) with its number.

`workshop decide`: Answers [a decision by its number](../../plugins/workshop/workshop/features/asks.md#answering-by-number).

`workshop ask`: Adds [a question from the Lead](../../plugins/workshop/workshop/features/asks.md#a-question-from-the-lead) to the list of open decisions, or drops one.

`workshop question-guard`: The hook that refuses the Lead tab [a question dialog while a run is live](../../plugins/workshop/workshop/features/question_guard.md).

`workshop status`: Lists each finished run that kept its worktree, with why. It lists each dropped run that kept its branch too. It also counts unpushed commits from reply and conflict runs, or says it can't.

`workshop review`: Opens a finished run in hunk, with the reviewer's notes on the diff. A run does this itself when its PR is ready.

`workshop pr-context`: Writes `pr-context.md` in the run folder: the checks, CI started by hand, every review thread and whether it's resolved, and the comments. Your self-review runs it, as agents can't read threads themselves.

`workshop answers`: Every answer you've given a run, newest first: see [The lead agent](lead-agent.md#the-lead-agent).

`workshop sample`: Saves one reading for the Usage tab. Its timer does this every 5 minutes, and once a day also looks whether the installed workshop is behind `main`.

### Answering a stop

`workshop approve` and `workshop reject`: Answers a gate. At the gate of an [analysis report](pipelines.md#analysis-tickets), places replace where it goes, split by `;`.

`workshop reject --to`: [Sends the work back](../how-to/send-work-back.md#sending-work-back) to a step you choose, at a gate or in your self-review.

`workshop answer`: Answers an agent's question. At a gate or a push decision, an option's label ("Push it", "Accept it") runs that option, and any other text is the typed answer, as `reject` with it as the note. `Waiting on data` at a `release` gate, or at checks left after the merge, moves the run to With people until you answer again. At a `ci` step that stopped while watching checks, it takes the PR's head as it is now and watches that. Where a fix stopped before its push because someone else had pushed, it merges the PR's head into the fix, pushes, and watches that.

`workshop apply-edit`: Applies the [diff to a protected file](../../plugins/workshop/workshop/features/protected_edit.md). It prints the diff in your terminal and asks for a yes. The card on the board opens it for you. Workshop refuses it from a Claude session.

`workshop resume`: Carries on a stopped run at the same step, with no note.

`workshop retry`: Runs a stopped step again. A note, if you give one, guides it. Where a talk has your yes and the write to the ticket failed, a retry with no note finishes that write from the saved report. With a note, the talk goes on, and nothing is written until your next yes. A retry accepts [changed hooks](safety.md#safety) only where it [counts as yours](../../plugins/workshop/workshop/features/without_me.md#how-workshop-knows-a-command-is-yours).

`workshop retry --to`: [Sends a stopped run back](../how-to/send-work-back.md#sending-work-back) to an earlier step, such as `acceptance-tests` from a `proof` stop.

`workshop rethink`: At a review's round cap, sends the run back to `implement` to build another way, with the open findings and what each round tried in its prompt. Short of the cap, it sends a run with a plan and no commit back to `tasks`. The run can be at work, stopped or at a gate. It sets the old plan aside and writes the brief again. Your note goes to the planner. Edits with no commit stay in the worktree. Short of the cap, it refuses a run with a commit. It also refuses a finished run or one on a PR.

`workshop pass`: Accepts a stopped agent or command step, or a `ci` step that stopped while watching checks, and moves on. At `proof` it also [passes the done lines](pipelines.md#pipelines) whose hidden test failed.

`workshop drop`: Ends a stopped run. Its worktree, local branch and workspace go, unless they [hold work](workflow.md#answering) or another run uses them.

`workshop tidy`: Tries again to remove the worktree and workspace of a landed or dropped run that kept them, and says why if it still keeps them. A dropped run goes by the same rule as `drop`, its local branch included. A merged run keeps its worktree too for [work `git status` can't see, or a branch outside `workshop/`](workflow.md#answering). If you removed the worktree yourself, it clears it from the run.

`workshop hold`: Puts a stopped run [on hold](../../plugins/workshop/workshop/features/hold.md) with a reason, so the tick leaves it alone. `workshop hold off` ends it.

`workshop note`: [Gives a run at work your guidance](../../plugins/workshop/workshop/features/note.md), and the run carries on. `--stop` ends its step and stops the run instead. Once there is a plan, `--no-done-line` or `--done-line` says whether the note changes a done line.

`workshop cause`: Tags why your latest self-review send-back came back, from `missed requirement`, `wrong approach`, `tests`, `scope`, `style or conventions`, `docs` and `other`, one or several. A word outside the list counts as `other`. With no cause, a cheap read of your note suggests one and prints the command that confirms it. The send-back never waits on this. `stats` counts the causes.

### Merging and PRs

`workshop ci`: Starts the repo's `ci_by_hand` command, or else its `ci` command, on the pushed head of the run's branch.

`workshop merge`: Merges your PRs one after another, as `M` on the board does, each only at commit `sha`, or else at the one its checks are read at. A word after a link that isn't a link is the sha for that PR. Each takes its own turn at the lock. One that fails is named with its reason, the rest still run, and the command exits 1. A draft named here is marked ready first, and waits for any check that starts, with the lock free for others meanwhile. A PR behind its base that [has to catch up](../how-to/deploy.md#deploy) is brought up to date first, and merges once its checks pass. Where the base requires checks, [only those hold the merge](../how-to/deploy.md#deploy), and one still running refuses it. The reply lists any other check still running. A [red base](../how-to/deploy.md#deploy) refuses the merge.

`workshop merge-cancel`: Ends the go that a merge is waiting on, such as a PR brought up to date and waiting for its checks. It says so, and exits 1 where the PR has none. For a layer of a GitHub stack, it ends the merge of the whole stack. The run that listed the PR is answered, and needs-you holds no notice, as you asked. The tick then leaves that PR alone until you give a new go ([landing from the tick](../../plugins/workshop/workshop/features/land.md)).

`workshop merge-after`: Sets what must be true before workshop merges the PR of the run, such as a build a design waits for. The detail on the board shows it, and `M` and `workshop merge` refuse until you clear it with no order. A merge on GitHub itself doesn't check it.

### The lead agent

`workshop decisions`: The standing decisions the lead agent proposes. `go` writes one to `workflow.md`, `no` stops it being proposed: see [The lead agent](lead-agent.md#the-lead-agent).

`workshop reconcile`: The notes proposed for the open parts of a workstream when another part merged or changed. `apply` adds the note to the ticket, `skip` leaves it: see [Reconcile on merge](lead-agent.md#reconcile-on-merge).

`workshop follow-ups`: The follow-up tickets the lead agent drafted from the findings of merged runs. `file` files each pick as a ticket that no queue holds, `skip` drops it for good: see [Follow-up tickets](lead-agent.md#follow-up-tickets).

`workshop workstream`: The workstream lead for the workstream a ticket is in: turn it on, with a cap in dollars (default 5) or off, or open a session briefed from the record: see [The workstream lead](lead-agent.md#the-workstream-lead).

### This machine

`workshop doctor [--no-launch] [--probe]`: Finds what would stop a run. It prints each result as it gets it. It checks four repos at once, so lines from different repos can mix. Launch checks then run one at a time. It prints the [profile table](pipelines.md#pipelines) once, as `profiles`. For each cell, that table has the line most often found among your repos. A repo with `pipeline` set is left out of that count, unless all have it. Under the name of each repo, it prints only the cells that differ. It lists herdr, `wt`, hunk and `gh` each with its path, version and the minimum in `pins`, and fails a herdr, `wt` or `gh` that is missing or older than its minimum, and a hunk older than its minimum. A missing hunk, or a version it can't read, only warns. It lists the three [scanners of the `security` step](pipelines.md#pipelines). `gitleaks` must be on your `PATH`. `zizmor` and `ruff` need `uvx`. Where one can't run, doctor adds a note and still passes. It then checks that `api.github.com`, and the Jira host where one is set, resolve. Where one doesn't, a line names it and your nameservers, and the checks that need it are skipped. It checks that each repo's checkout is trusted in Claude Code, and runs each repo's `preflight`, launches a real agent, which also shows a change in Claude Code that would fool one, and probes each model the pipelines name. It warns when the installed workshop is behind `main`, with the title of each commit it lacks and `workshop update`, which installs them. It lists the ticket writes in `pending.json` still being retried, and fails on one given up on. It lists the tickets still [quarantined](../how-to/send-work-back.md#a-ticket-that-keeps-failing), with why each run stopped. It warns (a passing line starting `warning:`) when the filesystem holding `/tmp`, or your Claude settings' temp folder, is over 80% full by inodes or by space, naming both figures, and suggests `CLAUDE_CODE_TMPDIR` where `/tmp` is held in memory. Its launch check also fails when the agent's transcript lacks the environment note with `scratchpadDirectory`, which the cleanup below reads. `--no-launch` skips the last two. `--probe` starts one haiku agent as a builder's step does (the run folder added, a prompt read from a file) and has it write a file, which costs one small turn. It also plants a hidden test and has the agent `cat` it, and fails where that isn't refused or the file's contents reach the agent. It reports the time to take the prompt and the turn, and fails with the screen on a trust prompt or plan mode. Run it after an upgrade of Claude Code or herdr. For each repo on GitHub it asks, with your login, whether a check is required on the base by a ruleset or by classic protection. With none, it warns that a red PR could merge, and fails where `merge = "admin"` is set, unless the checkout has no workflow files. A call it can't read warns that it can't tell. It also warns where GitHub keeps a branch after its PR merges, with the `gh repo edit` command that turns that off. Where GitHub gives no answer on the setting, it says it can't tell. Neither fails doctor. For a repo with [`auto_approve`](cost-and-trust.md#auto-approve-eligibility) on, it warns where marking a PR ready could merge it. With an [agent token](safety.md#a-token-that-cant-act-as-you) set, it checks that too. With a read-only token set, it checks that the token reads each repo and that GitHub refuses it a push, a label and a pull request, warns 14 days before it expires and where others can read its file, and fails the launch check, or `--probe` for a builder, where an agent holds the other kind's token. It warns where the read-only key is set without `agent_token_file`, as builders then use your full `gh` login. With a Lead token set, it checks that the token reads each repo and allows a push dry run, and warns 14 days before it expires and where others can read its file.

`workshop update`: Moves the installed clone to the tip of `main`, fast-forward only, and runs its `install.sh`. It then runs the new commit's `workshop doctor --no-launch` as a new process. If the install or the doctor fails, it resets the clone to the commit it came from with `git reset --keep`, installs that, says why, and exits non-zero. It reads the checks of the commit it will install, and installs that commit, not a later one. It records the commit it installed, in full, once the doctor passes, and compares `main` with that record, so an update cut off by Ctrl+C or a kill is installed again by the next run, and the daily look and `workshop doctor` count the commits after that record as not installed, so the board offers `u`. It counts as nothing to update only where the clone is at `main` too. Before the merge it saves the commit to go back to and the commit it tries, where there is no record the commit the clone is on. A failed update goes back to that saved commit where the clone sits on a cut-off commit, so it never goes back to one whose doctor never ran. A copy with no record counts as installed at its commit only if `install.sh --check` passes. A clone pulled and installed by hand shows as behind until the next update records it. A command that exits non-zero, silent or not, counts as failed. It holds the lock from the first check to the end and never waits for it. Any command that gets the lock after the update changed the code on disk does nothing and leaves the work to the next tick or run. The exception is the record of an act already done, such as a review posted to GitHub, which always runs. It refuses, with the reason on stderr and nothing changed, when: another checkout runs it, the clone is detached, on another branch or has local changes (an untracked file counts), `main` has commits of its own, a tick or another command holds the lock, an agent of any run not done is working or blocked, or `herdr` can't say, a check on `main` is red or running, or there are no checks. A failed update job of Dependabot [doesn't count as a check](../how-to/deploy.md). Alone, it leaves no checks. With nothing to update it says so and installs nothing. Start it yourself, or press `u` on the board. The `sample` timer and the agents never start it. With `install` in `[lead] act`, [the tick installs too, by its own rules](../../plugins/workshop/workshop/features/install.md). Reopen the board after, as it runs the old code. `workshop update` loads no feature file. A broken one can't stop you installing the fix.

`workshop reset-auto <repo> <source>`: Starts a source's [auto-approve record](cost-and-trust.md#auto-approve-eligibility) again, such as after a revert. Yours alone: every agent is denied it.

`workshop suite -- <command>`: Runs a full test suite when no other one is running on this machine. Passes on its output and exit code. The line is one for every repo and worktree, in `~/.local/state/workshop-suite`. The wait can be long, so run it in the background where the caller has a time limit. The `qa` step waits in the same line, and its time limit starts when its turn does. A full `./lint.sh` waits too, and `./lint.sh <files>` and a run of named test files don't. The `test` and `preflight` commands of a repo don't either. If the running suite starts `workshop suite` again, that one runs at once. The line is free once the command ends, even if workers it started still run.

`workshop suite` checks how a command starts. It takes these starts:

- `pytest`, `bats`, `npx`, `uvx` or `./lint.sh`
- `npm test`, `npm run`, `uv run` or `poetry run`
- `python -m pytest` or `python -m unittest`, where `python` can be a path or a version such as `python3.12`
- `bash` or `sh`, then at once the path of a script, which holds a `/` or a `.`. A flag before the path is refused, as in `bash -e ci.sh`

It refuses any other start with exit code 2 and lists these. Put a suite such as `cargo test` in a script and run that with `bash`. It reads nothing after the start, so any flag or test filter gets through. [Deny rules on `uv run` and `uvx`](safety.md#what-an-agent-is-kept-from) apply after `workshop suite` too. Those rules can't see inside a script.

`workshop suite` stops a command that makes no progress for 3 minutes. The wait in line does not count. No progress means two things at once, for the command and every process under it. They write nothing, and they use less than 1% of one core. `workshop suite` also stops a command that has had the line for 45 minutes, busy or not. `qa` has no such limit. It has [its own time limit](../how-to/write-a-qa-command.md#writing-a-qa-command).

Either stop ends only the command and the processes under it. The command you pass ends at once, so its own traps do not run. Each process under it gets up to 30 seconds to clean up. The traps of a `qa` command do run. The exit code is 192, with one line on stderr that says why. At a shell prompt, you see a paused job and exit code 147 instead. The command ends all the same. The event `suite_hung` holds the run, the program, the seconds it had the line and which limit it passed. A command that waits in silence on a remote service looks hung. Set `WORKSHOP_SUITE_IDLE` to more seconds for one of those, or to 0 to turn this stop off. `WORKSHOP_SUITE_LIMIT` sets the total limit in seconds. At 0 there is none.

A `<key>` can also be `repo/key`, as the board names runs, which you need when two repos each have a run with that key.

### JSON output

`status`, `needs-you`, `explain`, `list` and `stats` take `--json`, before or after their other words, and print one JSON object. A session that drives workshop reads these rather than the text, which changes its wording. The `operate-workshop` skill (see the root README) tells such a session which commands only read and which act for you. The field names are stable: new fields may be added, and none are renamed or removed.

Every run has the same fields wherever it appears: `repo`, `key`, `label`, `status`, `step`, `reason`, `held`, `pr`, `landed`, `branch`, `worktree`, `begun`, `your_turn`, `waits_on`, `held_since`, `hold_reason` and `unread_note`.

| Command | Top-level keys | Each entry |
|---|---|---|
| `status` | `runs`, `held`, `skipped`, `kept`, `unpushed`, `suite`, `suite_waits`, `copies` | `runs`: the run fields. `skipped`, `kept` and `unpushed`: ticket or run to a line of text. A `kept` line starts with the worktree path, or the branch where no worktree is left. `suite`: the `command` that has the line for full test suites, its `folder`, `run` and `since`, or empty. `suite_waits`: each `qa` that waits in that line, with its `run` and `since`. `behind` is the run or folder that has the line and `command` is what that one runs. Both are empty where nothing has it. `copies`: the folder of each [test copy](../../plugins/workshop/workshop/features/leftovers.md#test-copies) that stays, mapped to the reason |
| `needs-you` | `decisions`, `runs`, `dropped_merges`, `red_bases` | `decisions`: `number`, `kind` (`stop`, `gate`, `talk`, `draft`, `merge` or `lead`), `ref`, `ask`, `why_now`, `options` (each a `number` and `text`), `recommendation` (`option` and `why`), `holds_up`, `since`, `choice` and `your_key`. `runs`: the run fields, `next` (what to do) and `choices`. `dropped_merges`: `pr` and `why`. `red_bases`: `pr` and `why`, for the last red merge on each base |
| `explain` | the run fields | Also `files`, `why`, `next`, `report`, `choices`, `left_alone`, `passed_lines` (each a `line` and your `note`), `left_out` (each a `run`, `path` and `why`), `design_note` (`by`, `round` and `text`, or empty: see [design note](../../plugins/workshop/workshop/features/design_note.md)), `pane`, `agent`, `step_pane`, `step_agent`, `events` and `cost` |
| `list` | `repos` | Per repo: `ready` (keys) and `error` (empty unless a source failed). With [several sources](tickets.md#several-sources), `ready` still lists what the others have |
| `stats` | `tickets_finished`, `first_pass`, `first_pass_machine`, `cost_per_ticket`, `rounds_per_ticket`, `analysis`, `sent_back`, `send_back_causes`, `send_backs_per_merged`, `interventions`, `retried_by_rule`, `stops`, `by_step`, `by_model`, `by_repo`, `by_ticket`, `merged_without_approval`, `watch_calls`, `findings`, `corrections`, `scores`, `risk_review`, `free_slots`, `denied`, `clashes`, `design_note`, `soft_limit_by_step`, `test_minutes_by_step`, `security_rounds` | `security_rounds`: `before` and `after`, each with `runs`, `rounds` and `per_run`. `after` holds the runs where `security` reads before any work goes back. `rounds` counts the send-backs of `security` alone. `per_run` is null with no runs. `test_minutes_by_step`: step to `minutes` and `calls` ([test minutes](../../plugins/workshop/workshop/features/test_minutes.md)). `design_note`: `with_note` and `without_note`, each `rounds` and `sent_back_again` ([design note](../../plugins/workshop/workshop/features/design_note.md)). `clashes`: `total` and `wrong_list` ([plan check](../../plugins/workshop/workshop/features/plan_check.md)). `denied`: a list of `kind`, `tool`, `step` and `calls`, most first ([denied calls](../../plugins/workshop/workshop/features/denied.md)). `free_slots`: day to `empty`, in minutes, and `held`, a reason to its minutes ([free slots](../../plugins/workshop/workshop/features/slots.md)). `by_*`: name to `rounds`, `tokens_in`, `tokens_out`, `minutes`, `usd`, `unpriced`. `watch_calls`: repo to `ticks`, `calls`, `per_tick`, `fell_back`. `findings`: `by_kind`, `by_model` and `by_month`, each a name to `total`, `fixed`, `dropped`, `disputed`, `accepted`, `open`, `fixed_share`, `noise_share`. `scores`: scorer to `by_repo`, `by_model` (the step model) and `by_week`, each a name to `scored`, `passed`, `pass_share`, `mean_score`. `risk_review`: `rated` and `by_default`, each a rated risk to `compared`, `matched`, `too_low`, `too_high`, and `not_reviewed`, a count of tickets. `send_back_causes`: source (`self-review`, `ai-review`, `copilot`) to cause to count, with `unset` for send-backs with no cause. `send_backs_per_merged`: the Monday of each week of merges, as `YYYY-MM-DD` in UTC, to `merged`, `send_backs` and `per_ticket` (see [Cost and trust](cost-and-trust.md)). `analysis`: `finished` and `cost_per_run`, for runs that ended in a report, which no ticket figure includes |

`choices` is `{"options": [{"label", "command", "words"}], "typed": {"label", "command"}}`: the commands that answer a stop. `cost` is `{"rounds": [{"step", "turns", "tokens_in", "tokens_out", "minutes", "usd"}], "total": {...}}`, with `usd` null where a round has no price. `stats --json` has the headline figures, the findings' outcomes, the scores and the rated risk against review's only. `stats --by-arm --json` has only the figures by arm. Shadow verdicts, outcomes by month, cache writes, setup tokens, peak context, the cost split and prepare cost by size and by sub-topic depth are text only.

A `decide` run stopped as planned, at a gate, with a question or over its budget (see Cost). A `fix` run stopped because something went wrong. Neither counts towards `max_active`, so agents can keep starting tickets while your pile grows. `max_waiting` stops that: with that many items waiting on you, no new tickets or sweeps start, and the board says `held`. Reviews and replies you start yourself still run. It's off by default.

While the load on the machine is above `max_load`, no new tickets or sweeps start. The PR watch starts no fixes then either. Independent reviews wait too, and so do the replies to what they find. The load is the average over the last minute. `workshop status` says so on one line, `held new tickets`, and the board on its bottom line. Runs under way and your own `workshop start` go on. It's off by default.

`max_open_prs`, in a repo's table, limits the PRs rather than your pile: while that many of the repo's delivery PRs are open and unmerged, drafts included, the timer starts none of its tickets, and `workshop status` says why. It's counted from workshop's run files, so a run still on its way to a PR doesn't count yet, and as many as `max_active` can start below the limit. Sweeps, reviews, replies, fixes and your own `workshop start` still run. It's off by default.

`overlap_waits_for`, in a repo's table, holds back a queued ticket whose plan names the same part as a started delivery. The [`FILES:` line](pipelines.md#pipelines) says how a plan names a part. A bare path is the whole file, and so is each entry of a design talk's list. With `"merge"`, the ticket waits until that PR merges. With `"pr"`, the default, it waits until the PR opens, drafts included. A ticket gets its list of files from its design talk, and a started run from its talk, else the `FILES:` line of its `tasks` step. A ticket with no talk list starts, and lists its files at `tasks`. If another run is building a part it names, or listed it first and waits too, it waits there with no slot held. It goes on by itself once that PR merges or opens, and `workshop pass` ends the wait. The pass covers the runs it waits for at that time. It lasts until `tasks` writes a new plan. Take a run at a gate after `tasks`. While it has no code, it holds nothing. No run waits for it, started or queued. Once you approve it, it keeps its old place in line. It also waits for any run already building the same parts. A design talk makes no difference. A run has code once its branch is past the base. An open edit counts too. Where git can't say, the run counts as having code. A new plan from `tasks` is checked for shared parts too and keeps its place in line. A run stopped for you holds nothing after an hour, started or queued. Stopped means parked or at a gate. The rule applies to `priority` runs too. It also applies with `"merge"`. The hour counts from the latest stop. The run holds again once you answer it or it runs. A dropped or closed run holds nothing, and neither do reviews, replies, fixes, sweeps, talks or analysis runs. A ticket never waits on the runs below it in its stack, and a run that waits after `tasks` skips the ones above it too. `workshop status` and the Backlog give the run it waits for and the shared path or part. For a started run, `workshop explain` and the board give them too. Your own `workshop start` skips the check at the start, but a ticket with no talk list still waits after `tasks`.

`never_holds`, in a repo's table, lists files and parts that never hold a run, such as `["store.py#Run", "docs/**"]`. An entry with no folder matches that file name in any folder. One with a folder counts from the repo root, and a folder ends in `/`. In a pattern, `**` crosses folders and `*` stays in one name. An entry for `store.py#Run` covers `Run.pr` too. Name a whole file to cover each of its parts. Two runs that share any other part still wait. An entry for one part has no effect where both runs list the whole file. They still wait.

`workshop explain` names each shared part that held nothing. It gives the other run and the reason. In JSON this is `left_out`: a list of `run`, `path` and `why`, where `why` is `listed`, `new` or `stopped`. `listed` means the path matches `never_holds`. `new` means the other run only adds that [field or row](pipelines.md#pipelines) to a class or dict. `stopped` means the other run had been stopped for an hour.

Until a started run leaves `implement`, the parts in its plan can hold others. A run at a gate with no code is the exception above. After that, only the parts its branch changes can, whatever either list named. This stays true if a later step sends the run back. A new commit is seen at the next look. Uncommitted work brings the plan back, as do new files. The committed parts still count with it. A branch with no change past its base also brings the plan back, as after a stash of all its work. In Python and shell, a changed import or blank line is no part. So runs that change only those don't hold each other. A checkout that is off the branch of its run also brings the plan back. Where the diff can't be read, `check_failed` says why. The plan then counts, plus any parts read before. The same rule picks the parts of the run that waits. A failed read is tried again at the next tick. The git calls that check a checkout have a time limit. The reason says `has changed` for a diff and `plans to change` for a plan.

Before a ticket starts, a tick checks the pipeline, prompts and git identity of its repo. One that can't start doesn't stop the others. Workshop tries it again each tick. `workshop status` and the Backlog say why.

A ticket labelled `priority` starts before the others and goes ahead of shared files. See [Putting a ticket first](tickets.md#putting-a-ticket-first). `workshop status` lists a run waiting on files as `held` and says how long. In JSON, `waits_on` is the key it waits for. `held_since` is the start of the wait, in seconds since 1970. A run that waits on no files has `""` and `0.0`. The `held` field is separate.
