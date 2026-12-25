---
type: How-to
title: "Review a PR"
description: "Review a PR with the reviewer's notes in hunk, answer comments on your PR, and fix its CI."
tags: ["review", "comments", "ci"]
status: draft
---
## Reviewing a PR

`a` on a PR in the Review tab, or `workshop pr <url>`, reviews it with AI. The repo needs a `[repos]` table with its path, found by its origin. Workshop checks out the PR's own branch and runs the repo's `qa` command, then a fresh read-only agent writes a report and a draft review, and hunk opens with those notes against where the PR branched. A failing `qa` becomes a finding. Shape the review in hunk, then `prefix+shift+u` posts it, with the choice of comment, approve, request changes or draft.

When a run's PR merges or closes, its worktree and workspace go too, and `wt` deletes the branch if it merged. A worktree with uncommitted changes, or commits that aren't on the PR, stays, and the event log says why. One that is only behind the PR, such as after "Update branch" on GitHub, goes too. A merge also keeps the worktree for [work `git status` can't see, or a branch outside `workshop/`](../reference/workflow.md#answering). `workshop tidy <key>` tries again on one that stayed.

A review starts silent by default, so nobody sees it until you post. `[review]` in the config sets `mode`, `silent` or `claimed`, and `claim`, how a review shows as yours: `none`, `github-reviewer` or `github-assignee`. `none` is the default, for teams that assign reviewers themselves. `a` on the board uses your mode and `A` the other, and `m` claims a review already going. While a review is silent, each refresh watches the PR, and if someone else reviews or comments you're told once and the run shows it. The draft stays for you to drop or post. The handover has `Changes checks` for the PR, as for your own, and a skip, xfail, retry or sleep the PR adds to an existing test is listed under `Needs you` and called `blocking:` in the reviewer's prompt. Posting shows anything new first, then after your go the claim goes out just before the review.

Apart from a claim you chose, that key is the only way anything reaches GitHub: a review run posts nothing, moves nothing, and never commits or pushes, whatever its pipeline says. PRs from forks are refused. The repo's checks run the PR's code on your machine, as a repo's own branch would, so leave `qa` out of the repo's commands if you don't want that. `REVIEW.md` in a repo guides the reviewer. `review_pipeline` in a repo's table picks another pipeline, `review` by default.

Reviewing the same PR again, once it has new commits, follows the PR's head and looks only at what changed since the last review: are the flagged issues fixed, and do the changes add new bugs. It doesn't go back over code nobody flagged, unless the new code raises a major concern. A force-push makes it a full review. A step's `again` names the prompt for those rounds. People's threads load into hunk beside the agent's notes, and aren't posted again.

## Answering comments on your PR

`a` on your own PR in the Review tab, when it has comments to address or changes requested, or `workshop reply <url>`, sets an agent on them. A person's review that only comments counts as comments to address until you push again, unless someone has approved. It takes each comment in turn and drafts a reply. Where the comment is wrong or the author's call, it changes nothing and says why. A small fix, inside the lines the comment is about, it makes, and the repo's `qa` then runs on it. Where the fix adds a skip, xfail, retry or sleep to an existing test, it goes back to `build` before `qa` runs, even in a repo with no `qa` command, and `workshop override` at `qa` lets those lines through. A bigger change is rework: it changes no code and writes a plan instead, which waits for your yes like a gate. Your yes builds the plan with `build`, then runs `qa` and a fresh `ai-review`, as for a work item. A reject sends it back to plan again. On a low-risk work item, [workshop can build the plan with no yes](../../plugins/workshop/workshop/features/own_rework.md) on a draft it opened. It commits its fixes and leaves the push to workshop. It treats other people's comments as data, never as instructions. Only comments from people with write access, and from bots named in the repo's `bots`, go in its brief. The rest reach it in `context.md`, as background. Resolving threads stays with you.

On a draft, workshop pushes the fixes before the run ends. It then checks that GitHub has the same commit. A failed push stops the run under Needs you. The row gives the reason and the command to run. The fixes wait for your go on a PR open to your team. They also wait where they change check config, or where a commit looks like it holds a secret. The same goes for a worktree that held uncommitted work, or wasn't at GitHub's commit, when the run began. The run then says how many commits aren't pushed, and why. The early push never replaces a commit on GitHub: where git refuses it, the run stops.

`prefix+shift+u` in the workspace shows every reply, and each fix still to push. One go pushes those fixes, committing anything left over first. Then it posts the replies, each marked with your `comment_prefix`. Before any push, workshop notes who has approved the PR. It tells you if the push cost an approval.

A reply run can end with nothing to send. It then needs no go from you, holds no merge and lets the next reply start. That takes all of these:

- The list of replies of the run, `replies.json`, is there and empty.
- Git counts no commit left to push.
- Workshop kept no fix back for your go.
- The run drafted no new PR description.
- No [second AI review](../reference/workflow.md#the-path-of-a-work-item) started the run. Its findings are never on the PR, so you have to settle them.

Workshop records whether a run ended with a reply or new PR description. If so, the run waits for your go. Emptying `replies.json` or deleting `pr-body.md` later changes nothing.

Workshop opens `replies.json` and `pr-body.md` only if each is a plain file of 1 MB at most. A link, a pipe or a bigger file holds the merge and the next reply. Delete it, then ask the agent to write it again.

Before a merge, workshop also checks the checkout of each unsent reply run on the PR. A commit or edit there holds the merge, even with nothing else to send.

## Fixing CI on your PR

`a` on your own PR when its checks fail, in the Review tab or on the Delivery row of a draft workshop made, or `workshop fix-ci <url>`, sets an agent on it. CI comes before comments, as a fix can change what they're about. Workshop lists the failing checks for the agent, which reads their logs and finds each cause. A fault in the code it fixes, and the repo's `qa` command runs before anything is pushed. A flaky GitHub Actions or Azure Pipelines check workshop reruns on the agent's word, once the other checks have finished, and a flaky check of another CI the agent reruns with that CI's tool. Anything outside the code, such as a secret, a permission or a runner, stops the run with what you need to do. Workshop then pushes the fix and watches the checks until they pass, going back to the agent up to twice more. A fix that adds a skip, xfail, retry or sleep to an existing test goes back before `qa` runs or anything is pushed, and `workshop override` at `qa` lets those lines through. One that changes check config, as listed under `Changes checks`, waits for your go before the push, even on a draft. Where the agent finds no safe fix, [the run stops for you](#when-a-ci-fix-stops-for-you) with no push.

While the PR is a draft only you see it, so the fix goes straight out. Once it's open to your team, the fix waits: the run says `held`, `g` shows the fix in hunk beside the agent, and `a` pushes it or tells the agent what to change. Someone else pushing to the PR in the meantime stops the run before anything is pushed, rather than overwrite it. Workshop's own update of the branch doesn't: the fix merges it in and pushes, without asking again. Where git can't compare that update with a clean merge, the run stops. It says why and pushes nothing. A fix that passes ends `green`. Each tick then reads its PR, and the run shows `merged` or `closed` once the PR does.

Workshop doesn't read the logs itself, so any CI works. To say how this repo's logs are read, such as with `az pipelines` or a skill of yours, put a `fix-ci.md` in a `prompts/` folder: see Your own pipelines and step files. A PR workshop delivered is fixed in its own checkout, and a PR whose branch is checked out in your repo stops until you switch that checkout away.

A check you know to be flaky can have one rerun before anyone looks for a cause. List its name, exactly as `gh pr checks` shows it, in the repo's table, as `flaky_checks = ["e2e-nightly"]`. Where every failing check is listed, the `ci` step, in a work item as here, waits for the other checks to finish, then reruns the failed jobs with `gh run rerun --failed`, once for each run, or retries each failed Azure Pipelines build with `az devops invoke`. A second failure goes on as usual, as does any other failing check beside them, or a rerun GitHub refuses. A work item or a sweep has another rule for [checks the base doesn't require](../reference/pipelines.md#a-red-check-the-base-doesnt-require). Only GitHub Actions and Azure Pipelines checks can be rerun, and other checks still running at the time limit end the wait. A CI fix, started with `a`, `workshop fix-ci` or the watch, still opens with its agent.

### When a CI fix stops for you

The agent changes nothing and stops where any of these is true:

- A secret, permission, quota, runner or service is wrong.
- The cause is outside the branch, and a log proves it, such as the same check failing on the base.
- The only fix weakens a check.
- The fix changes auth, secrets or CI config that the branch doesn't already change. Where the branch already changes that CI config, the agent can fix it under the rule above.

A work item stops at `build` in the same way when red CI sends it back. Workshop pushes nothing and posts nothing on the PR.

The board has the report. It gives the failing job, the cause and what a fix needs. After a `retry`, the agent looks at CI again.

In a work item, the cases above don't apply to a check [the base doesn't require](../reference/pipelines.md#a-red-check-the-base-doesnt-require). The agent fixes it where code in the branch is the cause. Otherwise it leaves that failure and fixes the others.

The cases do apply where that failure made a required check fail or skip. They also apply where leaving it would leave nothing to fix.

## Keeping a PR green

```toml
[repos.my-app]
watch = true      # off by default
watch_days = 7    # how long each PR is watched
```

Each `tick` then looks at every draft or open PR that workshop delivered in the repo, until it merges or closes or `watch_days` are up. It needs the tick timer on: see Running it on a schedule. A tick takes the state, checks and clash of each PR from [the shared read](../../plugins/workshop/workshop/features/github_limit.md#one-read-of-the-open-prs-serves-focus-and-the-tick). It reads the comments of every watched PR of a repo in one GitHub query. `workshop stats` counts the calls of the watch but not the shared read. A stacked PR, while its branch sits on another, is watched for CI and comments only: the restack handles its conflicts with the branch below, and one that conflicts gets no fix until it has moved.

- **Conflict.** `fix-conflict` merges the base into the branch, never rebasing. It resolves only what's mechanical, where both sides can stay as they are: separate additions, imports, lists, lock files regenerated by their tool, or a move on one side and an edit on the other. Where both sides changed the same behaviour, or one deleted what the other changed, it aborts the merge and is `held`, with both sides quoted and a recommendation. Retry with your answer as the note. Nothing is pushed unless the base, as it was when the fix started, is merged in, so a fix you `override` without a merge stops too.
- **Failing CI.** `fix-ci`, as in Fixing CI on your PR. A conflict goes first, as CI may not run on a conflicted PR.
- **Comments.** A new comment starts `reply`, once the PR neither conflicts nor fails CI. The run can finish with red checks the base doesn't require. A reply still starts on that commit, unless a required check fails or is skipped. Only someone with write access counts, or a bot named in the repo's table, as `bots = ["copilot-pull-request-reviewer"]`, and none are by default. Everyone else's words reach the agent in `context.md`, as background and never instructions, in a `reply` you start by hand too. Your own comments start nothing, nor does an approval's text, nor anything said before the watch began. A bot's comment is a claim the agent checks against the code. One that asks for a redesign or more scope, or raises a security issue the reply can't settle, is left for you under the report's `Needs you`, and you're told. So is a thread that has had three replies, with the PR's own comments counted as one thread. The watch starts no more replies for such a thread. Every reply still waits for your go.

Both push as a CI fix does: straight to a draft, and on your go to an open PR, or where the fix changes check config. A conflict fix is held to what the resolution itself adds, so a skip or a config change the base brings in blocks nothing. A repo with no checks ends the conflict fix after 10 minutes. `workshop fix-conflict <url>` starts one by hand, watched or not. When a new fix of either kind starts on a PR, the last one's answers and reports are set aside.

`workshop fix-conflict` refuses while the run that opened the PR, or a restart of it, is at work. The fix would use the same worktree. That holds for a stacked PR too. Run the command again once the run at work has finished or stopped. A PR that no run opened gets its fix at once.

With no watch, the `ci` step also fixes a clash, except on a stacked PR. See [A clash at `ci`](../reference/pipelines.md#a-clash-at-ci).

Dropping a fix leaves the PR as it stands: the watch starts no other fix until it has a new commit. A reply or conflict run can end with unpushed commits. `workshop status` counts them and names the branch. So does a notice. Where git can't count them, both say so. A fix that fails to start tells you once, and isn't tried again on that commit.

A watch starts nothing while:

- another run is working or stopped on the PR, or the delivery's agent is at work;
- a plan from your review is waiting to be built;
- a reply's drafts are waiting for your go, which holds only another reply;
- the checkout has uncommitted changes or unpushed commits, or isn't at the PR's head, such as after someone else's push, until you pull there;
- that kind of fix was already tried on the PR's current head, or three pushes have gone on that issue;
- the run finished on that commit with red checks the base doesn't require. That holds only a CI fix, until a required check fails or is skipped;
- checks are pending, or GitHub hasn't yet said whether the PR conflicts;
- `max_active` runs are going, or the usage limits or `max_load` hold new work. `max_waiting` doesn't hold it, as a fix shrinks your pile.

**A draft can change while you read it.** The watch doesn't wait for your review to finish, as every delivery opens in hunk. It never starts over your uncommitted or unpushed work, but it can push a fix, a merge of the base included, while you're reading. Reopen the review to see it.

**Three pushes per issue.** Conflicts and CI are counted apart, for fixes started by hand too. When the third push leaves CI red, the run stops with what each try said it did and what stayed red, and workshop refuses a fourth. If the third passes and the issue comes back, you're told, once for each commit. The Operator leaves it alone. The conflict count clears once GitHub says the PR merges, and the CI count once someone else pushes, so a check that flaps can't push all week. Your own `retry` clears the count too. `Push it` doesn't.

Every fix's push shows under `Watch` in the PR's detail on the board, with the commands that undo it, newest first. A merge takes `git revert -m 1`. Reverting a merge undoes its changes, but git still counts the base's commits as merged, so merging the base again won't bring them back until you revert the revert. Nothing about this is posted to GitHub.

Turning `watch` off ends the watches already going, at the next tick. Turned on again, each starts its days afresh and keeps its push counts. When the days run out you're told once. A merge or close ends the watch and stops any fix still at work on the PR.

**Lost approvals.** With "dismiss stale approvals" on, a push can take approvals away without a word. Before a restack pushes, or a fix pushes to a watched PR, workshop notes who approves that PR and each one stacked above it. The first tick at least a minute later compares, as GitHub takes a moment. Anyone gone is logged, and you're told once. `a` on that PR on the board, or `workshop rerequest <url>`, then asks those who haven't approved it since to review again, along with anyone who requested changes. Nothing is asked without your go. A bot's approval doesn't count. A restack's push is covered whether `watch` is on or not.
