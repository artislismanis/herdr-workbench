## Landing from the tick

The tick merges the draft of a finished run, so it doesn't wait for you or the Principal. It needs `land` and `merge` in `[lead] act`, and the size and risk in [`without_me.merge`](without_me.md). Without both words, the tick lands nothing and asks GitHub nothing for this. `workshop doctor` says whether it is on. Your own waiting merges still finish.

Each merge goes through [the rules for a merge without you](without_me.md). The tick also needs these:

- Each check on the PR and on the tip of the base has passed, and none the base requires is missing.
- At low risk, the head is the commit the run pushed, or an AI review passed on it. A head that a reply run pushed [gets one](#a-head-a-reply-run-pushed).
- At medium or high risk, an AI review passed on that exact commit. That is `ai-review` in a run on the PR, a second AI review or a [second check](second_check.md).
- Where the repo sets `second_check` for the risk, that check says `safe` for that exact commit.
- At any risk, the `ai-review` of a reply, CI fix or conflict fix run doesn't count. Such a run reviews its own commits alone.
- At any risk, a review has read the work of each agent on a conflict. That is each `restack` step. It is also each agent step without `read_only` while a conflict fix is under way. A fix at `ci` ends once its merge is pushed. A `fix-conflict` run counts as a fix until it ends. An `ai-review` that passes later clears the hold. An independent `PASS` or a `safe` second check on that exact commit clears it too. For its own conflicts, the `ai-review` of a reply or fix run does count.
- No second AI review of that commit says `CHANGES_NEEDED`.
- Any second AI review the run asks for has given a verdict.
- The PR has no open thread.
- Every other run on the PR has finished, with nothing unsent or unpushed. See [when a reply run has nothing to send](../../../../docs/how-to/review-a-pr.md#answering-comments-on-your-pr).
- No open gate, stop or question from the Principal names the work item or the PR. These are in the [list of decisions](asks.md). A work item key that is a bare number counts only as `#3` or `<repo>/3`. A plain `3` holds nothing. A follow-up work item holds nothing.

The tick checks all of this before the PR leaves draft. It checks all of it again right before the merge. An open offer to merge after a clean second AI review of that commit holds nothing. Once the head moves on from the commit the run pushed, an older offer holds nothing. The offer to review the draft yourself holds nothing either.

Last, the tick reads the events of the PR on GitHub. It waits where it can't read them.

A review stays good where the tick's waiting merge brings in the base cleanly. A base merged in before the tick starts needs a new review. So does a conflict fix.

One PR merges at a time in each repo. The next waits until the checks on the base have passed. While a merge waits, the tick looks at no other PR in that repo. `workshop status` then says `another merge in this repo goes first`, unless a PR has a reason of its own. The event log records each merge as `landed_by_tick`.

### A head a reply run pushed

A reply run can push a head that no full review has read. At low risk, a fresh agent reads the whole PR at that head. It works as the [second AI review](../../../../docs/reference/workflow.md#the-path-of-a-work-item) does.

The [cell](../../../../docs/reference/pipelines.md#pipelines) of the PR needs no `second_ai_review` for it. A pass lets the tick merge. Where the repo sets [`second_check`](second_check.md) for the risk, no such review starts.

The review starts where the tick could merge the PR after it. It waits for a free slot and while a merge of this PR waits. A hold, a reply or a fix at work delays it too.

An open thread, asked changes or a missing approval also delays it. The Principal gets the PR until the cause clears, and the review starts then.

This review gives no verdict unless its checkout is at the head the reply pushed. The first review that the cell asks for reads any head. The tick can start a new review over one that stopped. It doesn't where the old review left changes in its checkout.

- A push by a person, a CI fix or a conflict fix gets no review.
- Such a push during or after the review leaves the PR to the Principal.
- A reply or fix that ends the review and pushes nothing leaves the head due.
- A failed start or a missing verdict gets no second try at that head.
- A review you stop or drop isn't started again at that head.

### A stack on GitHub

The tick merges a whole stack at once, or none of it. That is each open PR from the lowest to the top one. The tick holds each layer to the rules on this page. It also stops where your clone has a tag or local branch named [`origin/<branch>`](../../../../docs/reference/safety.md) for a layer.

A later tick makes the merge, once the checks of each layer have passed. `workshop status` names the layer that holds the stack. You are told of a failed merge once for the whole stack. A new head on a layer that is a draft gives a new try.

The tick leaves the whole stack to the Principal where a layer is on [the list for the Principal](#what-waits-and-what-is-left-to-the-principal). One such layer is one you marked ready, or one with no finished run. The tick does the same where:

- Someone pushed to a ready layer while no merge waited.
- A layer is behind its base. The tick updates no branch in a stack.
- Someone closed a layer without a merge, below one that is open.

The tick checks the whole stack before the first layer leaves draft. It does so on each tick while the merge waits. It does so once more right before the merge. It gives up the whole stack and tells you once where:

- Someone changed which PRs are in the stack, or their order.
- Someone pushed to a layer.
- A layer left draft and the tick didn't mark it ready.

The tick then leaves the stack alone until a draft layer gets a new head. A PR added to it later gives no new try, even if GitHub was offline at the time. A PR whose merge failed also holds a stack you then build on it.

A cancel on any layer ends the waiting merge of the whole stack. So does your go, where it names the head of that layer or no commit.

The tick gives GitHub the head of the top PR alone. GitHub doesn't document what a push to a lower layer does in the last second. Such a push can land unread.

### What waits and what is left to the Principal

The tick waits and tries again while the items below hold. It tells nobody, unless a merge under way fails as said further down.

- A check on the PR or the base has not passed.
- A check the base requires has not started on the PR, once it has left draft.
- The PR sits on a lower layer or has a `merge-after` order.
- Another run on the PR has not finished.
- The review of [a head a reply run pushed](#a-head-a-reply-run-pushed) is due or running.
- A gate, a stop or a question from the Principal names the work item or the PR.
- You cancelled its merge with `workshop merge-cancel`. A new commit doesn't lift this. A new go from you does.
- GitHub is offline.
- Git can't compare the files of an update in your clone. The event log says why. A merge still waiting after 60 minutes is given up, and you're told.

Where the checks on a held PR have passed, `workshop status` says why in one `unlanded` line. A lower layer, a `merge-after` order or a cancel gets a PR the line anyway. So does a ready PR with no mark from the tick at its head. A commit the tick tried and didn't finish gets one too. Each tick writes these lines afresh.

These are left to the Principal, also without a notice:

- A [stack on GitHub](#a-stack-on-github) with a layer on this list.
- A Dependabot PR.
- A PR that changes CI, or anything under `.github/`.
- A PR with release steps.
- A PR whose list of files can't be read in full.
- A PR that conflicts.
- A PR whose `ai-review` you passed by hand, or went past with [`send-to`](../../../../docs/how-to/send-work-back.md#sending-a-stopped-run-on).
- A PR someone else pushed to, with no review of that commit.
- A PR with an agent's work on a conflict and no `ai-review` since. An independent `PASS` or a `safe` second check on the commit lifts this.
- A PR with no verdict from the review of [a head a reply run pushed](#a-head-a-reply-run-pushed).
- A PR you marked ready yourself.
- A PR that was put back to draft, even where workshop did it after your review.
- A PR no finished run delivered.

A stack workshop built with `stack = true` is no GitHub stack. The tick lands it from the bottom, one PR at a time.

An open thread, asked changes or a missing approval on GitHub is a failed merge. It isn't one while [a reply push](#a-head-a-reply-run-pushed) waits for its review to start. A failed merge is told once, with its reason. Where the merge was the tick's own, it leaves that PR alone until its head changes. A new head gets a new try while the PR is a draft. The mark of the tick on a ready PR holds at that head, and at one the tick pushes. After any other push, the Principal gets the PR. You are told too where one of the rules for the Principal turns true later. That holds while a merge waits for checks. It also holds once the tick has marked the PR ready.

Once the tick has marked a PR ready, you are told of a failed check. You are also told if checks it waits for run too long. The tick then gives up, after the same time as any waiting merge.

Where GitHub reads a PR as merged, the tick counts its merge as landed. That holds even after an error. Where GitHub can't be read then, the tick records the merge once it can.

### Where the board lists it

Each tick saves what it made of each finished PR in `landing-verdicts.json`, in the state folder. The board sorts by that file and asks GitHub nothing.

- **Merging by itself**: the tick waits and tries again, except where the next bullet applies. The row says what it waits for. Red checks stay here too, as `checks red`. A PR stays here after one failed read. A second failed read in a row moves it to Needs you. An offline GitHub or a passing fault never does that. A PR under Needs you stays there after a failed read. A failed read of the events of the PR counts the same.
- **Needs you**: a draft or a PR the tick marked ready is here once it is left to the Principal. A PR you marked ready yourself is not here for that reason. A failed merge, a cancel or a dropped go puts any PR here. A PR with a second check that only you can clear is also here. The check counts for a draft and for a PR the tick marked ready. A PR stays here while another in its repo merges first.

Without your go, Merging by itself takes only what [`without_me.merge`](without_me.md) allows. That holds whatever verdict the last tick saved. The board goes by the cell each tick saves in `landing-verdicts.json`.

The tick rates finished PRs where it can merge, held ones too. It counts prepare, the labels and the cell of the run. Where it can't read the labels, its last cell stands.

With no saved cell, the board rates the PR from the log. It counts prepare, the labels at the start and a higher run cell. With no size or risk there, the row goes to Needs you.

A work item that finished since the last tick is under Merging by itself. That needs `land` and `merge` in `[lead] act`, and an allowed size and risk. Where no tick has ended for 15 minutes, each row without your go moves to Needs you. That way a stopped schedule can't hide it.

### Your own go

Your go needs an approval where the base asks for one. It also needs one where workshop can't read the rule. Requested changes refuse your go as well. `merge = "admin"` skips the approval and the requested changes. In a stack, the base is the branch under the stack. [The PR list](../../../../docs/reference/work-items.md#prs) says when a PR with no approval shows under Needs you.

You give a go with `M`, `workshop merge` or `merge-listed`. The tick may have a merge of the PR waiting. Your go then reads the head from GitHub first. The saved merge of the tick ends where you named that head, or named no commit. Your go then runs like any other. The rules on this page don't hold it.

A go at any other commit is refused as moved. It is refused even where the tick itself moved the head. Where GitHub can't be reached, the go isn't taken, so give it again. After either refusal, the merge of the tick waits as before. A go refused later leaves the PR to the next tick. Where the tick had updated the branch, it leaves the PR to the Principal unless a review passed on the new head.

`merge-listed` reads the head of every PR the tick waits on before it ends any of those merges. Where GitHub is offline then, it keeps the list for your next go. Once it takes your go, the run that listed the PRs gets an answer.
