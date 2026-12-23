## Landing from the tick

The tick merges the draft of a finished run, so it doesn't wait for you or the Lead. It needs `merge` in `[lead] act` and the size and risk in [`without_me.merge`](without_me.md). Without `merge`, the tick merges nothing and asks GitHub nothing for this.

Each merge goes through [the rules for a merge without you](without_me.md). The tick also needs these:

- Each check on the PR and on the tip of the base has passed, and none the base requires is missing.
- At medium or high risk, an AI review passed on that exact commit. That is `ai-review` in a run on the PR, or an independent review.
- No independent review of that commit says `CHANGES_NEEDED`, and none that the run asks for is still going.

A clean merge of the base into the branch keeps the review. A conflict fix is new code, so it needs a new one.

One PR merges at a time in each repo. The next waits until the checks on the base have passed. The event log records each merge as `landed_by_tick`.

### What waits and what is left to the Lead

A running check, a red base, a lower layer, a `merge-after` order or GitHub offline is a wait. The tick tries again and tells nobody.

These are left to the Lead, also without a notice:

- A Dependabot PR.
- A PR that changes CI, or anything under `.github/`.
- A PR with release steps.
- A PR whose list of files can't be read in full.
- A PR that conflicts.
- A PR whose `ai-review` you passed by hand.
- A PR you marked ready yourself.
- A PR no finished run delivered.

A merge that fails is told once, with its reason. The tick leaves that PR alone until its head changes.

### A stack

A stack on GitHub lands whole, from its top open PR, through `gh stack merge`. Every open layer has to pass the rules above. The tick marks the drafts ready, then merges once their checks pass. `gh stack merge` can't skip a missing review, so `admin` doesn't help here. A layer behind its base lands only where none of its files changed there. A failure is told once for each set of heads.

A stack workshop built with `stack = true` is no GitHub stack, so it lands from the bottom, one PR at a time.

### The install after a merge

A merge into `main` of the repo workshop is installed from is installed by a later tick. It waits for the checks on `main`. It runs while agents work, and it is the last thing that tick does. It keeps each other guard of `workshop update`, its doctor and its way back. A failed install is told once and not tried again at the same commit.
