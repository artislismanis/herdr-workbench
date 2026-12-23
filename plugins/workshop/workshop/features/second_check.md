## The second check

Workshop can start the second check of a risky PR itself. A fresh agent reads the ticket and the diff at one commit. Turn it on for each repo, with the risks you want:

```toml
[repos.my-app]
second_check = ["medium", "high"]
```

The list takes `medium` and `high`, and anything else is a config error. Left out, it is off. Workshop takes the highest risk the ticket has had.

A check starts once the last review passes and git holds all the work, on a run that is working or done. The last review is `security`, or `ai-review` without it. The run goes on to its PR and CI meanwhile. The check waits for a free slot, as any run does. A run gets one verdict for each commit and PR.

It works in a checkout of its own, which goes when it ends. Its deny list also covers `git push` and `gh` writes, behind a shell or `env` too. Where `read_only_token_file` is set, it gets that token.

### What it writes

Workshop writes `second-check.md` in the folder of the run that built the change:

```
Verdict: safe
Commit: <full sha>

## Not tested
```

The verdict is `safe` or `not safe`. The check stops and writes nothing if its report has no clear verdict. A report needs one verdict line outside code. Its `## Findings` section holds findings alone. A `safe` also needs `## Not tested`, and no finding that blocks or `needs you`.

Workshop also records each checked PR in `second-checks.json`, in its state folder. It writes to the record as a check starts, and keeps any old verdict. A new verdict goes in with its commit and faults. The key is the owner, repo and number of the PR. Before the PR opens, the key is the repo and ticket.

A restarted run has no PR link. Its next check looks one up. Workshop drops the record once that PR merges. A closed PR keeps it, in case you open it again.

Workshop also keeps each `not safe` by commit. A new PR number can't get that commit past the Lead. The `not safe` stays until a later check of that commit says `safe`.

A broken `second-checks.json` stops every new check. One that holds `[]` or `null` is broken too. Where the check is on, no PR merges without a person. Workshop tells you once and leaves the file for you to fix.

A new commit gets a new check, unless a waiting merge made it by bringing in the base cleanly. The new check reads the lines added since the last check, and says whether each old fault holds. Lines from the base don't count. Where the old commit has left the history, it reads the whole change.

### Who can write the report

Only the checker writes in the run folder of its check. That folder holds its checkout and its report. The run folder of an [independent review](../../../../docs/reference/workflow.md) is kept the same way. Every agent can still read a report with its `Read` tool.

Deny rules keep the other agents out. They match the text of a command, so these get past them:

- A script, `python3 -c` or a path built from a variable.
- A relative path from inside the folder, or another command, such as `git` in the checkout.
- A checker that writes a check folder made after it started.
- A builder that a herdr restart resumes during an independent review. The two share one local settings file.

The rules also refuse some harmless commands. One is a copy out of the folder. Another is a command with `>` ahead of `--check-` or `--rev-`.

Workshop also takes no verdict from a report that changed after its agent ended the turn. It reads the end of the turn from the transcript of that agent. It reads the change time of the file, which `touch` can't set back. Where the end of the turn can't be read, there is no verdict either. The check stops and says why, and writes no record. An independent review stops the same way. A change after its verdict was taken starts no reply run.

A change made during the turn still counts. So does a change by a script that fakes the transcript.

### What it does to the merge

- The tick merges the PR where the file says `safe` for the reviewed commit. Else it waits, and `workshop status` says why.
- The record can stop the Lead. The Lead can't use `workshop merge` or `merge-listed` on a PR with a `not safe`. Nor can it while the check runs, has stopped or did not start. The same goes for a record with no valid verdict. A PR stacked above one of these is held too. Each refusal says why.
- A `safe` covers its own commit alone. After a push, the Lead waits until the check of that commit says `safe`. A waiting merge that only brought in the base keeps the old `safe`.
- A later `safe` lifts that. A new commit, a restart, a drop or a new run doesn't. To merge it yourself, press `M` or run `workshop merge` in your own terminal. After a `not safe` or a stopped check, `workshop status` gives this advice.
- A `safe` counts as the AI review of that commit, as an independent review does. Every other rule of [landing](land.md) holds.
- The PR gets no independent review, and so no merge offer. `workshop focus` and the trial figures count the check as an independent review.

### Not safe

The run goes back to `implement` with the faults. These send-backs have their own count, with the same limit as those of the reviews. Past the limit, the run stops for you. The send-back waits while the builder, a fix or a reply works. A busy self-review agent holds it only where that agent also builds. Else that agent edits no file in the repo. A PR that left draft or merged gets no send-back. Workshop tells you the faults instead.

The builder can leave the code as it is. No new check then starts, and the PR waits for you. A check you drop leaves its PR waiting too.

### A stopped check

A check never carries on once it stops. Run `workshop retry check-<key>` for a new one. `answer`, `pass`, `resume` and an answer in its pane do the same. The next tick then starts a new check in a fresh checkout. The new check does not see what you typed. Of the [retry rules](../../../../docs/reference/lead-agent.md), only pane busy applies to a check.
