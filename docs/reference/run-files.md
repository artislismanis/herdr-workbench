---
type: Reference
title: "Run files"
description: "The `work-item.md`, reports and notes of each run live in `~/.local/state/workshop/runs/<repo>--<key>/`, not in the repo, so they outlive the worktree."
tags: ["runs", "files"]
status: draft
---
## Run files

The `work-item.md`, reports and notes of each run live in `~/.local/state/workshop/runs/<repo>--<key>/`, not in the repo, so they outlive the worktree. Each round's report, notes and replies are kept as `<name>-<n>`. On the board a file sits under the step that wrote it, the latest round shows, and `+n older` opens the earlier rounds in place. Only what the run started from and what people added sit with the work item. Agents reach the folder through `--add-dir`. Each agent step is typed one line pointing at `prompt-<step>-<n>.md`, the full prompt for that round, a new file each round so an agent that keeps its session never mistakes it for one it has done. They stay off the board.

`ticket.json` is the copy of the work item that steps work from. It also holds what the work items before it agreed. An edit to the work item reaches the steps once workshop replaces the copy. A plain retry keeps it. An [second AI review](workflow.md) reads the copy of the run it reviews. So does a second check. Where there is no sound copy, workshop asks the source once and saves the answer. The copy stays off the board. [Deny rules](safety.md) keep agents from writing to it, but a script can get past them.

These replace the copy with the live work item:

- A restart or a `rethink`
- A stopped run sent to an earlier step
- A `workshop note` that sends the run back to write its hidden tests again
- A note from `workshop reconcile apply`

Workshop also reads these live, and leaves the copy as it is:

- The release steps, as they can hold a merge
- The state, labels and new comments of the work item
- The title, as your sign-off splits the work item into parts

A review pack is `pack-<before>-<after>.txt`, named for the two git trees it compares. Steps that judge the same diff share it. It holds 40,000 characters at most, so one `Read` takes it whole, and it lists what that cap cut. It is read from git, so an ignored file such as `.env` stays out and no code runs. Hidden tests stay out too. Building it has a limit of 10 seconds. Where time runs out after the diff is read, the file holds the parts built by then and names the ones not whole. Where it runs out sooner, there is no file. Python's garbage collector is off while the parts are gathered, as parsing is far slower with it on. Workshop builds the pack again where the file is partial or differs from what it wrote. It stays off the board.

Sometimes a stop or a question holds the path or id of a hidden test. The builder reads the work item and `answers.md`. There, workshop writes a fixed short line in place of the whole stop or question.

The prompt that carries an answer gets that line too. The full text goes into `hidden-tests/stop-reason.md`, which the deny rules keep from the builder. An answer or a retry note stays as typed.

A [second check](../../plugins/workshop/workshop/features/second_check.md) writes `second-check.md` in the folder of the run that built the change. The check has its own run folder, `<repo>--check-<key>`, with its checkout inside until it ends.

On a high-risk work item, `panel.json` lists what the [reviewer panel](../../plugins/workshop/workshop/features/panel.md) found, merged into one list. `reviewers` and `reviewer_models` in the cell set the panel up. Nothing acts on it. The panel costs about $2.25 a work item, and the budget leaves that out.

A step can set `output`, the file it writes, and `publish`: `pr` makes it the PR description and `ticket` posts it as a work item comment.

An analysis run can hold `page/`, with an `index.html` and its files. It is the [page the Principal publishes](../../plugins/workshop/workshop/features/published.md) as an artifact, for a publisher with `lead = true`. A restart sets it aside as `page-<n>/`. `places.md` holds the places you confirmed. `links.json` holds the link each one has. For an artifact, the run waits until `workshop published` adds its link.

`protected-edit.md` is a [diff to a protected file](../../plugins/workshop/workshop/features/protected_edit.md) that waits for you. An applied one stays as `protected-edit-<n>.md`, and the last one not applied is `refused-edit.md`.

## The decision log

`audit.jsonl` in the state folder has an entry for each verdict and each yes or no. `audit.json` beside it holds the count and the last hash. [The decision log](../../plugins/workshop/workshop/features/audit.md) says what `workshop audit verify` checks.

## The format number of a run

The state of each run is in `~/.local/state/workshop/runs/<repo>--<key>.json`, beside its folder. `format` in that file says which shape it has. A file without it has format 1, with the old words. Workshop reads format 2. `scripts/move_state.py` moves files in format 1 or 2 to format 3.

Workshop refuses a file whose `format` it does not know. The error gives the path and says to run `workshop update`. `workshop board` keeps that error on screen until you press a key.

One such file stops each command that reads, starts, merges or changes a run. Some things still run:

