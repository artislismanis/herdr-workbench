---
type: Reference
title: "Commands"
description: "Notes on the `workshop` commands, and the JSON the status commands print."
tags: ["commands", "cli", "json"]
status: draft
---
## Commands

A run agent is refused each command that acts for you: those under "Acts for the person" in the `use-workshop` skill, but `follow-up`, and `talk`. It is also refused `herdr pane run`, `herdr pane send*` and `herdr agent prompt`. The Principal and `talk` sessions may run them, and a step can lift some for its own agent ([safety](safety.md)).

Commands that act on a run take the lock in the order they asked, `workshop advance` from an agent included. A command that has to wait says on stderr which command holds the lock, the work item or PR it acts on, and for how long. Where the holder isn't known it says only that workshop is busy. A `workshop refresh` never goes ahead of a command that waits. A tick that finds the lock busy waits its turn for up to 3 minutes, then gives up quietly.

`workshop help` prints the commands and their arguments. `workshop <command> --help` or `-h` prints the forms of that command and does nothing else. It must be the first word after the command. `rerequest <url>` asks for a review again after changes or a lost approval. The notes below add what `help` does not say. They leave out each command from a [feature file](#feature-files). Its notes are on the page beside that file, in [`features/`](../../plugins/workshop/workshop/features/).

### Feature files

A file in `features/` can hold any of these names:

- `COMMANDS` and `EVENTS`: a dict of name to `Command` or `Event`. Mark a command `reads=True` where it changes nothing, or acts for nobody but the agent that runs it. Run agents are [refused](safety.md#safety) the rest. Two more marks are off by default, and [the next section](#marks-on-a-feature-command) has them.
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
- `step_passed(engine, run, step)`: work when you pass a stopped step by hand.
- `stats_lines(events)` and `stats_figures(events)`: lines for `workshop stats`, and a dict to add to its `--json`.

An error in a hook costs that feature alone. This holds for `consult`, `settle`, `tick_ended`, `tick_last`, `pr_opened`, `prompt_added`, `turn_ended`, `step_finished`, `step_passed` and `sent_back`. Workshop prints it and logs `check_failed`. For `consult`, `settle`, `tick_ended` and `tick_last`, a repeat of an error is not logged. Workshop logs again when the message differs, or when it comes back after the hook has worked. An error in `doctor` is a failed result, and the rest still print. An error in `check_settings` or `check_config` stops most commands. Workshop prints the file and the error. `workshop doctor` carries on and shows a failed result. A file that won't import still stops `workshop` commands with its name.

### Marks on a feature command

A new command needs its file in `features/` and a page beside it. It needs no edit to `__main__.py` or to this page.

- `json=True`: the command takes `--json`. You can type the flag anywhere after the name. The command gets it as its last word. The flag never counts as one of the words the command needs.
- `names_run=True`: the first word is a work item or a PR. The message about the lock then has that word in it. Leave the mark off where a person types free text there.

Without `json=True`, `--json` stays where you typed it, like any other word.

### Starting work

`workshop tick`: Moves every run on, then starts ready work items while there's room. Those labelled [`priority`](work-items.md#putting-a-work-item-first) go first. It also fast-forwards the main checkout of each repo that is behind GitHub: see [Keep checkouts level](../how-to/run-on-a-schedule.md#keep-checkouts-level). With `install` in `[lead] act`, it [installs a new `main` of workshop](../../plugins/workshop/workshop/features/install.md) last.

`workshop start`: Starts the work items you list now, in the order given. `--over-cap` skips the last-editor check but not the one for [size and risk labels](work-items.md), and `--restart` redoes a work item that already has a run, in the same worktree and workspace. Both apply to every work item in the call. A restart sets the old plan aside and writes the brief again from the work item. It stops an old agent that is mid-turn. It tells the planner to plan afresh. Each work item takes its own turn at the lock. One that fails is named with its reason, the rest still start, and the command exits 1.

`workshop prepare`: Grills you on a work item, then writes what you agreed to it. Words create the work item first: see Backlog. Yours and the Principal's: other agents are denied it, as it rates the work item as yours. [The command checks this too](safety.md#checks-where-the-act-happens), so a run agent can't get past with a script.

`workshop follow-up`: Files a Jira work item for work left out of a run: the first line of the file is the title, the rest the body. Lines under the title can set `parent: <key>` or `parent: none`, `size:` (a choice of `[jira] estimate`, else `S`, `M` or `L`), `risk:` (`low`, `medium` or `high`) and extra `labels:`. Where the repo has [`needs_labels`](work-items.md) on, it needs both a size and a risk. With no `parent:` line, it lands under the same parent as the work item of the run. It is linked to that work item and is not queued. Any agent you talk to runs it when you ask for a follow-up, as agents never see the Jira token.

`workshop refresh`: Reads work item comments on stopped runs, and saves the backlog and PR snapshot, without starting anything new. It also asks GitHub for a new [shared read of the open PRs](../../plugins/workshop/workshop/features/github_limit.md#one-read-of-the-open-prs-serves-focus-and-the-tick).

`workshop sweep`: Runs a sweep now: see [Maintain](../how-to/run-on-a-schedule.md#maintain).

`workshop schedule`: Shows, sets or stops the tick timer.

`workshop fix-ci`: Fixes the failing CI on your PR: see [Fixing CI on your PR](../how-to/review-a-pr.md#fixing-ci-on-your-pr).

`workshop fix-conflict`: Merges the base into your PR where the two clash: see [Keeping a PR green](../how-to/review-a-pr.md#keeping-a-pr-green).

### Reading runs

`workshop explain`: One run in detail.

`workshop list`: The work items each repo has ready.

`workshop board`: Draws [the board](board.md). `prefix+shift+b` in herdr opens it in its own workspace.

`workshop finish`: Ends a review from its workspace, on `prefix+shift+u`: see [the board](board.md).

`workshop needs-you`: The full list, so it has the runs under Needs you, Merging by itself, On hold and Snoozed: stopped ones, and ones waiting for you to finish, and what to do. A settled run, such as a helper waiting on a PR that has merged, is left out. Then each go on a merge that ended without you asking, with its PR and why, until the PR merges or closes or you go again. Then each [red base](../how-to/deploy.md#deploy), with the last merged PR that turned it red. Last comes [each open decision](../../plugins/workshop/workshop/features/asks.md) with its number.

`workshop review`: Opens a finished run in hunk, with the reviewer's notes on the diff. A run does this itself when its PR is ready.

`workshop pr-context`: Writes `pr-context.md` in the run folder: the checks, CI started by hand, every review thread and whether it's resolved, and the comments. Your review runs it, as agents can't read threads themselves.

`workshop answers`: Every answer you've given a run, newest first: see [The Operator](operator.md#the-operator).

`workshop sample`: Saves one reading for the Usage tab. Its timer does this every 5 minutes, and once a day also looks whether the installed workshop is behind `main`.

### Answering a stop

Each kind of stop takes the commands that fit it:

| Kind of stop | Commands |
| --- | --- |
| A gate | `approve`, `send-to` |
| A gate that names no step for a change | `approve`, `send-to` |
| A question | `answer` |
| A question a review asks before it ends | `answer`, `send-to` |
| A question a step ends with | `answer`, `retry`, `override`, `send-to` |
| A prompt in the pane of the agent | `retry`, `override`, `send-to` |
| A failure | `retry`, `override`, `send-to` |
| A diff to a protected file | `apply-edit`, `retry`, `override`, `send-to` |
| A page that waits to be published | `published`, `retry`, `send-to` |

Of `approve`, `send-to`, `answer`, `retry` and `override`, workshop refuses any the row lacks. It changes nothing and prints the commands that fit. The board, the cards and `/ai` comments go by the same table, which is `FITS` in `stops.py`.

A row is the most a stop takes. Workshop leaves out `override` where a pass by hand can't take the step. A gate that names no step takes `send-to` with a note alone. At any other stop, workshop leaves out `send-to` where no step can be named, such as at a second check. A run that waits at a gate can't take `retry`. If no command is left, use `drop`.

- The kind comes from the state, step and [reason code](run-files.md#what-reads-the-reason-code) of the run, never from the text of the stop.
- A stopped agent step with the code `question` is one of two kinds. Where the step was still under way, it is a prompt in the pane. Else the step ended with a question. Any other run with `stop` in `held_as` is a failure.
- A step over its budget is a failure too. So is a wait that no agent can read an answer to.
- A question counts as one a review asks only where that review can send work to the build. A gate names no step for a change where the pipeline sets none.
- Every other command keeps its own rules, such as `drop`, `talk`, `hold` and `rethink`.

`approve`, `send-to`, `answer`, `retry`, `override` and `merge-listed` check the stop again under the lock. So does `decide`. If the run has moved, they send nothing and say so. [An answer lands on one stop](../../plugins/workshop/workshop/features/asks.md#an-answer-lands-on-one-stop) says what counts as moved and what the board checks.

`workshop approve`: Says yes at a gate. At the gate of an [analysis report](pipelines.md#analysis-work-items), places replace where it goes, split by `;`. At the gate of a plan, you can add the words of [the option the plan is built on](../../plugins/workshop/workshop/features/gate_pick.md#your-pick-goes-to-the-next-agents). The label of an option that says yes, such as `Start building`, works as a bare `approve`. At a `release` gate you can also give `Waiting on data`. The same goes for checks left after the merge. The run then moves to With people until you approve it. Any other words approve nothing. Two options can differ only in a capital or an end mark. Type one letter for letter to pick it. Words that fit both a yes and a no count as the no. `send-to`, `decide`, the board and the question box read your words the same way.

`workshop send-to <key> <step> "<note>"`: [Moves a run to a step you choose](../how-to/send-work-back.md#sending-work-back). It sends work back from a gate, a stop or your review. It also [sends a stopped run on](../how-to/send-work-back.md#sending-a-stopped-run-on) to a later step. A refused step changes nothing, and the message says why.

`workshop send-to <key> "<note>"`: Says no at a gate that names no step for a change. Put the note in quotes. The run stops with your note. A sweep proposal is different. There `n` skips it for good. Any other note guides the agent.

`workshop answer`: Answers an agent's question. Where the step ended with the question, it starts again with your words in its prompt. An agent still in its pane gets them there, unless [a prompt is up](#a-prompt-in-the-pane). If another step has to run first, your words wait for the step that asked. Every gate refuses it, and the message gives the `approve` or `send-to` for your words.

`workshop resume`: Carries on a stopped run at the same step, with no note.

`workshop retry`: Runs a stopped step again. A note, if you give one, guides it. Where a `ci` step stopped because someone else pushed, it takes the PR's head as it is and watches its checks. If the fix hasn't been pushed, workshop first merges that head into it and pushes. Where a talk has your yes and the write to the work item failed, a retry with no note finishes that write from the saved report. With a note, the talk goes on, and nothing is written until your next yes. A retry accepts [changed hooks](safety.md#safety) only where it [counts as yours](../../plugins/workshop/workshop/features/without_me.md#how-workshop-knows-a-command-is-yours).

`workshop rethink`: At a review's round cap, sends the run back to `build` to build another way, with the open findings and what each round tried in its prompt. Short of the cap, it sends a run with a plan and no commit back to `tasks`. The run can be at work, stopped or at a gate. It sets the old plan aside and writes the brief again. Your note goes to the planner. Edits with no commit stay in the worktree. Short of the cap, it refuses a run with a commit. It also refuses a finished run or one on a PR.

`workshop override`: Accepts a stopped agent or command step, or a `ci` step that stopped while watching checks, and moves on. At `proof` it also [passes the done lines](pipelines.md#pipelines) whose hidden test failed.

`workshop drop`: Ends a stopped run. Its worktree, local branch and workspace go, unless they [hold work](workflow.md#answering) or another run uses them.

`workshop tidy`: Tries again to remove the worktree and workspace of a landed or dropped run that kept them, and says why if it still keeps them. A dropped run goes by the same rule as `drop`, its local branch included. A merged run keeps its worktree too for [work `git status` can't see, or a branch outside `workshop/`](workflow.md#answering). If you removed the worktree yourself, it clears it from the run.

`workshop cause`: Tags why your latest your-review send-back came back, from `missed requirement`, `wrong approach`, `tests`, `scope`, `style or conventions`, `docs` and `other`, one or several. A word outside the list counts as `other`. With no cause, a cheap read of your note suggests one and prints the command that confirms it. The send-back never waits on this. `stats` counts the causes.

### A prompt in the pane

An agent can be at a prompt in its pane, such as one for a permission. herdr then passes on none of your words. Workshop looks for that first. It refuses your `answer`, `retry` or comment and saves nothing.

- Where the prompt stopped the run, answer it in the pane. The run carries on once the agent finishes, unless it is on hold.
- At any other stop, answer the prompt in the pane. Then send your words again.
- A `retry` that starts a new agent is taken, and that agent gets your note. While an answer is queued, workshop still refuses a `retry` to the agent at the prompt.
- An answer already on its way, such as a queued one, is kept. The run stops at the prompt. Once you answer it and the agent finishes, workshop sends the answer.
- An offer to teach auto mode doesn't count, as workshop closes it.

### Merging and PRs

`workshop ci`: Starts the repo's `ci_by_hand` command, or else its `ci` command, on the pushed head of the run's branch.

`workshop merge`: Merges your PRs one after another, as `M` on the board does, each only at commit `sha`, or else at the one its checks are read at. A word after a link that isn't a link is the sha for that PR. Each takes its own turn at the lock. One that fails is named with its reason, the rest still run, and the command exits 1. A draft named here is marked ready first. The command then ends, and the reply says the merge waits for its checks. Workshop [looks again](../../plugins/workshop/workshop/features/merge_wait.md) after 90 seconds, then merges it once nothing holds it. `merge-listed` waits the same way, and answers its run once the merge ends. A PR behind its base that [has to catch up](../how-to/deploy.md#deploy) is brought up to date first, and merges once its checks pass. Where the base requires checks, [only those hold the merge](../how-to/deploy.md#deploy), and one still running refuses it. The reply lists any other check still running. A [red base](../how-to/deploy.md#deploy) refuses the merge.

`workshop merge-cancel`: Ends the go that a merge is waiting on, such as a PR brought up to date and waiting for its checks. It says so, and exits 1 where the PR has none. For a layer of a GitHub stack, it ends the merge of the whole stack. The run that listed the PR is answered, and needs-you holds no notice, as you asked. The tick then leaves that PR alone until you give a new go ([landing from the tick](../../plugins/workshop/workshop/features/land.md)).

`workshop merge-after`: Sets what must be true before workshop merges the PR of the run, such as a build a design waits for. The detail on the board shows it, and `M` and `workshop merge` refuse until you clear it with no order. A merge on GitHub itself doesn't check it.

### The Operator

`workshop decisions`: The standing decisions the Operator proposes. `go` writes one to `workflow.md`, `no` stops it being proposed: see [The Operator](operator.md#the-operator).

`workshop reconcile`: The notes proposed for the open parts of a workstream when another part merged or changed. `apply` adds the note to the work item, `skip` leaves it: see [Reconcile on merge](operator.md#reconcile-on-merge).

`workshop follow-ups`: The follow-up work items the Operator drafted from the findings of merged runs. `file` files each pick as a work item that no queue holds, `skip` drops it for good: see [Follow-up work items](operator.md#follow-up-work-items).

`workshop workstream`: The Lead for the workstream a work item is in: turn it on, with a cap in dollars (default 5) or off, or open a session briefed from the record: see [The Lead](operator.md#the-lead).

### This machine

`workshop doctor [--no-launch] [--probe]`: Finds what would stop a run. It prints each result as it gets it. It checks four repos at once, so lines from different repos can mix. Launch checks then run one at a time. It prints the [profile table](pipelines.md#pipelines) once, as `profiles`. For each cell, that table has the line most often found among your repos. A repo with `pipeline` set is left out of that count, unless all have it. Under the name of each repo, it prints only the cells that differ. It lists herdr, `wt`, hunk and `gh` each with its path, version and the minimum in `pins`, and fails a herdr, `wt` or `gh` that is missing or older than its minimum, and a hunk older than its minimum. A missing hunk, or a version it can't read, only warns. It lists the three [scanners of the `security` step](pipelines.md#pipelines). `gitleaks` must be on your `PATH`. `zizmor` and `ruff` need `uvx`. Where one can't run, doctor adds a note and still passes. It then checks that `api.github.com`, and the Jira host where one is set, resolve. Where one doesn't, a line names it and your nameservers, and the checks that need it are skipped. It checks that each repo's checkout is trusted in Claude Code, and runs each repo's `preflight`, launches a real agent, which also shows a change in Claude Code that would fool one, and probes each model the pipelines name. It warns when the installed workshop is behind `main`, with the title of each commit it lacks and `workshop update`, which installs them. It lists the work item writes in `pending.json` still being retried, and fails on one given up on. It lists the work items still [quarantined](../how-to/send-work-back.md#a-work-item-that-keeps-failing), with why each run stopped. It warns (a passing line starting `warning:`) when the filesystem holding `/tmp`, or your Claude settings' temp folder, is over 80% full by inodes or by space, naming both figures, and suggests `CLAUDE_CODE_TMPDIR` where `/tmp` is held in memory. Its launch check also fails when the agent's transcript lacks the environment note with `scratchpadDirectory`, which the cleanup below reads. `--no-launch` skips the last two. `--probe` starts one haiku agent as a builder's step does (the run folder added, a prompt read from a file) and has it write a file, which costs one small turn. It also plants a hidden test and has the agent `cat` it, and fails where that isn't refused or the file's contents reach the agent. It reports the time to take the prompt and the turn, and fails with the screen on a trust prompt or plan mode. Run it after an upgrade of Claude Code or herdr. For each repo on GitHub it asks, with your login, whether a check is required on the base by a ruleset or by classic protection. With none, it warns that a red PR could merge, and fails where `merge = "admin"` is set, unless the checkout has no workflow files. A call it can't read warns that it can't tell. It also warns where GitHub keeps a branch after its PR merges, with the `gh repo edit` command that turns that off. Where GitHub gives no answer on the setting, it says it can't tell. Neither fails doctor. For a repo with [`auto_approve`](cost-and-trust.md#auto-approve-eligibility) on, it warns where marking a PR ready could merge it. With an [agent token](safety.md#a-token-that-cant-act-as-you) set, it checks that too. With a read-only token set, it checks that the token reads each repo and that GitHub refuses it a push, a label and a pull request, warns 14 days before it expires and where others can read its file, and that git uses it. With any token set, the launch check, or `--probe` for a builder, fails where the agent holds a token in its environment. It fails too where `gh` or `git` there would use the wrong one. It warns where the read-only key is set without `agent_token_file`, as builders then use your full `gh` login. With a Principal token set, it checks that the token reads each repo and allows a push dry run, and warns 14 days before it expires and where others can read its file.

`workshop update`: Moves the installed clone to the tip of `main`, fast-forward only, and runs its `install.sh`. It then runs the new commit's `workshop doctor --no-launch` as a new process. If the install or the doctor fails, it resets the clone to the commit it came from with `git reset --keep`, installs that, says why, and exits non-zero. It reads the checks of the commit it will install, and installs that commit, not a later one. It records the commit it installed, in full, once the doctor passes, and compares `main` with that record, so an update cut off by Ctrl+C or a kill is installed again by the next run, and the daily look and `workshop doctor` count the commits after that record as not installed, so the board offers `u`. It counts as nothing to update only where the clone is at `main` too. Before the merge it saves the commit to go back to and the commit it tries, where there is no record the commit the clone is on. A failed update goes back to that saved commit where the clone sits on a cut-off commit, so it never goes back to one whose doctor never ran. A copy with no record counts as installed at its commit only if `install.sh --check` passes. A clone pulled and installed by hand shows as behind until the next update records it. A command that exits non-zero, silent or not, counts as failed. It holds the lock from the first check to the end and never waits for it. [A run format it does not know](run-files.md#the-format-number-of-a-run) does not stop it. Any command that gets the lock after the update changed the code on disk does nothing and leaves the work to the next tick or run. The exception is the record of an act already done, such as a review posted to GitHub, which always runs. It refuses, with the reason on stderr and nothing changed, when: another checkout runs it, the clone is detached, on another branch or has local changes (an untracked file counts), `main` has commits of its own, a tick or another command holds the lock, an agent of any run not done is working or blocked, or `herdr` can't say, a check on `main` is red or running, or there are no checks. A failed update job of Dependabot [doesn't count as a check](../how-to/deploy.md). Alone, it leaves no checks. With nothing to update it says so and installs nothing. Start it yourself, or press `u` on the board. The `sample` timer and the agents never start it. With `install` in `[lead] act`, [the tick installs too, by its own rules](../../plugins/workshop/workshop/features/install.md). Reopen the board after, as it runs the old code. `workshop update` loads no feature file. A broken one can't stop you installing the fix.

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

`needs-you`, `explain` and `list` take `--json`, before or after their other words, and print one JSON object. So do [`status`](../../plugins/workshop/workshop/features/status.md#json-output), [`stats`](../../plugins/workshop/workshop/features/stats.md#json-output) and [`catch-up`](../../plugins/workshop/workshop/features/catch_up.md#json-output), with their fields on their own pages. A session that drives workshop reads these rather than the text, which changes its wording. The `use-workshop` skill (see the root README) tells such a session which commands only read and which act for you. New fields may be added. A field changes name only when workshop renames the thing it holds. The old name then stops working. Every other field stays.

Every run has the same fields wherever it appears: `repo`, `key`, `label`, `state`, `held_as`, `step`, `reason`, `held`, `pr`, `landed`, `outcome`, `outcome_text`, `branch`, `worktree`, `begun`, `your_turn`, `waits_on`, `held_since`, `hold_reason` and `unread_note`. For each `outcome` and what it means, see [The outcome of a run](run-files.md#the-outcome-of-a-run).

| Command | Top-level keys | Each entry |
|---|---|---|
| `needs-you` | `decisions`, `runs`, `dropped_merges`, `red_bases` | `decisions`: `number`, `kind` (`stop`, `gate`, `talk`, `draft`, `merge`, `lead`, `red`, `review`, `fix`, `respond` or `ready`), `ref`, `ask`, `why_now`, `options` (each a `number` and `text`), `recommendation` (`option` and `why`), `holds_up`, `holds` (the work items [it holds up](../../plugins/workshop/workshop/features/asks.md)), `since`, `choice` and `your_key`. `runs`: the run fields, `next` (what to do) and `choices`. `dropped_merges`: `pr` and `why`. `red_bases`: `pr` and `why`, for the last red merge on each base |
| `explain` | the run fields | Also `files` (`folder`, `work_item` for the path of `work-item.md` and `reports` for the path of the report of each step), `why`, `next`, `report`, `choices`, `left_alone`, `passed_lines` (each a `line` and your `note`), `left_out` (each a `run`, `path` and `why`), `design_note` (`by`, `round` and `text`, or empty: see [design note](../../plugins/workshop/workshop/features/design_note.md)), `own_rework` (why a [rework started with no yes](../../plugins/workshop/workshop/features/own_rework.md), or empty), `second_check_waits` (why the [second check](../../plugins/workshop/workshop/features/second_check.md#the-second-check) waits while the run fixes a conflict, or empty), `pane`, `agent`, `step_pane`, `step_agent`, `events` and `cost` |
| `list` | `repos` | Per repo: `ready` (keys) and `error` (empty unless a source failed). With [several sources](work-items.md#several-sources), `ready` still lists what the others have |

`choices` is `{"options": [{"label", "command", "words"}], "typed": {"label", "command"}}`: the commands that answer a stop. `cost` is `{"rounds": [{"step", "turns", "tokens_in", "tokens_out", "minutes", "usd"}], "total": {...}}`, with `usd` null where a round has no price.

A run with `wait` in `held_as` stopped as planned, at a gate, with a question or over its budget (see Cost). One with `stop` stopped because something went wrong. Neither counts towards `max_active`, so agents can keep starting work items while your pile grows. `max_waiting` stops that: with that many items waiting on you, no new work items or sweeps start, and the board says `held`. Reviews and replies you start yourself still run. It's off by default.

While the load on the machine is above `max_load`, no new work items or sweeps start. The PR watch starts no fixes then either. Second AI reviews wait too, and so do the replies to what they find. The load is the average over the last minute. `workshop status` says so on one line, `held new work items`, and the board on its bottom line. Runs under way and your own `workshop start` go on. It's off by default.

`max_open_prs`, in a repo's table, limits the PRs rather than your pile: while that many of the repo's delivery PRs are open and unmerged, drafts included, the timer starts none of its work items, and `workshop status` says why. It's counted from workshop's run files, so a run still on its way to a PR doesn't count yet, and as many as `max_active` can start below the limit. Sweeps, reviews, replies, fixes and your own `workshop start` still run. It's off by default.

`overlap_waits_for`, in a repo's table, holds back a queued work item whose plan names the same part as a started delivery. The [`FILES:` line](pipelines.md#pipelines) says how a plan names a part. A bare path is the whole file, and so is each entry of a design talk's list. With `"merge"`, the work item waits until that PR merges. With `"pr"`, the default, it waits until the PR opens, drafts included. A queued work item gets its list of files from its design talk. A started run uses the `FILES:` line of its `tasks` step. That begins once the plan is `READY` and past any gate. Until then, or with no usable line, its talk gives the list. A work item with no talk list starts, and lists its files at `tasks`. If another run is building a part it names, or listed it first and waits too, it waits there with no slot held. It goes on by itself once that PR merges or opens, and `workshop override` ends the wait. The pass covers the runs it waits for at that time. It lasts until `tasks` writes a new plan. Take a run at a gate after `tasks`. While it has no code, it holds nothing. No run waits for it, started or queued. Once you approve it, it keeps its old place in line. It also waits for any run already building the same parts. A design talk makes no difference. A run has code once its branch is past the base. An open edit counts too. Where git can't say, the run counts as having code. A new plan from `tasks` is checked for shared parts too and keeps its place in line. A run stopped for you holds nothing after an hour, started or queued. Stopped means held or at a gate. The rule applies to `priority` runs too. It also applies with `"merge"`. The hour counts from the latest stop. The run holds again once you answer it or it runs. A dropped or closed run holds nothing, and neither do reviews, replies, fixes, sweeps, talks or analysis runs. A work item never waits on the runs below it in its stack, and a run that waits after `tasks` skips the ones above it too. `workshop status` and the Backlog give the run it waits for and the shared path or part. For a started run, `workshop explain` and the board give them too. Your own `workshop start` skips the check at the start, but a work item with no talk list still waits after `tasks`.

`never_holds`, in a repo's table, lists files and parts that never hold a run, such as `["store.py#Run", "docs/**"]`. An entry with no folder matches that file name in any folder. One with a folder counts from the repo root, and a folder ends in `/`. In a pattern, `**` crosses folders and `*` stays in one name. An entry for `store.py#Run` covers `Run.pr` too. Name a whole file to cover each of its parts. Two runs that share any other part still wait. An entry for one part has no effect where both runs list the whole file. They still wait.

`workshop explain` names each shared part that held nothing. It gives the other run and the reason. In JSON this is `left_out`: a list of `run`, `path` and `why`, where `why` is `listed`, `new` or `stopped`. `listed` means the path matches `never_holds`. `new` means the other run only adds that [field, method or row](pipelines.md#pipelines) to a class or dict. `stopped` means the other run had been stopped for an hour.

Until a started run leaves `build`, the parts in its plan can hold others. A run at a gate with no code is the exception above. After that, only the parts its branch changes can, whatever either list named. This stays true if a later step sends the run back. A new commit is seen at the next look. Uncommitted work brings the plan back, as do new files. The committed parts still count with it. A branch with no change past its base also brings the plan back, as after a stash of all its work. In Python and shell, a changed import or blank line is no part. So runs that change only those don't hold each other. A checkout that is off the branch of its run also brings the plan back. Where the diff can't be read, `check_failed` says why. The plan then counts, plus any parts read before. The same rule picks the parts of the run that waits. A failed read is tried again at the next tick. The git calls that check a checkout have a time limit. The reason says `has changed` for a diff and `plans to change` for a plan. It says `has no written plan yet` where that run has no finished plan. The path then comes from an older list. Each tick checks again, and the hold ends once the plan leaves the path out.

Before a work item starts, a tick checks the pipeline, prompts and git identity of its repo. One that can't start doesn't stop the others. Workshop tries it again each tick. `workshop status` and the Backlog say why.

A work item labelled `priority` starts before the others and goes ahead of shared files. See [Putting a work item first](work-items.md#putting-a-work-item-first). `workshop status` lists a run waiting on files as `held` and says how long. In JSON, `waits_on` is the key it waits for. `held_since` is the start of the wait, in seconds since 1970. A run that waits on no files has `""` and `0.0`. The `held` field is separate.
