---
type: Reference
title: "Board"
description: "`prefix+shift+b` opens the board in a `workshop` workspace at the top of the list, and opening it costs no tokens or API calls."
tags: ["board", "keys"]
status: draft
---
## Board

`prefix+shift+b` opens the board in a `workshop` workspace at the top of the list, or goes back to it if it's open. Quitting closes that workspace. Opening it costs no tokens or API calls: it reads run files, the event log and the backlog snapshot. Its bottom line says when the installed workshop is behind `main`, from a look the `workshop sample` timer takes once a day, with the schedule on or off. Then `u` runs [`workshop update`](commands.md#commands), and the footer offers it only then. A refusal or a going back shows its reason until you press a key. `q` waits while an update runs. After an update the line says to quit and reopen the board, as the open one runs the old code. After a notification that something needs you, it opens on Now with that item picked. A click on the notification does nothing, so its text names the key.

The board opens on Now: everything that needs you, across all tabs, in the order to clear it and with how long each has waited. Then comes what merges by itself, what is held, what's with agents and what's up next.

### Rows

Every tab but Backlog, Shipped and Usage draws a row the same way: the symbol of the tab it belongs to (`▸` Delivery, `⌕` Review, `⟳` Operate), plain if it's yours and grey if it's someone else's, then its word, the name, the title, who it's with, its age and a CI dot: green passing, red failing, amber running, grey no CI. On something waiting on you the age turns amber after an hour and red after a working day, counted in your hours (see `[throttle]` under Limits), so a weekend off doesn't count. A day there is the average length of the days you list. A PR's age there is how long it's been yours to move, not when it last changed. Narrower than 100 columns, the who column goes so the title keeps its room. The row of a run with a PR has the work item and the PR number, such as `app/1099 #1112`. A listed PR with no work item reads `app#1112`. `/` filters the list as you type, enter keeps it and esc clears it. So the work item or the PR number finds the row. A row under Needs you starts with [the number of its decision](../../plugins/workshop/workshop/features/asks.md), the same one `workshop needs-you` and the Principal chat use. It says what is asked in place of the title. A draft for your review keeps its title. Where a reply or a fix is folded in, the number is for the run the keys answer. A tab's count is what waits on you there, and it turns yellow when something new has arrived since you last opened it. The bottom line says when the backlogs and the PR lists were each last updated. It also says which couldn't be.

On your open PR, the title starts with what holds its merge, such as `(checks red)`. That covers red or pending checks and open threads. `(after 4)` means it sits on the PR for `4`, and `(merge order)` means it merges after another step. A draft with no approval says so, unless the repo sets `merge = "admin"`. The board saves nothing about a clash, so no row has one.

In a board message, a `workshop` command in backticks gets its own row. So does one with a link or a `repo/key`. Commands and URLs stay whole. A long one runs past the edge of the board, or wraps at the edge of the screen.

### Sidebar, notices and keys

You don't have to watch the board. Each run's state shows beside its workspace in herdr's sidebar, as `held` in colour while it waits on you, followed by what the run has spent, as in `working $8.10`. Install adds that to herdr's space rows, so if you've set `[ui.sidebar.spaces]` yourself, add `"$workshop"` to your own rows instead. Rules of your own on it need `starts_with` rather than `equals`, which stops matching once there's spend. A run under Needs you for 30 minutes sends one desktop notice, at any hour. That means a stop, a talk on your turn or a draft in your-review. An unsent review or unsent replies count too. The notice holds its key and what waits on you. It can come 5 minutes late, as the `workshop sample` timer sends it. A snoozed or settled run sends none. A new stop or turn sends a new one, as does a run that finishes again. A notice sent in working hours stands for that day's reminder. A PR with no run, or a red merge, gets no such notice. After a notice sent out of hours, the reminder comes at the next working look. Anything with no notice gets one notification after a working hour. All of it then gets one each working morning while it still waits, all in one. It comes from `workshop sample`, every 5 minutes, which reads local files only and makes no API calls. Once your pile spans more than one repo, Now starts with a chip per repo and its count. Clicking one filters the list to that repo, and clicking it again undoes it. Tab and Shift+Tab switch views. Tabs, rows and the buttons along the bottom work with the mouse as well as the keys, and the wheel scrolls. Clicking a row opens it. Dragging selects text inside the list or the panel and copies it on release, with `wl-copy`. Shift+drag is your terminal's own selection, across the whole window.