- `workshop update`, which skips such a file when it looks for agents at work
- The install at the end of a tick, where `[lead] act` lists `install`
- `workshop doctor`, `workshop help` and `workshop events`

Raise `FORMAT` in `plugins/workshop/workshop/store.py` where an older workshop would misread the file. That means a field you rename or remove, or a value with a new meaning. A rename that [keeps the saved name](#the-names-in-the-saved-files) needs no raise.

A new field with a default needs no raise. An older workshop ignores the field, and its next save drops it.

## The names in the saved files

A rename in the code leaves the saved files alone. The files keep the old names of format 2 until the last work item of #843 is merged. Until then, any workshop that knows format 2 can read them. `plugins/workshop/workshop/saved_names.py` turns a saved name into the one in the code, and back on a save.

Each rename adds a row to `ROWS` in that file. A row holds the file, the saved name and the name in the code, in that order:

- `Row(EVENTS, "ticket", "work_item")` is a field of an event. With `RUNS` it is a field of a run.
- `Row(EVENTS, "type=landed", "ended")` is a value. The part before `=` is its field.
- `Row("workstreams/*/record.json", "tickets.*.ticket", "work_item")` is a key deep in a state file. The path has the saved names, and `*` stands for each item.
- `read_only=True` marks an old name that workshop reads and never writes. Where two old names become one, give each a row and mark all but one.

`scripts/move_state.py` reads the same rows to move the files to format 3. A row for a file that it doesn't move fails `test_move_state_format_3.py`. Add the file to `STATES` in the script.

Workshop writes `audit.jsonl` by the rows for events. Code that opens a saved file without the `Store` calls `reader` or `writer` itself. `focus.py`, `catch_up.py`, `followups.py` and `otel.py` do. `old-faults.json` holds a list, and its row starts with `*`.

## An old step in a saved run

A saved run can hold an agent step named `requirements`, `design`, `grill-plan` or `draft-plan`. Workshop reads it as [the step that replaces it](../how-to/change-a-pipeline.md#old-step-names):

- The step keeps its model and report file. An agent at work writes to that file.
- It gets its parts, and the new prompt in place of the old shipped one.
- It takes the new name, and so does each saved field that names it.
- Where the run has the new step too, the old one keeps its name.
- A gate or command under an old name stays as it is.

Events keep their names. The next save of the run writes the new step names, with no move script. Workshop counts a sign-off made under the old name. A retry adds a second comment only if the report changed.

## Moving saved runs to the new names

`scripts/move_state.py` moves the saved files to format 3 in one run, from format 1 or 2. The names come from `scripts/rename/` and from `ROWS` in `saved_names.py`. With no flag it prints each change and writes nothing. `--apply` makes the move.

`--apply` refuses until #1315 (Switch the saved files to the new names and drop the old) has merged. Both the `store.py` beside it and `origin/main`, as last fetched, must have `FORMAT = 3`. Where git gives no answer it refuses too. Run it with no flag to see if `--apply` would refuse.

A machine with files in format 1 must keep its old code until #1315 has merged. The code until then reads format 2 alone. The script always moves files on to format 3, which that code refuses.

An older workshop refuses the moved files, so the code with the new names has to be there first. `otel.json` says how far into `events.jsonl` the sends to your telemetry store have got. The move changes the size of lines in that log. It corrects `otel.json` to match, so each event goes out once.

The config changes before the code does. `workshop update` runs the doctor of the new code, which fails on an old name in the config. The update then puts the old code back.

Do this once on each machine, in the checkout that `workshop` is installed from:

1. Settle the merge offer of each second AI review. The move changes the time on its report, so workshop would refuse the offer.
2. Run `workshop schedule off` and `systemctl --user stop workshop-sample.timer`.
3. Run `systemctl --user is-active workshop-tick.service` until it says `inactive`. Close the board, the Principal and each agent, idle ones too.
4. Get the new script and its table without the new code: `git fetch origin main`, `mkdir -p ~/.cache/new-names` and `git archive origin/main scripts plugins/workshop/workshop/saved_names.py | tar -x -C ~/.cache/new-names`.
5. Run `python3 ~/.cache/new-names/scripts/move_state.py | grep "^Change by hand"`. Make each change it lists. It prints no other text from the file, as that can be a token.
6. The script reads no plain text. Look for old step names in each `workflow.md` and prompt of your own.
7. Run step 5 again. It prints nothing once the config is right.
8. Run `workshop update`. If it says `Went back to`, the old code is still there. Fix what it names and run it again.
9. Run `systemctl --user stop workshop-sample.timer` again, as the update starts that timer.
10. Run `python3 scripts/move_state.py`. Go on only if it says `the lock on --apply is off`, and prints neither `Stop these` nor `Change by hand`.
11. Run `python3 scripts/move_state.py --apply`. After a cut-off, run it again.
12. Run `workshop schedule 5min` and `systemctl --user start workshop-sample.timer`.

## What stops a move

The script names each of these and writes nothing:

- A link, half a line in `events.jsonl`, or a run or state file that is empty or cut off. The script skips a missing file. It leaves a damaged `otel.json` or `wait-*.json` as it is.
- A new name that another file has, such as `work-item.json` beside `ticket.json`.
- Two keys in one place that would become one.
- A format it doesn't know. Run files in both format 1 and 2 stop it too, where there is no `moved.json`.
- Half a move to format 2. Run the `--undo` command that the script prints, then start again.

## The format of the log in a move

`events.jsonl` has no format number. With `moved.json` there, the log is format 2. With no `moved.json`, the run files decide. With no run file, a line from format 1 decides, such as `parked`. Any other log is format 2.

## Undoing a move

`scripts/move_state.py --undo <backup>` puts the backup of the last move back. `<backup>` is the path that the move printed. With no `--apply` it prints each file and changes nothing. An undo is never locked.

An undo also puts back the `moved.json` from before that move. After it you can undo an earlier move to format 2.

1. Run `workshop schedule off` and `systemctl --user stop workshop-sample.timer`. Close the board, the Principal and each agent, idle ones too.
2. Run the script with `--undo <backup>`. It lists what it would put back, save and remove.
3. Run it again with `--apply` added. After a cut-off, run the same command again.
4. Put the old code and the old config back by hand. Do it before workshop starts.
5. Run `workshop schedule 5min` and `systemctl --user start workshop-sample.timer`.

Never start workshop on half an undo. The code with the new names doesn't notice one.

## What you lose in an undo

The undo takes out what came after the move. It first saves these in `after-move-<time>` in the state folder:

- Each line that `events.jsonl` gained, in `new-events.jsonl`. If someone edited the lines from before, the undo saves the whole log.
- Each moved file that has changed since.
- Each file made since at the old path of a moved file.
- Each run file made since, apart from those in the format from before the move. The old workshop can read those, so they stay.
- Each `work-item.json` or other state file made since a move to format 3, such as `sizes.json`.
- `otel.json` and each `wait-*.json` made or changed since. These stay, corrected to match the old log.

Any other report made since stays. A deleted `otel.json` stays gone, as an old copy sends events twice.

## Names, paths and events in a move

The step to format 3 takes the names of fields and values from `ROWS`. It takes the names of files from `scripts/rename/`. It also merges [the two lines of a no](#two-lines-for-one-no-in-a-move). It moves these:

- Each run file, `events.jsonl`, `otel.json` and each `wait-*.json`
- `ticket.json` in the folder of a run, which becomes `work-item.json`. Each path to it in a report changes too
- `sizes.json`, `follow-ups.json`, `leftovers.json` and `landed.json`
- `old-faults.json` in the folder of a run
- `record.json` and `reconcile.json` of the workstreams

`audit.jsonl` and `audit.json` stay as they are. Each entry holds the hash of the one before. A change would look like tampering.

Files in format 1 first go through the step to format 2. The rest of this section is about that step. It renames reports and prompts in the folder of each run, and each path to them. A stop with no reason code gets `unknown`. Its event does too. The reason of a drop is what a person typed, so only the paths in it change. This step drops no line of `events.jsonl`.

The events `parked` and `waiting` become `held`. A new field on each moved line, `held_as`, says what it was. The figures need it to count each kind apart.

| `held_as` | The old event |
|---|---|
| `stop` | `parked`, where something went wrong |
| `wait` | `waiting`, where it stopped for you as planned |
| `limit` | `held`, where a usage limit began or ended |

The field `brief_changed` of a run becomes `work_item_changed`. In an event, `ticket` becomes `work_item` and `tickets` becomes `work_items`. The name of the pipeline `ticket` stays the same.

The script lists the other state files that hold an old name, and leaves them alone.

## Two lines for one no in a move

A no at a gate can leave two lines in `events.jsonl`: a `rejected` and then a `sent_to`. The move makes such a pair one `sent_to` line. In a pair, the `sent_to` is the next line of the same run. Its verdict is `REJECTED`.

The merged line goes in the place of the first. It has each field of the `sent_to`. It takes the `note` of the `rejected` where the `sent_to` has none. The `by` of the `rejected` becomes `who`, where `who` is empty. A `rejected` with no pair stays a line of its own.

A place in `otel.json` says how far the sends have got. One between the two lines goes ahead of the merged line. That line then goes out. Lines of other runs can lie between the two as well. Where those have gone out, the merged line takes the place of the second. They would go out twice otherwise.

The count `rejected` in `otel.json` is something else, and stays.

`read` in each `wait-*.json` is the count of events that `workshop wait` has read. A merged pair makes one event of two. The move takes one off for each pair that the wait has read past. An undo puts it back. Without that, the Principal or a Lead would miss new events or hear old ones again.

## Send-backs in a move

A `sent_back` event becomes `sent_to`. Its old `by` goes to `sender`. That is a step, a gate, `your-review` under its new name or `note`. The new `by` says how it was sent:

| `by` | The old line |
|---|---|
| `check` | The verdict of a step sent the work back |
| `note` | Its old `by` is `note` |
| `unknown` | Any other line with the verdict `REJECTED` |

An `unknown` line is your own no or a note that asked for new hidden tests. The old line doesn't say which of the two it was. It doesn't say where you typed your no either.

## The backup of the move

The old files go in `before-move-<time>` in the state folder, at the paths they had. `list.json` in that folder gives the old and new path of each file. It also has the hash of the old content and of the new. `events_size` in it is the size of `events.jsonl` right after the move. `kept` lists the reports that the move left alone, and each `work-item.json` from before it. `format` is the one it moves to, and `from` the one before. `merged` lists each pair by its line numbers. `others` lists the new names of files in the folder of a run, such as `work-item.json`. An undo looks for those names, as it reads no table.

`moved.json` in the state folder says when the move ended and which `format` it reached. With format 3 there, `--apply` changes nothing. One with no format is from a move to format 2. A move to format 3 keeps a copy of it in its own backup, and an undo puts that back.

`undo.json` marks an undo that has begun. The script makes no move until that undo has ended. The backup stays after an undo, with `undone.json` in it. A later move then makes its own backup.

## The outcome of a run

`outcome` in the file of a run says how the run ended. `outcome_text` says more in plain words, such as why you dropped it. Both are empty until the run ends.

| `outcome` | The run ended when |
|---|---|
| `merged` | Its PR merged to a branch that is no environment. A fix takes this too. A review or reply does where it sent nothing |
| `released` | Its PR merged and reached prod |
| `dropped` | You or workshop dropped it before a merge, or its PR closed without one |
| `reviewed` | Its review or replies went out. A second check ends with its verdict. A second AI review ends when it asks for changes, or once you settle its merge offer |
| `swept` | A sweep ended |
| `analysed` | A report went on the work item, or a talk about the work item ended |

The first outcome stands. A posted review stays `reviewed` once its PR merges. Workshop clears it only where a PR merged with a fault its second AI review found. That review then waits for you.

These have not ended, so the field is empty:

- A delivery with an open PR, or one that has got no further than `preprod`
- A run at its checks after the merge, its live check or its release steps
- A fix whose checks passed, while its PR is open
- A review or reply with nothing sent, until its PR closes or merges
- A review with a new draft for you, where you posted the round before it while this one worked
- A second AI review that waits for you
- A run whose checks you dropped after the merge, until workshop next follows its PR

`Run.conclude` in `plugins/workshop/workshop/store.py` is the one place that ends a run. The event that ends a run holds the same `outcome`.

`workshop stats` and the dashboards count a merge from its `merged` event, never from `outcome`. Workshop logs that event when it first finds the PR merged. A delivery bound for prod has no `outcome` until it gets there.

Workshop fills an empty or missing `outcome` of an ended run from its older fields. It does so as it loads or saves the run.

## The reason code of a stop

`reason_code` in the file of a run says why the run is stopped or held. It is one word from this list, for code to read. The text for you is in `reason`, `held` or `hold_reason`.

| `reason_code` | Meaning |
|---|---|
| `gate` | A planned step waits for your yes, or you said no at one |
| `question` | An agent or workshop asks you something |
| `rule` | A rule or guard on the diff, the files or the commands stopped it |
| `denied` | An agent was refused a command, and asks |
| `failed` | A test, a check or a command failed, or a step had nothing to deliver |
| `rounds` | It was sent back as often as it may be |
| `budget` | It has spent what it may |
| `files` | Another run changes the same files |
| `clash` | Its plan clashes with another plan |
| `conflict` | Its branch clashes with the base, or with the PR below it |
| `usage` | The Claude limit holds it |
| `github` | The hourly limit of GitHub holds it |
| `on-hold` | `workshop hold` or a note set it aside |
| `broken` | A tool, an agent or the setup died, hung, ran out of time or can't start |
| `changed` | The branch, the PR or the checkout isn't as workshop left it |
| `report` | What an agent wrote is missing or can't be used |
| `unknown` | Nothing gave a code |

A stopped run always has a code. A run that goes on with no hold has none. The events `held` and `files_held` hold the code of the stop or hold they log. The `held` event has an empty code once a limit lifts. `workshop hold` logs no event.

## What reads the reason code

The figures of `workshop stats` read the code of a stop first. They read its text where the code covers more than one group, as `broken` and `failed` do. They do the same for a raw error, worded `<step> failed: <error>`. An older event has no code or `unknown`, so they go by its text. The patterns for that text are in `reason_codes.py`.

Not every `rounds` stop means work went back as often as it may. Three pushes that settle nothing are one such stop. Too many bad diffs for protected files are another.

`round_cap` in the event of a stop is true for a real round cap. Workshop sets it from the full text. A denied command hides that text in the event. An event with no `round_cap` goes by its code and text.

The retry rules, [the Operator](operator.md) and the cards read the code first:

- A retry rule clears a stop only where the code and the text both match.
- The Operator leaves you `rounds` and `gate` stops, and `denied` questions. The one exception is in [The review cap](operator.md#the-review-cap).
- It also leaves you any stop that holds a phrase in `PERSON`, whatever its code.
- The card of a review at a real round cap offers the rethink.
- For a held run, the card goes by `code_before_hold`.

The code also helps set the [kind of a stop](commands.md#answering-a-stop), and so the commands it takes. A run that waits with the code `budget` or `broken` counts as a failure. A stopped agent step with the code `question` takes `answer` too, unless its agent is at a prompt in its pane.

`on-hold` and `unknown` say nothing of the stop itself. Where a run has no other code, its card goes by the text. The Operator then reads a denied question and a round cap from the text too.

A stop with the code `unknown` waits for you. The Operator takes no look at it, and no retry rule clears it. An answer you give in the pane of its agent still sets it going. Workshop reads a stopped run as `unknown` where its file has no code from the list. A file saved by an older workshop is one such case.

`workshop hold` gives a run the code `on-hold`. `code_before_hold` keeps the code of the stop, or of a newer stop during the hold. `workshop hold off` puts that code back. A run that a note stopped has no other code, so it stays `on-hold` until it goes on.

A command workshop refuses before a run starts has no code. A step that waits for a set time or a free slot has none either.

`CODES` in `plugins/workshop/workshop/reason_codes.py` is the list. A new stop passes its code to `Park`, `_park` or `_wait`, and a test fails where one is missing.

## Test copies

Agents make test copies in `~/.herdr/worktrees/test-copies`, each with a file beside it that says whose it is. [Test copies](../../plugins/workshop/workshop/features/leftovers.md#test-copies) says when the tick removes them. `leftovers.json` in the state folder has the time of the last look and why each copy stayed.

## Temp files

An agent's scratchpad, `<temp>/claude-<uid>/s/<id>/scratchpad`, can hold a build, a `node_modules` copy and downloaded browser libraries: up to 300,000 files, which on a `/tmp` held in memory run it out of inodes. When a run ends, whether it merged, closed or was dropped, workshop removes the scratchpads of its own agents, including those of its talks and of the agents that ran in its after-merge checkout. It finds them from the transcripts: a session counts when any of its environment notes lists the run's folder (from `--add-dir`, compared by where each really is, so a link to it counts), so a session you started yourself in the worktree, and the sessions of another run on the same checkout, keep theirs. A transcript is only a claim, so a scratchpad that a session running now holds, one not given the run's folder, stays even if a transcript here names it, with a `check_failed` event. A session is running now when its record in Claude Code's `sessions` folder names a process that is alive with the same start time, which rules out a pid since reused. The run's own agents may still be open: they count as finished. Where the records can't be read, nothing is removed and a `check_failed` event says why. Doctor's launch check fails when a record lacks a field this reads. It removes only a folder under a `claude-<uid>/s/<id>` of your own in the temp folder, once symlinks are resolved. The folder is moved aside at once and deleted in the background, so a tick isn't held up. A failure shows as a `check_failed` event and never stops the run ending. A dropped run still keeps its worktree, branch and workspace. Runs that ended before this are not cleaned: remove their scratchpads by hand. Set `CLAUDE_CODE_TMPDIR` in the `env` of `~/.claude/settings.json` to put them on disk. The tests clear `workshop-tests-*` folders more than a day old from their temp folder when they start, as a killed run leaves them, including one that holds a folder with no permissions. A root it can't remove is named on stderr, and the tests still start.
