---
type: Reference
title: "Workflow"
description: "How work is meant to move through workshop, from an idea to production and back to the next idea, and what you do at each point."
tags: ["workflow", "board", "gates"]
status: draft
---
How work is meant to move through workshop, from an idea to production and back to the next idea, and what you do at each point. There are three phases: dream it up on the Backlog, build it on Delivery and Review, and operate it on Operate, where deploys and sweeps turn up the next tickets. The [workshop README](../../plugins/workshop/README.md) is the reference for commands and settings.

The board is where you work. Open it with `prefix+shift+b`. When the installed workshop is behind `main`, its bottom line says so, and `u` runs `workshop update`. You don't need to keep it open: herdr's sidebar shows each run's state beside its workspace, and anything waiting on you for an hour gets a reminder, then one each working morning. A run that has [waited on you for 30 minutes](board.md) sends its own notice. That includes a talk and a draft in self-review, at any hour. Agents do the work, and you make the decisions. Nothing goes out in your name without your go.

## The path of a ticket

| Stage | What happens | Your part |
|---|---|---|
| Capture | An idea becomes a ticket, by hand or with `p` on the Backlog tab. Sweeps can propose tickets too | Type the idea |
| Prepare | `p` on a new ticket's Backlog card asks its size, then its risk. An S ticket has no talk and is queued as `designed`, unless its risk is high. M, and a high-risk S, have one talk with a fresh agent, or where the repo opts in, [a draft you mark up](tickets.md#a-draft-instead-of-the-talk). L, and a high-risk M, have two: requirements, which makes the ticket `planned`, then design, which makes it `designed`. Where the repo opts in, they are [prepared in parts](tickets.md#a-large-ticket-in-parts) instead: a short talk splits the ticket into sub-topics, each gets a draft, a talk or nothing, and a last talk joins them and makes it `designed`. `p` starts whichever is next, and on a designed or queued ticket that's the queue. Where the repo opts in, the M, draft and design talks may also propose [glossary terms and ADRs](glossary-and-adrs.md#glossary-and-adrs) for your yes, which the delivery commits in its PR. These aren't the standing decisions of `workflow.md`, and one out of shape stops your yes. A delivery without workshop's copy of the agreed ones stops before the build | Answer in the agent's pane. When it plays back a summary, your yes puts it on the ticket, with nothing to approve on the board. For a draft, send your notes from the annotate pane, then give your go on the revision in the agent's pane. Say `talk` there to turn the draft into the M talk, or `talk large` for the requirements talk. In parts, confirm each depth in the first talk, then answer each step in turn |
| Queue | The M talk, the draft's go, the join or the design talk ends by asking if it's ready and where it goes among what's queued. Where the work needs more than one PR, that talk also agrees the split and each PR's files, and [an overlap between parallel PRs](tickets.md#backlog) stops your yes until the split is fixed. Agents take tickets in that order as slots free up. A ticket can be held back from starting: [quarantined](../how-to/send-work-back.md#a-ticket-that-keeps-failing) after 3 failed runs, by the repo's [open-PR cap](commands.md#json-output), or by a [`profile-floor`](pipelines.md#a-floor-for-one-ticket) line that can't be used | Say so in the talk, or say no and read it first. `p` with its number queues it later, moves it, or takes it back out to `designed`. Adding the delivery label by hand works too |
| Build | An agent plans the tasks, and a fresh one builds them. At medium or high risk, an M or L ticket has [another agent write tests from the plan first](../how-to/change-a-pipeline.md#changing-how-a-step-works), after your approval where the plan needs it. They are kept from the builder. The builder works to the repo's [standards](../how-to/change-a-pipeline.md#changing-how-a-step-works) and lists where it departed. A [third fix never goes in](pipelines.md#pipelines) on a premise that has failed twice. The ticket's size and risk pick its profile (a split part takes its own size from the talk that split it): which steps run, their models and effort, how many times a failed check can send the work back, and a budget. S is lightest, L heaviest, and higher risk gets more. At high risk, an M or L ticket stops for your approval of the plan. A ticket never sized or rated runs as M at low risk. A [`profile-floor`](pipelines.md#a-floor-for-one-ticket) line in the ticket raises the profile, up to one that waits for your approval of the plan | Approve the plan where the profile asks for it, as for a high-risk M or L ticket. Otherwise nothing, unless it stops |
| Test | The repo's checks run, then [`proof`](pipelines.md#pipelines) holds the builder to its acceptance-criteria table, and [for a bug](pipelines.md#pipelines) sees the regression test fail at the base and pass with the change. Where the run has the [`acceptance-tests`](../how-to/change-a-pipeline.md#changing-how-a-step-works) step, as M and L tickets do at medium or high risk, it also runs the hidden tests written before the build, and any red goes back. The one exception is a done line you [passed by hand at `proof`](pipelines.md#pipelines). A pipeline of your own can then have [an agent run the app and capture each done line](pipelines.md#pipelines): off by default. One not shown goes back, and an app that won't run stops the run. So does a report with nothing to see in the app, unless the plan said so, and a lockfile the step changed or a process it left running. A [skip, xfail, retry or sleep](pipelines.md#pipelines) added to an existing test file goes back. Then a fresh agent reviews the work, and at medium or high risk a second one [reviews its security](pipelines.md#pipelines). That second agent also gets what [three scanners](pipelines.md#pipelines) find. At high risk both are held to a [stricter rubric](../how-to/change-a-pipeline.md#changing-how-a-step-works). Where a test can show a blocking finding, the review writes it, and `qa` in the rework [holds the change to it](pipelines.md#tests-for-blocking-findings) before the next review. Each [finding gets an outcome](pipelines.md#pipelines), a fault that was already there is handed on as a follow-up, and a settled one isn't raised again, even under a new id. At a review's round cap you can [rethink the approach](commands.md) instead of running it again | Nothing, unless it stops. At self-review you get any `unverified` criteria, where that step's captures are and what it couldn't see in the app, and the [`Changes checks`](safety.md#safety) list |
| Independent review | Where the ticket's [cell](pipelines.md#pipelines) sets `independent_review`, a fresh agent reads the ticket and the diff of each draft PR once the run is reviewable, and never a report of the run that built it. CI may have passed on the commit it reads. It then skips the repo's checks and full suite. It names the CI run and still runs the tests the diff touches. Passed means a check named `test` exists, and each one is `SUCCESS` with a link. Uncommitted changes or a failed read of CI give a full run. It writes its report and posts nothing. A clean verdict stops with a merge offer at the commit it read, which your one key approves and merges, and its non-blocking notes are in the offer. A blocking finding starts a reply run with the finding as its brief, and nothing is posted on the PR. A push after the review ends the offer, and you merge by hand | Press the key on the offer, or read the reply run's fix as for any reply |
| Self-review | A draft PR opens in hunk, with the reviewer's notes on the diff. The run's own agent, the one that planned the tasks, waits beside it to talk your comments through | `g` to go there. Comment, send with `prefix+shift+s`, and talk it over. When you agree a plan, the agent writes it, and workshop builds, checks and reviews it again before the draft comes back. Then workshop tells the agent, if it's still there, each verdict and what to read again. Where the plan itself is wrong, `workshop reject <key> <note> --to tasks` [sends it back](../how-to/send-work-back.md#sending-work-back) instead. Finish with `prefix+shift+u` |
| Team review | The PR is marked ready for reviewers | Ask for review, and answer comments with `a` on the Review tab |
| Deploy | A merge to `dev` or `preprod` shows as `preprod`. A merge to `main` or `master` shows as `in prod` and closes the ticket. [`M`](../how-to/deploy.md#deploy) merges only the head commit you confirmed. A draft is marked ready first, and where that starts checks, it merges once they pass. After a merge the worktree goes, and [`workshop tidy <key>`](commands.md#commands) retries one that stayed | Do any listed release steps, then answer. A release step in the live-check form runs by itself on a scratch repo once the PR is in prod, and a pass closes its line (see [Deploy](../how-to/deploy.md)). Answer `Waiting on data` where they wait on data |
| Analysis | A ticket with the `analysis` label skips Build, Test and Self-review. An agent plans the questions, a fresh one reads the sources, and the first writes a report. A third agent checks each claim against its source. On your go, each publisher posts it to its place and gives a link. Workshop then posts the summary, the links and the whole report on the ticket, and moves it to `done`. No PR opens | Read the summary and the places it proposes on the board. Approve, answer `places:` and other places, or send it back |
| Maintain | Scheduled sweeps look at dependencies, docs, the backlog, logs and what keeps failing. The [`learn` sweep](../how-to/run-on-a-schedule.md#maintain) proposes one guard for each thing that keeps coming back, and only once | Approve or skip what they propose |

Workshop also logs what an [automatic approval](cost-and-trust.md#shadow-verdict) would have decided at each gate and handover, which `workshop stats` sets beside what you did. You can switch on [auto-approve](cost-and-trust.md#auto-approve-eligibility) for an eligible source. Its `S-low` draft that passes then skips Self-review. Workshop marks it ready and sends you a notice. After delivery, a [scorer](cost-and-trust.md#scorers) you set up grades a sample of the work to show drift in `stats`, and nothing acts on that either.

Delivery owns a ticket until your self-review lets it go with `prefix+shift+u`. From then the PR is managed on the Review tab, and Delivery keeps one line saying `in review`. A review ends in a merge, and the ticket moves to the Operate tab.

## What holds a run to account

A run is checked before it starts, while it works and as it merges, so you needn't take an agent's word for it.

| Gate | Checks | Sends back | Reaches you |
|---|---|---|---|
| [Standing decision proposals](lead-agent.md#what-it-keeps-and-what-it-proposes) | Your answers at stops, kept on this machine, for what recurs or holds beyond its ticket | Nothing | A notice, then `workshop decisions`. Only your `go` writes a line the lead agent may answer from |
| [Weekly digest](../../plugins/workshop/workshop/features/digest.md#the-weekly-digest) | Once a week, the figures of `workshop stats` and the latest export, ranked by a fixed rule | Nothing | A notice, then `workshop digest`: up to 5 cards, each with one action. Your `go` or `no` only records the pick, and nothing is filed |
| [Workstream reconcile](lead-agent.md#reconcile-on-merge) | When a part of a workstream merges, or the layer below another gets new work or a conflict, what changed for the open parts, from what the build wrote and its diff. A layer closed or dropped is only logged as a change of scope | Nothing | A notice, then `workshop reconcile`: a card for each sibling whose ticket now says something wrong. Only your `apply` adds a note to that ticket and a new brief to a sibling that hasn't landed. Where the layer below merged, the layer above's brief is written again by itself |
| [Follow-up tickets](lead-agent.md#follow-up-tickets) | After a merge, each unfixed `note` and `pre-existing` finding is drafted as a ticket, and checked against the open ones | Nothing | A notice, then `workshop follow-ups`. It files nothing |
| [Standards and departures](../how-to/change-a-pipeline.md#changing-how-a-step-works) | The change against a short list of rules, not the code around it | A break that changes behaviour. Others wait as notes | Each departure and its reason, in the PR |
| [Premise reset](pipelines.md#pipelines) | Whether the last two failed fixes blamed the same thing | The next round may only diagnose | A stop, if the diagnosis supports nothing new |
| [Decision card](board.md) | The card in `ask.md`, or under `## Decision` in a gate's report: an ask of 15 words, one to three `Why now` lines of 15, one to three options of 20 and a recommendation of 15 that names an option | A missing or broken card, once, with the limits it broke | The card, or the report with a note if the second one breaks a limit too |
| [Acceptance criteria](pipelines.md#pipelines) | The builder's table: each criterion has a status, each `pass` has evidence | A `fail`, a missing table or a bare `pass` | `unverified` rows, and the table in the PR |
| [Bug red to green](pipelines.md#pipelines) | The regression test fails at the base and passes with the change | A test that doesn't do both | `unverified`, where the repo has no `test` command |
| [Tests for blocking findings](pipelines.md#tests-for-blocking-findings) | The test a review wrote fails at the code it read and passes with the rework, where the repo has a `test` command | A test that still fails or isn't landed, unless the finding is disputed | A stop once `qa`'s rounds run out |
| [Hidden acceptance tests](../how-to/change-a-pipeline.md#changing-how-a-step-works) | Tests written from the plan's done lines before the build, at medium or high risk on an M or L ticket | A red or timed-out test | `unverified`, where the repo has no `test` command. A stop, where a file is in the way of one, or a committed file at a test's path differs from it |
| [Hidden tests reached](safety.md#safety) | Each round of a step after the tests are written and while proof doesn't have them copied in: a call naming their folder, or an output holding a line of a test | Nothing: it's a flag, and no verdict changes | A `Hidden tests:` line on the run's card and in the handover, saying which step, and whether the call was refused. Never a line of a test |
| [Weakened tests](pipelines.md#pipelines) | Skips, xfails, retries and sleeps added to existing test files, on a build or a CI, conflict or reply fix | Any such line | A stop once the rounds run out. `workshop pass` lets them through |
| [Secrets](safety.md#safety) | File names and added lines, in workshop's commits and the agents', and each new standing decision | An agent's own commit that holds one stops the run. A decision that holds one isn't written | What was left out of a commit or is in the branch's, by file and line, in the handover |
| [Changed check config](safety.md#safety) | Files that set tests, lint, types, coverage or CI | Nothing | The `Changes checks` list in the handover. A CI or conflict fix that changes them waits for you, even on a draft |
| [Review findings: outcomes, pre-existing, no repeats](pipelines.md#pipelines) | Each finding's kind, and what became of it | Only `blocking` ones | Notes in hunk, old faults as possible follow-ups, and calls only you can make |
| [Security review and high-risk rubric](pipelines.md#pipelines) | Security faults, at medium and high risk. At high risk, both reviewers against the rubric too | Only `blocking` ones. A scanner hit alone sends nothing back | Notes in hunk marked `security:`, old faults and notes in the handover, and `security.md` in the run's folder |
| [Main checkouts](../how-to/run-on-a-schedule.md#keep-checkouts-level) | The checkout of each repo in the config, once an hour and after a merge | Nothing: it moves only by fast-forward, from a clean checkout on the default branch, and leaves any other as it was | One notice for each reason a checkout was left behind GitHub, and a `check_failed` event when a fetch fails |
| [Quarantine](../how-to/send-work-back.md#a-ticket-that-keeps-failing) | Runs of one ticket that failed in a row | Nothing: the ticket won't start | One notice, with why each run stopped |
| [A ticket that can't start](commands.md#json-output) | Its repo's pipeline, prompts and git identity | Nothing: the other tickets go on, and it's tried again each tick | The reason, in `workshop status` and on the board's Backlog |
| [A herdr that doesn't answer](lead-agent.md#what-it-keeps-and-what-it-proposes) | An agent's or pane's lookup, asked a few times in a tick, then not again until the next | Nothing: no answer isn't a death, so every run stays as it was | A tick waits no longer than one lookup's worst case, and the board's status line says herdr isn't answering until it does |
| [Open-PR cap](commands.md#json-output) | Unmerged delivery PRs against `max_open_prs`, when set | Nothing: the timer starts no more | The reason, in `workshop status` |
| [Shared files](commands.md#json-output) | The files of a queued ticket, or of a run as its `tasks` ends, against those of each delivery in its repo that is building or came first. It waits until that PR opens, or merges with `overlap_waits_for = "merge"` | Nothing: the timer starts the ticket once the files are free. A ticket with no talk list waits after `tasks` instead, and goes on by itself | The run it waits for and the path, in `workshop status` and on the Backlog, or on the run that waits after `tasks` |
| [Merge at the approved commit](../how-to/deploy.md#deploy) | The PR's head is still the one you confirmed, or that commit with the base merged in and nothing else. With `merge` in `[lead] act`, the green head of a conflict fix by workshop counts too. The PR is not a draft again, and no run is at work on it | Nothing: the merge is refused, and a go saved while it waited for checks ends | The question again, at the new head, or a line in `workshop needs-you` that says why the go ended |
| [Merge against the base](../how-to/deploy.md#deploy) | No file the PR changes has changed on its base since the commit its checks tested, where the PR is behind its base. Where workshop can't tell that commit, it counts from where the branch left the base. Each check the base requires is on its head, and each PR below it in a GitHub stack is up to date | Nothing: your PR is brought up to date and merges once its checks pass | The detail on the board |
| [Red base](../how-to/deploy.md#deploy) | CI on the commit of each merge workshop made | Each later merge into that branch, unless the PR's branch has that commit and its head passed the failed checks. For a check that runs on the base alone, rerun it there or merge on GitHub. The stop lifts once the failed checks run and pass, there or on a newer commit. A renamed check needs a hand fix | Needs you on the board, and `workshop needs-you` |
| [Chores the lead does alone](lead-agent.md#chores-the-lead-does-alone) | What `[lead] act` lists. It pushes a conflict fix and merges on your go after it. It runs a step again after a usage reset. With `fix`, it sends a run back twice from [the `ai-review` cap](lead-agent.md#the-review-cap) | Nothing where `act` is empty, the default | A `lead_acted` event for each chore, on the board's log |
| [Learn keys](../how-to/run-on-a-schedule.md#maintain) | What recurred on two PRs or more | A proposal its runs don't back is dropped | One proposed guard each, for your go |

Workshop itself is tested too: [replayed evals](../../plugins/workshop/evals/README.md#the-free-lane) run its engine on every PR with no model, and in the paid evals of its prompts a [leak canary](../../plugins/workshop/evals/README.md#the-leak-canary) catches a run that read its own answers, which then counts as unknown.

## Reviewing a PR

The Review tab works like Delivery: Needs you, With agents, With people and Snoozed, then a `Done lately N` count. A draft you opened yourself, with no run behind it, shows under Needs you as `draft`. What reaches you comes from one list, so a tab's count, Now, the reminders and the sidebar agree. A run on a PR that merged without workshop handling it settles and leaves Needs you, and a done run with no open PR settles after `done_hours`. `z` puts an ask aside until later. See `docs/reference/board.md`.

1. `a` on someone else's PR runs the repo's checks and a fresh AI review. The row shows `working`, under With agents, and its detail shows the stages.
2. When it's done, the row moves to Needs you as `check`. Its detail gives the AI's recommendation and what to do next, then a four line briefing to read before the diff: the intent, what the code delivers against it, the challenges, and the recommendation.
3. `g` opens hunk with the AI's notes on the diff, and the reviewer beside it. Ask it anything. It changes nothing and posts nothing.
4. Keep, change or drop the notes, then post with `prefix+shift+u`. What you post is the review, and it's all on GitHub, so the workspace and checkout go whatever you chose, and you're back on the board. The row goes back to the PR's own status.

New commits offer `a` again, in a fresh checkout, for a review of what's changed.

`a` on your own PR with comments has an agent draft the fixes and replies. A small fix runs the repo's checks. A bigger change comes to you first as a plan, and your yes builds it, then checks and reviews it as a ticket's work is. Nothing goes out yet: the row moves to Needs you, and its detail shows each reply. `g` opens the fix in hunk beside the agent, so you can tell it what to change. `prefix+shift+u` then pushes the fix and sends the replies, and a reply about a fix names its commit. That also re-requests review from whoever asked for changes, on GitHub, and the reply's workspace and checkout go, as with a posted review. On a PR workshop delivered, the checkout and workspace stay with the delivery, and only the reply's panes close. If you push fixes some other way, the row says `re-review`, under Needs you, because GitHub keeps showing changes requested until it's reviewed again, and `a` asks for another look. A reply to an inline comment joins that thread. Comments in a review's summary have no thread on GitHub, so those replies are general comments that quote what they answer.

`a` on your own PR with failing CI has an agent find out why and fix it, and it comes before comments. On a draft the fix is pushed, and workshop watches CI until it passes. Once your team can see the PR, the fix waits under Needs you as `decide`: `g` shows it in hunk, and `a` pushes it or says what to change. A failure outside the code, such as a secret or a runner, stops at `fix` with what you need to do.

In a repo with `watch = true`, workshop starts that CI fix itself for a PR it delivered, and merges the base in when the PR conflicts. A conflict that needs a choice stops at `fix` with both sides, and so does an issue that three pushes haven't settled. It also starts a reply when someone with write access, or a bot you named, comments, and that waits for your go like any other. The PR's detail lists each push under `Watch`, with how to undo it. See the README, Keeping a PR green.

Posting asks what the review should be. These are GitHub's own review types, and your inline comments and PR comment go with whichever you choose:

| Choice | On GitHub |
|---|---|
| Comment | Your comments, with no verdict |
| Approve | Your comments, plus your approval |
| Request changes | Your comments, plus a verdict on the whole PR. GitHub doesn't tie it to any one comment. If the repo requires reviews, it can't merge until you approve or the review is dismissed. It needs a PR comment saying what you want |
| Draft | A pending review only you can see, to finish on GitHub. The PR itself doesn't change |
| Cancel | Nothing leaves. The notes stay in hunk |

One key picks, with no enter. Enter on its own cancels. Approve and Request changes aren't offered on your own PR, because GitHub refuses them from the author.

## When something needs you

Anything that needs you says what you do next.

| Word | Means | What you do |
|---|---|---|
| `fix` | Something went wrong: a failure, a time limit, a command whose process died, an agent that's gone, or your PR's CI | Read why, then choose |
| `decide` | It stopped as planned, at a gate or with a question, or a Prepare talk waits for your answer | Read what's shown and decide, or `g` to answer in the talk |
| `check` | An agent's work waits for your check: your draft's self-review, AI review notes, or replies | `g`, then `prefix+shift+u` when you're happy |
| `merge` | Your PR is approved | Merge it on GitHub |
| `respond` | Your PR has comments or changes requested | `a` has an agent draft the fixes and replies |
| `review` | Someone's PR needs your review | `a` starts the AI review |

Everything else says `working` with an agent, `waiting` on people, or how it ended: `merged`, `closed`, `dropped` or `done`.

Where a pipeline has the [`evidence` step](pipelines.md#pipelines) and it couldn't run the app, such as for a login, MFA or a missing service, it shows as `fix`: the report says why. It also stops where every criterion is listed as not visible in the app and the plan didn't say the change has no visible part, where the step changed a lockfile, or where a process it started is still running: the reason names them.

The board shows the reason and the report, so you shouldn't need to open the workspace to decide.

## Answering

Press `a` on anything stopped for you. A card opens at the bottom with a short brief and the question, the options, and room to write your own. Up and down choose, or just start typing, and enter confirms. If that run has another question, it follows straight away. When it's done, the board tells you and moves to the next thing that needs you, for `a` to pick up. `d` drops the run. When one answer isn't enough, choose Talk it through: Claude opens beside the run, already briefed on why it stopped, and the run waits until you come back and answer it. `workshop talk <key>` does the same from a terminal.

An answer or retry note goes to a live agent even with every slot full. More than `max_active` runs can then be going until some stop or finish.

With every slot full, an answer waits if its step needs a new agent. It also waits if herdr can't say the agent is alive. Workshop keeps it in `answers.md`, and `workshop status` says `answer queued, waiting for a free slot`.

A tick with a free slot sends queued answers before it starts new tickets. It sends the oldest first. Until then the row leaves Needs you and says `waiting`.

A build agent that works for `stall_minutes` with no new commit gets `stalled` on its row until it commits or reports. The mark never stops the run.

Workshop keeps what you answer, and the lead agent may propose a standing decision from it, which `workshop decisions` asks you about. See [what it keeps](lead-agent.md#what-it-keeps-and-what-it-proposes).

The card is the lines the agent writes for you: the ask, one to three `Why now` lines, one to three options with their cost, and a recommendation that names one of them. The card opens with the recommended option first and picked, and enter on an agent option sends its words. You should be able to decide from it alone, and the full report stays in the panel above. Several decisions get a card each, with a line on how they fit together, and your answers go back as one. A card that breaks a limit, or is in the old five lines, shows the report with a note that it didn't parse. A stop workshop makes itself, such as a failed step, a gate with no card or a push decision, shows the same card: its reason, then the options of the stop with the first recommended, and drop it last. Where the lead agent leaves an agent's question, it writes a sharper card. The board takes the ask, the `Why now` lines and the reason from it. The option rows always hold the agent's own words. Where the two asks differ, the card also shows the agent's ask. An option that isn't picked is cut after a few rows. The agent's own card stays in the run's detail.

An agent's question has no options, only your answer. A sweep asks about its proposals one at a time, and nothing happens until you've answered them all. Your own words are guidance: the agent acts on them and everything goes ahead, and you're only asked again if it has a real question. In a `learn` sweep only what the agent changed or added is checked again after your guidance, and an approved proposal the agent changed is never dropped: if its rewrite isn't backed, the sweep stops and says why. One the rework added that you approve, and that isn't backed, is skipped, and the sweep lists it as left alone, with its reason. A skipped proposal isn't proposed again. If an approved one can't be done, the sweep says what it left alone and why.

To treat a failed step as passed without running it again, use `workshop pass <key>`. It's a rare override, so it's on the board only where a fix stopped on someone else's push, before its own push or after.

A fix that's watching checks goes on by itself when [workshop brings its PR up to date](../how-to/deploy.md#deploy). An update that lands before the fix has pushed is merged into it first. Where someone else pushed, it stops without overwriting them, and you can have it go on from the PR's head, merging it into a fix that hadn't pushed, or pass the step. If merging that update into the fix fails, the run stops at `fix` with the git command to run, and only a retry goes on from there.

After a delivery is dropped, the ticket stays open with a comment and a `dropped` state, so you can close it or start over with `workshop start <repo> <key> --restart`. Dropping removes its worktree, local branch and workspace if they hold no work. Uncommitted or untracked files keep all three. So does a branch other than the run's own in the checkout, or a check workshop can't make, such as when `gh` fails. So does a proof that left the base's files in the checkout. A delivery also keeps them for a commit that isn't on the base or in a merged PR. A run on a PR keeps them for commits the PR lacks. It keeps them too for its own commits on an unmerged PR, unless it's a review. A branch that gains a commit during the drop stays. Workshop sends you a notice. A checkout another run uses stays. `workshop status` lists each checkout or branch workshop kept, and why. Dropping a prepare or a sweep follows the same rules and leaves the ticket as it was.

`git status` can't see some work, so a drop checks for it too. So does the tidy when a PR merges. The checkout stays for any of these:

- A `.env*`, `*.db` or `*.sqlite*` file that git ignores, with no equal copy in the main checkout. Cache folders such as `node_modules` don't count. Other ignored files go with the checkout.
- A file marked `assume-unchanged` or `skip-worktree`. A sparse checkout stays for this reason.
- A submodule repo in the git folder of the worktree. So does one in a `.git` folder inside the submodule. A clean one counts too. `git submodule deinit` leaves the first kind behind.
- A run on a PR whose branch doesn't start with `workshop/`. Workshop has no record that it made that worktree.
- One of these checks failing to run.

Workshop sends you a notice with the reason. Workshop also makes these checks where a step after the merge waits or goes to your list.

In delivery, everything you do leaves a comment on the ticket, so the ticket is the full history. Prepare and sweeps touch a ticket only on your go.

## What a sweep looks at

Nothing is searched for. A sweep only sees what its `[repos.<name>]` table in the config points at, and a repo has no sweeps until you list them with `sweeps = { docs = "monthly" }`.

| Sweep | Looks at | Set by |
|---|---|---|
| `deps` | That repo's dependabot alerts and PRs, and its lock files | The repo's `path` |
| `docs` | That repo's docs against its code, and its last 30 days of commits | The repo's `path` |
| `backlog` | That repo's open tickets. On GitHub, its issues. On Jira, tickets with the repo's label that aren't done | The repo's `source` or `sources`, and `label`. With [several sources](tickets.md#several-sources), each key starts with its source's prefix, such as `gh:301` |
| `logs` | Whatever the repo's `logs` command prints, such as a Databricks or `az` query. Without one it proposes nothing | `[repos.<name>.commands]` |
| `learn` | The rounds that failed on that repo in the last 90 days, and what people said on its PRs, as workshop kept them. It proposes a ticket for a guard against what recurs on two PRs or more, and standing decisions for `workflow.md` | The repo's runs on this machine |

Every sweep also gets the repo's open tickets, so it doesn't propose what's already there. Tickets in the delivery queue are listed, marked as queued, so they aren't proposed again, and can't be touched, nor can those being worked on. With [several sources](tickets.md#several-sources) the list covers all of them, and the repo's `sweep_into` says which one a proposal is filed in, the first listed by default. Into a Markdown inbox, a proposal waits in its `held/` folder, and a tick doesn't build it until you move it up into the intent folder, or start or queue it by its key.

## From outside the board

On a `fix` or an agent's question, a plain comment of your own on the ticket counts as an answer, and closing the ticket counts as `d`. A running run is also dropped before its next step starts when its ticket is closed, unless its PR has merged. A PR it has already opened stays open. They're read at the next tick, or on `r`. An agent's question answered anywhere but on the ticket gets a `No longer needed:` comment under it. The same actions exist as commands and ticket comments:

| Key | Terminal | On the ticket |
|---|---|---|
| Enter on `a` | `workshop retry <key>`, or `workshop approve <key>` at a gate | `/ai retry` |
| Words on `a` | `workshop retry <key> <note>`, or `workshop reject <key> <note>` at a gate, which can name an earlier step with `--to`. A stopped run takes `--to` on `retry` in the terminal, or from the board. The board needs an earlier step to send back to. The one way on must be to run the step again. The board offers no send back while changed hooks wait for a yes. A stop for a committed secret has none either. A stop whose reason or report holds a card [never gets one](../how-to/send-work-back.md#sending-work-back), and nor does a ticket comment | Any comment |
| Not on the board, unless a fix stopped on someone else's push | `workshop pass <key>` | `/ai pass` |
| `d` | `workshop drop <key> [reason]` | `/ai drop`, or close the ticket |

Gates are the exception: they're answered only from the board or the terminal, never from the ticket.

## Whose rules apply

Agents work inside the team's repos, so they meet the repo's own guidance too: its `AGENTS.md` or `CLAUDE.md`, skills, plugins and hooks. The split is fixed, and you choose the exceptions:

- **The repo decides its conventions:** code style, tests, its commands, domain rules.
- **Workshop decides how work moves:** steps, branches, stacks, reviews, PRs, what gets posted, replies to threads, ticket moves. A repo flow that would do these on its own, such as a ticket-to-PR plugin, is declined, so one ticket never runs through two pipelines.
- **Where workshop has no rule,** such as prose style or commit messages, the repo's guidance applies.
- **Your exceptions** go in a `workflow.md` for all repos, and one for a repo that differs: keep a repo's stack tool, use your own review or prose skill. Workshop runs and your own sessions both follow it, and `workshop doctor` names the files in use.

The workshop README's [Changing how a step works](../how-to/change-a-pipeline.md#changing-how-a-step-works) has the file's locations, an example, and how your own skills relate to a repo's.

What carries over between runs and repos, and why there's no separate memory store, is in [Memory across runs and repos](../explanation/memory.md). Why agents aren't handed a generated code map is in [A code map for the agents](../explanation/code-map.md).
