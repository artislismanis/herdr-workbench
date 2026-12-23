## The second check

Workshop can start the second check of a risky PR itself. A fresh agent reads the ticket and the diff at one commit. Turn it on for each repo, with the risks you want:

```toml
[repos.my-app]
second_check = ["medium", "high"]
```

The list takes `medium` and `high`, and anything else is a config error. Left out, it is off. Workshop takes the highest risk the ticket has had.

A check starts once the last review passes and git holds all the work. The last review is `security`, or `ai-review` without it. The run goes on to its PR and CI meanwhile. The check waits for a free slot, as any run does.

It works in a checkout of its own, which goes when it ends. Its deny list also covers `git push` and `gh` writes. Where `read_only_token_file` is set, it gets that token.

### What it writes

Workshop writes `second-check.md` in the folder of the run that built the change:

```
Verdict: safe
Commit: <full sha>

## Not tested
```

The verdict is `safe` or `not safe`. The check stops and writes nothing if its report has no clear verdict. A `safe` also needs `## Not tested`, and `## Findings` with nothing blocking.

A new commit gets a new check, unless a waiting merge made it by bringing in the base cleanly. The new check reads the lines added since the last check, and says whether each old fault holds. Lines from the base don't count. Where the old commit has left the history, it reads the whole change.

### What it does to the merge

- The tick merges the PR where the file says `safe` for the reviewed commit. Else it waits, and `workshop status` says why.
- The tick leaves a `not safe` PR. To merge it yourself, press `M` or run `workshop merge` in your own terminal. The Lead can't merge it with `workshop merge` or `merge-listed` until a later check says `safe`. A new commit doesn't lift that. Nor can the Lead merge a PR above it in its stack.
- A `safe` counts as the AI review of that commit, as an independent review does. Every other rule of [landing](land.md) holds.
- The PR gets no independent review, and so no merge offer. `workshop focus` and the trial figures count the check as an independent review.

### Not safe

The run goes back to `implement` with the faults. These send-backs have their own count, with the same limit as those of the reviews. Past the limit, the run stops for you. The send-back waits while the builder, a fix or a reply works. A busy self-review agent holds it only where that agent also builds. Else that agent edits no file in the repo. A PR that left draft or merged gets no send-back. Workshop tells you the faults instead.

The builder can leave the code as it is. No new check then starts, and the PR waits for you. A check you drop leaves its PR waiting too. Run `workshop retry check-<key>` to try a stopped check again.