### Groups and tabs

Every tab but Backlog, Shipped and Usage groups rows the same way, with a count in each heading: Needs you, Merging by itself, On hold, With agents, With people and Snoozed. A heading with no rows doesn't show. One list decides what needs you, and the tabs, their counts, the reminders and herdr's sidebar all read it, so they agree. Each run has one home tab: Backlog while you prepare a work item, Delivery until its PR leaves draft, Review from then on, and Operate once workshop has seen its merge. A run on a PR with no delivery, such as a review of someone else's PR or a reply on your own, lives on Review. A reply, CI fix, conflict fix or second AI review on a work item's PR folds into that work item's row, which takes the word of whichever is closest to done and names the helper in brackets, as `[reply]`. Its detail opens on the helper that waits on you. Finished work is a count, `Done lately N`, until `s` lists it, and `/` still finds its rows. `s` on Now lists what's snoozed in the same way.

#### What waits, but not for you

Rows under Merging by itself and On hold have no number on the board. They don't count on a tab and send no reminder. `workshop needs-you` still lists each of their runs that has stopped or finished.

- **Merging by itself** holds a finished work item that [the tick merges](../../plugins/workshop/workshop/features/land.md), and any PR you gave a go. The row says what the merge waits for, such as `after 1132`. It moves to Needs you where [the merge is yours to make](../../plugins/workshop/workshop/features/land.md#where-the-board-lists-it).
- **On hold** holds a run you put on [hold](../../plugins/workshop/workshop/features/hold.md), with the reason.

Where another run on the same PR waits for you, the row is under Needs you instead.

#### Questions from the Principal

An open [question from the Principal](../../plugins/workshop/workshop/features/asks.md#a-question-from-the-principal) is a row on Now alone. It says `ask` and `Principal`, then the question. `a` opens its card, and `enter` on the row shows it in full. It gets no notice after half an hour, as that is for runs. Its reminder comes after a working hour, then each working morning. `z` puts it aside. It belongs to no repo, so it stays in view when a chip narrows the list. If someone has dropped the question, your answer changes nothing and the board says so.

The question [whether to queue a work item](../../plugins/workshop/workshop/features/gate_pick.md#a-work-item-that-is-being-planned) is such a row too. It has the work item in place of `Principal`.

### Settled and snoozed runs

A run settles, and leaves the live lists, when its PR has merged and workshop never handled that merge, as with a reply, or a delivery with no `merged_by`. It also settles when it is done, has no open PR, and has had no new event for `done_hours`. What waits on a person never settles by time: a draft at your review, a run at `preprod`, a run waiting on data with people, an open PR with reviewers, and any ask after workshop handled the merge, such as the release gate, the after-merge step and the live check. The merge does not settle a card for what a second AI review found on that PR. A settled run stays in Done lately on its home tab for `done_hours` from the time it settled, and for 72 hours on Operate. Workshop keeps each settle in `settled.json` in the state folder, so it holds once the merged PR leaves the snapshot. A new stop ends a settle. A run that stops or waits after settling is back under Needs you. There are two exceptions. A landed run stays settled. That is one whose work has ended, as when its PR merges. So does a run whose PR merged without workshop, while the snapshot lists it. Stops are logged to the whole second. One already logged in the second a run settles doesn't end that settle. The board and `workshop sample` read local files only to work this out, and make no API calls. `workshop needs-you` leaves out a settled run, and so does the count for `max_waiting`.

`z` on a row under Needs you puts it aside, for an hour, until the start of your next working day (from the hours in `[throttle]`), or until it changes: a new status, step or reason for a run, and a new state or head for a PR with no run. A snoozed ask leaves Needs you, the tab counts and the reminders, and its run reads `snoozed` in the sidebar, which no colour rule matches. `max_waiting` still counts it, and `workshop needs-you` still lists it. `z` on a snoozed row wakes it. In the sidebar, a run that merges by itself reads `merging`. One on hold reads `held`. Snoozes are in `snoozed.json` in the state folder, so they last past a restart and reach a board open in another pane. The sidebar words `held` and `drafted` keep their spelling.

### The run timeline

Opening a run shows its steps as a timeline under stage headings, where green is fine, amber waits on a person or had to go round again, and red has stopped, with rounds, verdicts, cost, the log and what to run next. Under the running step is the proof it's alive. A command such as `qa` shows its last three lines of output and how long ago they came. CI lists each check with its state, how long it has held that state, and its link. An agent shows when it last did something, and Copilot when it was asked. A step quiet for 10 minutes, or a check stuck for 20, shows in yellow.

### Operate, Backlog and Review

Operate holds what comes after the merge: work items waiting to reach `preprod` or `in prod`, release steps that need you, and sweeps, with when each last ran and runs next. What they turn up becomes new work items on the Backlog. The Shipped tab after Operate lists delivered work by week: see [its page](../../plugins/workshop/workshop/features/shipped.md). Backlog is [one list](#the-list-on-backlog). Review lists PRs in review, yours and others', in the groups under [Groups and tabs](#groups-and-tabs). Waiting on you, someone's PR says `review`, and yours says `respond` to comments, `fix` for failing CI, or `merge` once approved, or where [nobody has to review it](work-items.md#prs). Waiting on people, who says the reviewers or the author. While a run is live, its word shows instead. A yellow title means someone else reviewed it before you. Needs you is in the order to clear it, closest to done first, on every tab: `held`, `fix`, `ask`, `check`, `merge`, `respond`, `review`, oldest first within each. When the row you've selected stops needing you, the top one is selected. The detail gives the same word with the reason beside it, and the stages are under Workflow. Reviews and replies live here. Drafts aren't in review, so a delivered one stays on Delivery until your review lets it go, then moves to Review and leaves Delivery, and a draft you opened yourself shows under Needs you as `draft`. Enter shows the next move, the agent's briefing, the workflow, then reviews, threads and comments from the last refresh, with open threads first and `blocking:` comments in red. `g` goes to a run's workspace, with hunk open on a draft PR, and `o` passes on the PR's link, and `r` refreshes the backlog and PRs, which makes API calls but uses no tokens. Anything you do, from the board or a finish popup, does the same once and quietly, and if GitHub's hourly limit runs out it waits 10 minutes. On a window 130 wide or more, Now, Delivery, Review and Operate show the selected item's detail in a panel beside the list. It opens with [what the item asks of you](../../plugins/workshop/workshop/features/question_first.md), with keys for that under it. The other actions are on the bottom row. Clicking a row selects it, the wheel over the panel scrolls it, and so do Page Up and Page Down. Enter still opens the detail full width, where up, down and the wheel scroll it, as in the panel. A click opens a report there. `w` draws the whole board 56 columns wide for a phone: Collie and other phone clients mirror the pane at your desktop's size, so the board can't tell. Only the current tab keeps its name in the header, and the keys and the status line wrap onto more rows. `w` again goes back.

#### The list on Backlog

The Backlog is one list the width of the window. Its sections are `Next, in order`, `Designed`, `Planned` and `New`. The first is the queue, in the order work starts.

Work items [labelled `priority`](work-items.md#putting-a-work-item-first) come first, from any repo. Then the rest go repo by repo, each in the order of its queue. A row in the queue starts with its place there, which a filter doesn't change.

Each row ends with the size and risk from the labels of the work item. With no size label, or two, the size is blank. Risk works the same way. On a narrow window the board cuts the title and keeps the size and risk. A `repo/key` over 24 characters is cut at any width, the repo name first.

A skipped work item says why after its title. A work item in a talk has the state of the talk there. Open a skipped work item to read a long reason in full.

- Up and down go through every row.
- Left and right go to the first row of the section before or after.
- Enter or a click opens the work item, or its talk.
- `p` offers the selected work item first, or takes another work item or an idea.
- `Q` queues the selected `designed` work item at once, with any work items split off from it.

### A run's detail

A run's detail is built around what to do next. A stopped run starts with [its question](../../plugins/workshop/workshop/features/question_first.md). Under a line comes Needs you, taken from the `## Needs you` section of the report that stopped it. The Workflow section comes next, as a tree under stage headings that carry the stage's colour, status and total, each with its verdict, rounds, how long it took by the clock and latest report. A step's time runs from the step before it ending to its own end, over every round, so waits on CI, the usage limits and you count: a gate says `waited 3h`. Stage headings add the cost, and `workshop explain` has each step's tokens, agent minutes and cost. The stopped step shows its findings in place. Before each verdict, `◆` means workshop checked it, from a command's exit code or the PR's CI, and `◇` means it's an agent's opinion, so read its report before trusting it. A gate's verdict is yours and has no mark. A round that a later step sent back gets its own row under the step, such as `round 2 ← ai-review CHANGES_NEEDED`. `▸` marks the report to read first. Older rounds sit behind `+2 older`, or press `e`: `ai-review.md` is always the latest, and `ai-review-1.md` is the first round, counting up. Enter or a click opens a report, and `esc` goes back.

### Colours and cards

Colours are the terminal's own, so the board follows its colour scheme. Use herdr's `terminal` theme to match. Press `a` on anything stopped for you, and a card opens at the bottom with the ask, its `Why now` lines, the reason for its recommendation and the options. Each option row holds the agent's own words, which are what a pick sends. With more than one card, the agent's ask goes before them. The ask, the `Why now` lines and the reason are from the lead card where there is one. Where its ask differs, a `Your answer goes to:` line under the options holds the agent's ask in full. An option that isn't picked is cut after a few rows. A card too tall for the window drops rows until it fits. `Why now` and reason lines go first. Then go the links. Then go the ends of other options and of the picked one. Then go the other options. Then go the key hint, your other typed rows and the end of the ask. The `Your answer goes to:` line goes after those, from its end. A `You typed:` line goes next. The start of the ask and of the picked option stay. So does the start of each line on the keep offer. The recommended option is first and picked, then the stop's own options, and room to write your own answer. Up and down choose, typing writes your own, and enter confirms. The run's next question follows by itself, and when it's done the board moves to what needs you next. `d` drops the run. A stop workshop makes itself shows the same card: its reason as `Why now` lines, the Operator's reading where it left the stop, and its own options with the first recommended and picked. An `Approve and merge` row follows the first. With no other option it is picked and has no mark. A stop with one way on, to run it again, also offers to send it back, which opens a card of the earlier steps and sends `send-to <step>`. A stop for changed hooks or a committed secret offers no send back. That would accept them. A [stop a guard made](../../plugins/workshop/workshop/features/question_first.md#a-stop-a-guard-made) has no recommended row and no reading from the Operator. Drop it comes last and opens the card `d` opens. Arrow keys, home, end, `ctrl+w` and `ctrl+u` edit what you write, a paste goes in whole, and `esc` keeps a draft. Each answer runs the matching `workshop` command and leaves a comment on the work item. An agent's question answered anywhere but on the work item gets a `No longer needed:` comment under it. Passing a failed step is rare enough to stay a command, `workshop override`.

The card comes from `ask.md`, or from `## Decision` in the report of a gate.

Its ask has at most 15 words. It has one to three `Why now` lines of 15 words each. It has one to three options of 20 words each. The recommendation has at most 15 words and names an option. The card of a review can have a `Fixes:` line with the numbers of the options that [ask for a fix](../how-to/send-work-back.md#answering-a-stopped-review). Workshop ignores a `Fixes:` line it can't read. On the card of a rework, [a pick of the recommended option is a yes](../../plugins/workshop/workshop/features/own_rework.md#your-pick-on-the-card). The card must list that option on its `Fixes:` line.

The card of a plan can have a `Built on:` line with the number of one option. [A pick of that option starts the build](../../plugins/workshop/workshop/features/gate_pick.md), and any other sends the plan back. Each option row then says what its pick does, such as `(starts the build)`. In a set of cards, `Agree` picks the option the plan is built on.

The agent gets a missing or broken card back once, with the limits it broke. If the second card breaks a limit too, you get the report with a note.

### Your review

Each run works in a linked worktree, grouped under its repo's workspace in herdr, which opens if it isn't already. A finished run opens hunk beside its agent, with the reviewer's notes on the diff. In a delivery those are its `note` findings and anything else it wants you to look at. They carry over from round to round until the code settles them, and a rework starts them afresh. A note that can't sit on a changed line waits on the first change as `PR-level:`, and goes in the PR-level comment if you post the review. The detail shows the reviewer's handover: what changed, and a recommendation to approve, or to approve after named checks. The work item's Draft PR comment carries the same text. Comment in hunk and send those with `prefix+shift+s` to the run's own agent, the one that planned the tasks. It talks them through with you, pushes back and edits nothing. A plan you agree goes to `rework.md`, and workshop runs `build`, the checks and the AI review again, then brings the draft back. A PR already open for review goes back to a draft first, so reviewers wait for the new round. hunk sends to that agent even after a step pane closes. While a run waits on you, its agent panes read `answer on the board: a on Now`, as workshop never reads what's typed there.

`prefix+shift+u` finishes a review, and offers only what applies. On a draft from delivery, `r` pushes the agent's fixes and marks the PR ready in one go, and you're back on the board. Once it's ready, `p` pushes later fixes. With nothing to push, `c` posts the notes as a PR comment. GitHub won't let you approve your own PR, so ready is the end of it. One key picks, the result shows for a second, and the popup only stays if something failed. Anywhere else it's a plain PR review, with approve and request changes. Nothing is pushed until you choose it there.

`M` on the board also takes a draft, once its run has finished. It takes the PR out of draft first. Then it merges, unless something [holds the merge](../how-to/deploy.md#deploy), such as a missing approval. It merges only what is on GitHub, so fixes you haven't pushed are left out.

A stop's card numbers its rows. A number picks a row and `enter` sends it. With no draft, `enter` alone takes the recommendation. An agent's rows keep the numbers the agent gave them, as its report cites those. The recommended row stays first, so the numbers can be out of order. Once you're writing your own answer, a digit types. To start an answer with a digit, move down to the row for your own answer first. `tab` moves to the next stopped run's card, in the order of Needs you, and `shift+tab` goes back. Your draft and your place in a set of cards are kept. Both come back only at the stop where you left them. A new question drops the answers given to the old one.

A card stays until you close it or answer it. While a card is open, the next question of a run you answered waits. So does the offer to keep an answer. A recommended row ends in `(recommended)`. Workshop never sends that mark, or the one that says what a pick does.

`enter` sends your answer only while the run is still at that stop. Your answer waits its turn while another command runs. The board checks the stop again before it sends. That command then [checks under the lock](../../plugins/workshop/workshop/features/asks.md#an-answer-lands-on-one-stop) too, apart from a talk. If the run has moved on, the agent gets nothing and the board says so. The drop card from `d` follows the same rule on your turn. A new turn there counts as moved on. The message holds the words you typed, so you can copy them. If the run has stopped again, the board opens the card for that stop. That card waits while another card is open. Nothing is typed in it. A `You typed:` line shows your old words until the card closes. This can reopen a card you've closed.

That message and a failure message stay until you press a key. Resizing the window leaves them up. Until you press a key, any later message is added to it. So you don't lose one you haven't read.

Some cards ignore `enter` for one second, so a double press can't answer them unread. Each ignored `enter` restarts the wait. Holding `enter` down can't answer them either. Other keys work at once. These cards open by themselves and wait:

- The card for a new stop
- The next question of a run, once your answers are sent
- The keep offer
- The size card
- The second merge ask

The drop card that `Drop it` opens waits too. Any other card takes `enter` at once. That includes the drop card from `d`.

A stop's card also has links, each only where it has something to open. Each takes a click or a key, and the card stays.

- `ctrl+r` opens the step's report on the board. `page up` and `page down` scroll it.
- `ctrl+d` goes to the workspace and opens the diff in hunk, with or without a PR. It never counts as your review.
- `ctrl+g` opens the run's detail.

Where workshop writes the card for a stop, its own options give their gain and cost. The card says nothing was checked. Other cards, such as for size, risk, merge or snooze, take digits as text and ignore `tab`.

The card for a [diff to a protected file](../../plugins/workshop/workshop/features/protected_edit.md) has the files, the reasons and how many lines change. Its first row opens a terminal beside the board, which prints the diff and asks for your yes. No key on the card applies the diff. Your own words go to the agent as a note.

### What the board logs

The board logs what you do on it, and how fast it is. Both go to the event log on this machine. Where you set up [telemetry](../../plugins/workshop/workshop/features/otel.md), their fields also go to the telemetry store. The board writes `board_ask` events for a run's question (shown, peeked at, snoozed, answered) and `board_session` events for a session (opened, first action, each tab visited). They hold kinds, times, counts and choices, never the text of a card, an option or your words. Each is written once, as it happens. On a wide window, a click that picks the row of a question [counts as a peek](../../plugins/workshop/workshop/features/question_first.md#clicks-that-count). An answer that waits for another command is written when it's sent. A board closed by killing its pane keeps what it wrote. `workshop stats` adds them up, and `workshop events` lists the fields.

The board logs its speed as [`board_timing`](../../plugins/workshop/workshop/features/board_timing.md) events. About once an hour, each tab with times gets one.
