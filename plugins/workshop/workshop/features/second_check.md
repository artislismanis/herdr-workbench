## The second check

Workshop can start the second check of a risky PR itself. A fresh agent reads the work item and the diff at one commit. It also gets [your answers to the run](#the-answers-a-check-reads). Turn it on for each repo, with the risks you want:

```toml
[repos.my-app]
second_check = ["medium", "high"]
```

The list takes `medium` and `high`, and anything else is a config error. Left out, it is off. Workshop takes the highest risk the work item has had.

A check starts once the last review passes and git holds all the work, on a run that is working or done. The last review is `security`, or `ai-review` without it. The run goes on to its PR and CI meanwhile. The check waits for a free slot, as any run does. A run [on hold](hold.md) gets no check until the hold ends. A run gets one verdict for each commit and PR.

No check starts while the run is fixing a conflict with its base. That lasts until workshop pushes the fix, after `qa` and any review due. On a PR out of draft, the push needs your go.

A `restack` step holds the check until the step ends. A separate `fix-conflict` run does not hold the check of a finished run. While a conflict holds a check, `workshop explain` says so. A check already running when workshop finds the conflict goes on.

It works in a checkout of its own, which goes when it ends. Where `read_only_token_file` is set, it gets that token.

### The answers a check reads

The prompt holds each question you answered for the run that built the change, with your answer. Your answer beats a line of the work item. The checker files a finding against your answer as a `note`, which quotes you. A fault that no answer speaks of keeps its kind.

These count as an answer:

- Your pick or your words at the gate of a plan.
- Your words where an agent or a review asks you, or the work item is unclear. A comment on the work item counts there too.
- Your words where a conflict needs your call.
- Your words where an agent can't move the branch onto the PR below it.

A bare `approve`, `retry` or `override` does not count. At any other failed step, your words don't count. Nor do they at a step with no rounds or budget left. They don't count where CI needs you to act.

### Where workshop finds your answers

Workshop reads them from `answers.jsonl` in its state folder. An entry counts where `by` is `person` and `asked` is true. `asked` says the stop asked you something. Text of the Principal, the Operator, workshop or an agent never counts.

Where a step stops for your call, the question is what its report asks. That is the text under `## Decision`, or else under `## Needs you`. With neither, it is the reason of the stop.

Two stops are two questions, even with the same words. Where your answers settle one point in two ways, the later one counts. That holds for new words with `retry` or `send-to` while your first answer waits for a free slot.

- Answers from before a restart still count.
- Where a question names a hidden test, workshop puts a fixed line in its place.
- With no such answer, the prompt has no extra text.
- Where workshop can't read the file, the check starts with no answers and logs `check_failed`.

### Deny rules of a checker

A checker gets [the deny list of every agent](../../../../docs/reference/safety.md). Workshop also refuses a checker these:

- Each `gh` write. Plain reads still run, such as `gh pr view`, `gh pr diff` and `gh api` on a path.
- All of `gh` behind `env`, `sh -c`, `bash -c`, `bash -lc`, `zsh -c`, `workshop suite` or a full path, reads too.
- Every `git push`, with one of those in front, a full path or neither.
- Writes to the folder of another check or second AI review, as [Who can write the report](#who-can-write-the-report) says.

In auto mode, Claude Code sends the deny rules of a session to a server. Too long a list stops the checker at its first command. Claude Code does not say what the limit is.

A settings file of 198,320 bytes worked, and one of 339,064 did not. Tests keep a sample checker under 200,000 bytes, inside a live check and outside. Each open check adds to a real one.

To refuse more, write one broad rule and not one for each command.

Inside a live check, broad rules guard the state files of all live checks.

### What it writes

Workshop writes `second-check.md` in the folder of the run that built the change:

```
Verdict: safe
Commit: <full sha>

## Not tested
```

The verdict is `safe` or `not safe`. The check stops and writes nothing if its report has no clear verdict. A report needs one verdict line outside code. Its `## Findings` section holds findings alone. A `safe` also needs `## Not tested`, and no finding that blocks or `needs you`.

A finding blocks only where it says [why it blocks](blocking_lines.md). It needs all three of the lines `Reached by:`, `Costs:` and `Caused by:`. Four kinds of fault need none of them, and say so on an `Always blocks:` line. Workshop turns the others into notes, under `## Turned into notes` in `second-check.md`. The report of the checker does not change.

A `NOT_SAFE` with nothing but notes counts as `safe`. One with no finding at all stays `not safe`.

Workshop also records each checked PR in `second-checks.json`, in its state folder. It writes a record once the PR waits for its first check. The next write comes as a check starts, and keeps any old verdict. A new verdict goes in with its commit and faults. The key is the owner, repo and number of the PR. Before the PR opens, the key is the repo and work item.

A restarted run has no PR link. Its next check looks one up. The record of the old PR still stops the Principal.

Workshop drops a record once its PR merges and its text has every note. A closed PR keeps its record, in case you open it again.

Workshop also keeps each `not safe` by commit. A new PR number can't get that commit past the Principal. The `not safe` stays until a later check of that commit says `safe`.

The record also holds each finding workshop turned into a note. Workshop adds them to the PR text under `## Known gaps`, once each. It only counts the security ones there. It leaves the rest of the text alone.

- A PR that isn't open yet gets them as it opens.
- When workshop writes the PR text again, it adds them again. A note you take out stays out until then.
- A finding the checker filed as a `note` stays in its report alone. One that goes against your answer is such a note.
- Where the edit fails, the verdict still counts. The next tick tries again.

A broken `second-checks.json` stops every new check. One that holds `[]` or `null` is broken too. Where the check is on, no PR merges without a person. Workshop tells you once and leaves the file for you to fix.

A new commit gets a new check, unless a waiting merge made it by bringing in the base cleanly. The new check reads the lines added since the last check, and says whether each old fault holds. Lines from the base don't count. Where the old commit has left the history, it reads the whole change.

### Who can write the report

Deny rules let only the checker write in the run folder of its check. That folder holds its checkout and report. The run folder of an [second AI review](../../../../docs/reference/workflow.md) is guarded the same way. All agents can still read a report with `Read`.

Most agents get two patterns that match all such folders. For a checker or reviewer, those would match its own folder too. Its rules name each other folder instead.

A builder with `--check-` or `--rev-` in its folder name gets names too. Those always take in the folder of its own check.

Workshop stops naming a folder once its run has ended and its PR is over. A PR is over when it has merged or closed.

Workshop reads that from its saved runs and never asks GitHub. Where no saved run says so, it still names the folder.

[What gets past](#what-gets-past) lists the gaps.

### Workshop refuses a changed or swapped report

Workshop takes no verdict from a report that changed after its agent ended the turn. It reads from the transcript when the agent last replied. It refuses a report whose change time is later than that.

A reply in a talk or a session of yours never counts. `touch` can't set a change time back. A check also stops where workshop can't read the reply.

The clock can step back between the report and the last reply. That stops a check with a good report.

A link could hand workshop an older file, so it refuses a report or run folder that is one. It also refuses a folder swapped in since an agent was last given a step. A note to a live agent is not a step. A folder swapped in before that note is refused.

A stopped check records no verdict. All of this goes for a second AI review too. A change after its verdict was taken starts no reply run.

Workshop can give a reviewer or checker a new turn in the same step. It sets the report aside first, so an older one never counts.

A merge does not skip this guard for a second AI review. [The path of a work item](../../../../docs/reference/workflow.md) says when you get a card.

### What gets past

The rules match the text of a command. A change made during the turn passes the time check, and so does a faked transcript. A script can also swap the folder away and back while workshop reads the report. These get past the rules:

- A script, `python3 -c` or a path built from a variable.
- A relative path from inside the folder.
- `git` run in the checkout.
- A checker writing a check folder made or used again after it started. So can a builder with `--check-` or `--rev-` in its folder name, bar its own check.
- A builder that herdr resumes during a second AI review. The two share one local settings file.

The rules also refuse some harmless commands. One is a copy out of the folder. Another has `>` ahead of `--check-` or `--rev-`. A checker is also refused `env A=1 pytest high x`, as `high` ends in `gh`.

Inside a live check, the rules also refuse a copy of a state file. They refuse a read with `>` ahead of it too, though a plain read runs. Any `config.toml` or `check.json` under `live-checks/` counts as a state file.

Inside a live check, a checker can share its folder name with a check outside. The rules then refuse that checker any command with a short path to the outside folder, even a read. A short path starts with `~` or `$HOME`, or is relative.

A relative path that gives the shared name is refused for its own folder too. Full paths work for both, to read the outside folder and to write its own.

A planted report can also pass where setting it aside does not help:

- You type in the pane of the reviewer. Workshop sets nothing aside for that turn.
- The reviewer copies the old report back.

### What it does to the merge

- The tick merges the PR where the file says `safe` for the reviewed commit. Else it waits, and `workshop status` says why.
- The record can stop the Principal. The Principal can't use `workshop merge` or `merge-listed` on a PR with a `not safe`. Nor can it while the check waits to start or runs. A check that stopped or failed to start holds the PR too. The same goes for a record with no valid verdict. It goes for a `safe` of an older commit too, unless a waiting merge only brought in the base. A PR stacked above one of these is held too. Each refusal says why.
- Nor can the Principal merge a PR that is due its first check, or one stacked above it. The risk label, prepare or the run can give it a listed risk. Workshop finds a restarted run by the branch of the PR. That holds where the work item restarts as an analysis too. The analysis keeps the risk of the run before it. An analysis gets no check, so merge that PR yourself.
- A later `safe` lifts that. A new commit, a restart, a drop or a new run doesn't. To merge a held PR yourself, press `M` or run `workshop merge` in your own terminal. After a `not safe` or a stopped check, `workshop status` gives this advice. The board also lists the PR [under Needs you](land.md#where-the-board-lists-it).
- Where only a label gives the risk, the refusal marks the run for a check. The tick then starts one once the last review passes. A dropped run gets none, so merge that PR yourself.
- The list of decisions reads no label and no branch. It can call a PR ready that the Principal can't merge.
- The card of `M` says what `second-checks.json` holds against that PR alone.
- A `safe` counts as the AI review of that commit, as a second AI review does. Every other rule of [landing](land.md) holds.
- The PR gets no second AI review, and so no merge offer. `workshop focus` and the trial figures count the check as a second AI review.

### Not safe

The run goes back to `build` with the faults that block, and without the notes. These send-backs have their own count, with the same limit as those of the reviews. A [rework built with no yes](own_rework.md) uses up one of that count too. Past the limit, the run stops for you. The send-back waits while the builder, a fix or a reply works. A busy your-review agent holds it only where that agent also builds. Else that agent edits no file in the repo. It also waits while the run is [on hold](hold.md). A PR that left draft or merged gets no send-back. Workshop tells you the faults instead. The send-back can cut off a read-only step. Where that step left [a change that stops a run](../../../../docs/reference/operator.md#changes-left-by-a-read-only-step), the send-back waits until you set the run going.

The builder can leave the code as it is. No new check then starts, and the PR waits for you. A check you drop leaves its PR waiting too.

### A stopped check

A check never carries on once it stops. Where it waits on a question, run `workshop answer check-<key> "<text>"`. Where it failed or its agent is at a prompt, run `workshop retry check-<key>` or `workshop override check-<key>`. `resume` and an answer in its pane do the same. The next tick then starts a new check in a fresh checkout. The new check does not see what you typed. Of the [retry rules](../../../../docs/reference/operator.md), only pane busy applies to a check.

You can [stop a running check with a note](note.md#--stop-ends-a-check-or-a-review), then drop it.
