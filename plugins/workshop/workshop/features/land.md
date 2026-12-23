## Landing from the tick

The tick merges the draft of a finished run, so it doesn't wait for you or the Lead. It needs `land` and `merge` in `[lead] act`, and the size and risk in [`without_me.merge`](without_me.md). Without both words, the tick lands nothing and asks GitHub nothing for this. `workshop doctor` says whether it is on. Your own waiting merges still finish.

Each merge goes through [the rules for a merge without you](without_me.md). The tick also needs these:

- Each check on the PR and on the tip of the base has passed, and none the base requires is missing.
- At low risk, the head is the commit the run pushed, or an AI review passed on it.
- At medium or high risk, an AI review passed on that exact commit. That is `ai-review` in a run on the PR, or an independent review.
- No independent review of that commit says `CHANGES_NEEDED`.
- Any independent review the run asks for has ended.
- No PR it lands has an open thread.
- Every other run on the PR has finished, with nothing unsent or unpushed.
- No open gate, stop or question from the Lead names the ticket or the PR. These are in the [list of decisions](asks.md). A drafted follow-up ticket holds nothing.

The tick checks all of this before the PR leaves draft. It checks all of it again right before the merge. An open offer to merge after a clean independent review holds nothing. Nor does the offer to review the draft yourself.

Last, the tick reads the events of the PR on GitHub. It waits where it can't read them.

A review stays good where the tick's waiting merge brings in the base cleanly. A base merged in before the tick starts needs a new review. So does a conflict fix.

One PR merges at a time in each repo. The next waits until the checks on the base have passed. While a merge waits, the tick looks at no other PR in that repo. `workshop status` then says `another merge in this repo goes first`, unless a PR has a reason of its own. The event log records each merge as `landed_by_tick`.

### What waits and what is left to the Lead

The tick waits, tells nobody and tries again while:

- A check on the PR or the base has not passed.
- The PR sits on a lower layer or has a `merge-after` order.
- Another run on the PR has not finished.
- A gate, a stop or a question from the Lead names the ticket or the PR.
- You cancelled its merge with `workshop merge-cancel`. A new commit doesn't lift this. A new go from you does.
- GitHub is offline.

Where the checks on a held PR have passed, `workshop status` says why in one `unlanded` line. A PR with a lower layer, a `merge-after` order or a cancel gets the line either way. Each tick writes these lines afresh.

These are left to the Lead, also without a notice:

- A Dependabot PR.
- A PR that changes CI, or anything under `.github/`.
- A PR with release steps.
- A PR whose list of files can't be read in full.
- A PR that conflicts.
- A PR whose `ai-review` you passed by hand.
- A PR someone else pushed to, with no review of that commit.
- A PR you marked ready yourself.
- A PR that was put back to draft, even where workshop did it after your self-review.
- A PR no finished run delivered.

An open thread, asked changes or a missing approval on GitHub is a failed merge. A failed merge is told once, with its reason. Where the merge was the tick's own, it leaves that PR alone until its head changes. You are told too where one of the rules for the Lead turns true later. That holds while a merge waits for checks. It also holds once the tick has marked the PR ready.

### A stack

A stack on GitHub lands whole, from its top open PR, through `gh stack merge`. Every open layer has to pass the rules above. The tick marks the drafts ready, then merges once their checks pass. `gh stack merge` can't skip a missing review, so `admin` doesn't help here. A layer behind its base lands only where none of its files changed there. A failure is told once for each set of heads.

A stack workshop built with `stack = true` is no GitHub stack, so it lands from the bottom, one PR at a time.

### The install after a merge

Where the tick merges into `main` of the repo workshop is installed from, a later tick installs it. It waits for the checks on `main`. It runs while agents work, and it is the last thing that tick does. All the other checks of `workshop update` still apply. It runs the doctor and goes back if that fails. A failed install is told once and not tried again at the same commit.
