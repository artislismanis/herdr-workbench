---
type: Reference
title: "Tickets"
description: "Where tickets come from, the backlog, drafts and PRs."
tags: ["tickets", "backlog", "prs"]
status: draft
---
## Tickets

Your yes to the design moves the ticket to `designed`, such as Refined, but only from a status before it on `route`, so a ticket already queued never goes back. Queueing a ticket moves it to `queued`, so a status the timer skips, such as Backlog, no longer hides it. A ticket that gets the label in Jira itself gets the same move on the next `tick`, when its status comes before `queued` in `[jira] route`. A skipped status off the route, such as Awaiting input, still holds it. A move Jira refuses shows under `workshop status`. The ticket then follows the run through `working`, `blocked`, `review`, `approved` and `merged`: `ai-<move>` labels on GitHub, and the statuses in `[jira.moves]` on Jira. An [analysis run](pipelines.md#analysis-tickets) ends in `done` instead, which closes a GitHub issue. A draft PR stays in `working`, because it's still in self-review, and `review` starts when you mark it ready. Each `tick` follows the PR. Where a board allows only the next column, `route` lists the columns to walk. Where the transition into a status requires a Resolution, a move is a table instead, such as `dropped = { status = "Done", resolution = "Dropped" }`, and the resolution is set on that last transition when it takes one. A move or comment that fails is logged and never stops a run. It waits in `pending.json` in the state folder, and each `tick` tries it again first, waiting longer each time up to 2 hours. A ticket's writes go out in order, a newer move replaces a pending one, and a comment or move that did land isn't sent again. Comments end in a hidden marker for that, which Jira shows as a `ref` line. After 10 failures you're told once; the ticket's next write tries it once more. Workshop comments when it starts, when it stops and when the draft PR is ready.

When a run stops on a question or a problem, the ticket moves to `blocked`. Comment on it with what's missing, and the next `tick` hands that to the agent and carries on. That needs the schedule on, or a manual `workshop tick`. A merged PR moves the ticket to `merged`, and on GitHub closes the issue.

### Several sources

A repo takes one `source`, or lists several as `[[repos.<name>.sources]]` tables, never both. Each names its `provider` (`github`, `jira`, `markdown` or `command`), and takes what that kind takes on its own, such as `intents`, `label` and `skip_statuses`, falling back to the repo's. A ticket's key is then `<prefix>:<the source's own key>`, such as `gh:301` or `md:dark-mode`, and its branch `workshop/gh-301`. The prefix is `gh`, `jira`, `md` or `cmd` unless the entry sets `prefix`, which two Markdown folders need. Type the whole key to `start` or `prepare` it. An intent file's bare name still finds it, and a bare number or Jira key is refused, as it doesn't say which source. A source's `pipeline` replaces the repo's `pipeline` and profile table for its tickets.

A `command` source turns any script you own into a source, such as a Sentry or Slack export, with `command = ["/full/path/script", "extra", "args"]`. The first part must be a full path or one from `~`, and it's read from your `config.toml` only, so a repo's checkout can't supply one. Workshop runs it without a shell as `<command> list`, `claim <id>` and `close <id>`, each limited to 60 seconds. `list` prints one JSON array of `{"id", "title", "body", "labels"}` objects, where `labels` is optional and any other field is ignored. An `id` is 1 to 64 lower-case letters and digits joined by single hyphens, so map your own ids into that, such as `1712345678.123456` to `1712345678-123456`. Output that isn't that, a repeated id, a non-zero exit or a hang stops that source alone, with an error naming the repo and prefix, and your stderr in it. Every listed item is queued. Workshop saves each item when it claims it, so the script should stop listing it once claimed. `claim` and `close` must be harmless to repeat: `close` runs when the run's PR merges, and a failed one is retried on later ticks. A dropped run leaves the item open. Items can't be prepared, and a sweep can't file into a command source. `doctor` runs `list`, so it runs code from your config.

A command item is other people's words, so it's refused until its own entry sets `trusted = true`, and a `trusted` on the repo doesn't count. Once it's on, an item's text steers the agent as a ticket's does, so only trust a script whose items you'd write yourself. `workshop start <repo> cmd:<id> --override` runs one item anyway.

A source that can't be read doesn't stop the others starting work or showing on the board: `status`, the board and `list --json` say why, and `doctor` checks each on its own line. `prepare <idea>` files into the first source listed, and so does a sweep, unless the repo sets `sweep_into` to a source's prefix, such as `sweep_into = "md"`, to file its proposals there. `doctor` refuses a prefix no source has, and `sweep_into` on a repo with one `source`. A sweep's list of open tickets covers every source, so it doesn't propose what either already has. Every `*.md` at the top of an intent folder is ready to build, but a sweep's proposal is filed in the folder's `held/` subfolder, so a tick leaves it alone until you triage it: move it up into the intent folder to have it built, or move it to `closed/` to decline it. Starting or queueing one by its key (`workshop start`, `p prepare`) moves it up for you. A sweep still lists held proposals, so it doesn't propose them again, and leaves them alone, with no comment on them. A title that gives the name of an intent already there gets a number after it, so nothing is overwritten. A sweep stops while any source can't be read, as it might propose a ticket you already have, and so does a talk's queueing, which would otherwise lose that source's places. A bare key is a different ticket from a prefixed one, so finish or drop a repo's runs before you switch it between `source` and `sources`.

## Putting a ticket first

Give a queued ticket the label `priority`. It starts before the others in every repo, and its run waits for no files. The label does not queue a ticket. On GitHub, make the label once with `gh label create priority`. A folder of Markdown files has no labels, so you can't put its tickets first.

A run that shares a file with it finishes the step it is on, then waits. That run goes on once the priority PR opens. Where the repo sets `overlap_waits_for = "merge"`, it waits for the merge. The wait also ends once the priority run has been stopped for you for an hour. The reason on a held run or ticket names the label. Workshop fixes conflicts in the PR that merges second, as usual. The label does not free a slot. Several tickets with it start in the order of the queue.

For the order of starts, a tick uses the labels the last tick saw. For waits on files, workshop reads the label again as it goes. Add it to a held ticket to free its run. Remove it from a priority ticket to free the runs waiting on it. `workshop pass <run>` lets a held run go ahead by hand. A follow-up ticket does not get the label.

## Backlog

Each `tick` and `workshop refresh` saves open tickets to `~/.local/state/workshop/board.json`, sorted by label: none is `new`, then `planned`, `designed`, and the delivery label is `queued`. `[backlog]` renames the first two, the [size labels](#backlog) with `small`, `medium` and `large`, and the risk labels with `low_risk`, `medium_risk` and `high_risk`. Claimed tickets leave the list. On Jira the repo's label sets the scope, so a ticket without it doesn't show. A source that fails keeps its last good list and records the error, also where it's one of [several](#several-sources). Polling makes API calls but uses no tokens.

`p` on the Backlog tab, or `workshop prepare <key>`, starts Prepare, which gets a ticket ready before you queue it. Give it an idea instead of a ticket key and it creates the ticket from your words first, using the first sentence as the title. With several repos, the key asks which one first, and the command takes `repo/` in front. It runs in its own read-only checkout, shows on the Delivery tab, and takes no `max_active` slot.

`p` first asks the size of a new ticket, then its risk (low, medium or high). The two pick the ticket's [profile cell](pipelines.md#pipelines), whose `prepare` names the pipeline that prepares it. At low and medium risk that goes by size:

| Size | Pipeline | What happens | Flag |
|---|---|---|---|
| S | `small` | No talk and no agent. The ticket goes straight to `designed` and to the end of the queue, and delivery's `tasks` step is its plan | `--small` |
| M | `medium` | One talk over requirements and design together, on Sonnet. Your yes writes it under `Design`, adds `designed` and settles the queue. A repo can swap the talk for [a draft you mark up](#a-draft-instead-of-the-talk) | `--medium` |
| L | `large` | The two talks below | `--large` |

At high risk, an S ticket gets `medium`, and an M ticket gets `large`. A ticket past new gets `large`, whatever its size. Where the repo sets `prepare_pipeline`, it gets that instead. A repo with its own `pipeline` skips the table and is prepared by size alone.

The suggested size is the first option, so Enter takes it. It comes from the ticket's size label, `size-s`, `size-m` or `size-l`, or else from one Haiku read of the ticket with no tools, which `workshop size <key or idea>` makes for the board. If that read fails, M is first. The risk is suggested the same way, from the labels `risk-low`, `risk-medium` and `risk-high` or a second Haiku read of the title and body, and with neither, low is first. A risk read that is unsure, or in the wrong form, suggests high. `workshop prepare <key>` takes a flag for each, such as `--small --high-risk`, and without one uses the label. Where `needs_labels` is on for the repo, it needs a flag or one label for the size, and the same for the risk. `start` and the tick then need one label of each. Two size labels count as none, and so do two risk labels. `needs_labels` is on for GitHub and off for the rest until you set it, and a folder never needs labels. Where it's off, no flag or label means L and low. What you choose becomes the ticket's labels, so you can also set them by hand beforehand. `[backlog]` renames the risk labels with `low_risk`, `medium_risk` and `high_risk`. A ticket past new or queued isn't asked, and a flag on one is refused. A folder of intent files has no labels, so delivery reads its size and risk from the log alone.

Workshop ignores upper and lower case in these labels, so `Size-S` is `size-s`. Where `needs_labels` is on, an AI can [add a missing label](../../plugins/workshop/workshop/features/rate.md) on GitHub and Jira. The tick starts it for queued tickets.

For a ticket that gets two talks:

1. A fresh agent runs `interview-work-item-requirements`: it grills you on the requirements, one question at a time, in the `prep-<key>` workspace. `g` on the board goes there. `your turn` means it's waiting for you, which is normal, so there's no time limit.
2. When nothing's left to ask it plays back a summary. Your yes there writes it to the ticket and adds `planned`, with nothing to approve on the board. Changes go back into the same talk.
3. The run ends there and takes its checkout, and a notification says so. The design is a separate talk, for when you're ready.
4. `p` again with the ticket's number starts the next stage it hasn't reached. A fresh agent, which knows only what was written, does the same for the design in `interview-work-item-design`, and your yes adds `designed`.
5. The design talk ends by asking if it's ready for the queue, and if others are queued, where it goes among them. Your answer queues it where [`without_me.queue`](../../plugins/workshop/workshop/features/without_me.md#queueing-by-the-lead) lists its size and risk. A split needs every ticket listed. Otherwise it stays `designed`, and `Q` on its Backlog row queues it last. On Jira it also assigns an unassigned ticket to you, as delivery only picks up yours; one assigned to someone else stays theirs. No is fine: it stays `designed`, for you to read. `p` on a designed or queued ticket has a short talk about the queue alone. It can move a queued ticket or take it back out to `designed`. It queues a `designed` one only where the list allows it. The order is kept in `queue.json`, shown first to last on the Backlog, and with no place a ticket goes last. On GitHub, tickets with no place go by lowest number. On Jira they go by priority, then by oldest update. The Backlog ranks a Jira priority by its id. One your team added can sit out of order there. Starting Prepare takes you straight to the agent.

Nothing but the size and risk labels, written once you've chosen both, reaches the ticket before your yes. Where the ticket needs no talk, your choice is that yes, so it also moves the ticket, labels it and queues it. Each go puts its section at the top of the ticket body, above a `## Original ticket` heading that keeps your text, and posts a `Signed off` comment. Delivery treats comments older than that as background. Running it again replaces those sections. A ticket with `planned` starts at the design, and one with `designed` starts over. Adding the delivery label by hand queues a ticket too. On Jira, workshop writes them in Jira's own markup, and turns sections written before as Markdown into it on the next go. Each report opens with a `### Summary`, a short map for a person. The ticket shows that summary, and the whole report goes on it as an attachment on Jira, or folded under the summary on GitHub. Delivery reads the attachment in full. With `[jira] estimate` naming a select field, such as `T-Shirt Size`, the design talk also agrees one of its choices, leaning pessimistic, and workshop sets it on your yes, before the write. An S ticket with no talk has nothing to agree it, so where the field is empty, workshop sets the first choice named S or Small before the move. A board with no such choice stops with the field and its choices, for you to fill it and run `workshop prepare` again. One ticket builds one PR, so the design talk also agrees how the work splits. Where it needs more than one PR, your yes leaves the first on this ticket and files a ticket for each of the rest, in build order, each blocked by the one before. A PR that needs none of the code before it is marked `alone`, and its ticket has no blocker, so it starts at once. The talk also agrees which files each PR owns, on lines such as `OWNS: 2 src/board.py tests/board/`: files, or folders ending in `/`, and no globs. Where two PRs that can run at the same time own the same path, your yes stops before anything is written and names both PRs and the path. Fix the `OWNS:` lines in the report, or drop `| alone` from one of the two, then retry. A malformed line stops it the same way, and a PR with no `OWNS:` line is left unchecked. A design of one PR writes `OWNS: 1` and its files too, and workshop keeps that list for the ticket. A later talk with no such line drops it. The `tasks` step gives a list too, on its `FILES:` line, which counts where the talk gave none. A queued ticket waits while a started one plans to change the same part of a file, as `overlap_waits_for` in [commands](commands.md#json-output) says. Each ticket says which files its PR plans to change, as a plan and not a limit, with the first PR's on this ticket. A talk that writes no `section`, such as the queue's, isn't asked about the split. Each new ticket takes this one's labels, parent and assignee and, on Jira, the same attachments. It also takes its agreed size as its size label, so it gets its own [profile cell](pipelines.md#pipelines) and budget. Without `[jira] estimate`, or where its field offers no choices on the ticket, the talk agrees S, M or L for each PR, which only picks the label. Otherwise it agrees one of the field's choices, and a choice named S or Small, M or Medium, or L or Large gives that size label, with X-Small counted as S and X-Large as L. Any other choice, or none, leaves the label copied from this ticket. The first PR stays on this ticket, which keeps the size chosen at prepare. Delivery starts one only once the ticket before it has merged, or once its PR is open where the repo sets `stack = true`. Queueing this ticket queues them all. `prepare_pipeline` on a repo names a different pipeline, and `medium_pipeline` one for the single talk. A repo with its own `prepare_pipeline` still gets workshop's M talk unless it sets `medium_pipeline`. What this says of the design talk holds for the M talk too. A gate's `ask` is the question it puts to you, shown with the report on the board. `go` names its first option, and `change` the line for your own words. A step's `interactive = true` needs a `verdict`, which is how the engine knows you've agreed, and `section` and `label`, on that step or on a gate, set what it writes.

At a gate you add to a prepare pipeline, a pick of [the option the plan is built on](../../plugins/workshop/workshop/features/gate_pick.md#a-ticket-that-is-being-planned) settles the plan. It never queues the ticket. Where the gate has the label `designed`, workshop then asks whether to queue it.

### Work handed to another ticket

A talk can agree that some work belongs to another ticket. The report then has a line for each piece, such as `HANDOFF: 9 | Test the edge cases`. Your yes writes the text into that ticket, under a heading that names the ticket it came from. On GitHub and in a folder, a second write replaces only the first line under that heading. What you wrote below it stays.

- GitHub takes the number of another open issue, such as `9` or `#9`. A closed one stops the run.
- Jira takes a ticket key, and also links the two tickets.
- A folder takes the name of a file there without `.md`.
- A `command` source can't take work, so the run stops.
- `HANDOFF: new | <title> | <text>` files a new ticket on GitHub and Jira, or a proposal in `held/` for a folder.

A `new` line also takes the size and risk you agreed. Put them before the first `|`, after `new` and any repo:

`HANDOFF: new, size=M, risk=low | <title> | <text>`

Workshop files the ticket with both labels, under the names you set in `[backlog]`. On Jira, a size from the `[jira] estimate` field sets that field too.

Where the repo needs labels, workshop files the ticket even with one missing. A value that isn't a choice counts as missing. The text of the ticket then says work can't start without them. It lists the labels to pick from. A proposal in a folder takes no labels.

### A draft instead of the talk

A repo can swap the `medium` talk for a draft. Set `medium_pipeline = "prepare-draft"` in its config. Or write a `medium.toml` in one of the [pipeline folders](../how-to/change-a-pipeline.md#your-own-pipelines-and-step-files):

```toml
steps = ["write-work-item", "queue"]
skips = ["interview-work-item"]
```

`skips` tells `workshop doctor` that you left the talk out on purpose.

The step is `write-work-item`. A fresh agent reads the ticket and the code, drafts the requirements and the design, and writes each open question where it matters, with its recommended answer. The draft is at most 12,000 characters and opens with a summary that says what was left out. It opens in the [annotate pane](https://github.com/plannotator/herdr-annotate) beside the agent. Mark it up in one sitting and send your notes from there. The agent revises it once, and again only if you ask. Your go in the agent's pane does what a talk's yes does: it writes the `Design` section, adds `designed` and settles the queue. Until then the draft and your notes stay in the run's folder, and the ticket is untouched. Where the pane can't open, the agent gives you the draft's path and takes your notes where it is. Where the draft shows it needs a talk, say `talk` in the agent's pane for the M talk, `interview-work-item`, in the same run. `talk large` starts the requirements talk instead, for a draft that opens deep questions of design, and the design talk follows at the next `p`. The talk starts from the draft and your notes, and asks only what they left open or you disputed. The ticket stays untouched until the talk ends in a yes. `prepare_pipeline = "prepare-draft"` does the same for L, with no separate requirements sign-off. `workshop stats` shows what drafted, talked and drafted-then-talked tickets cost apart. In a pipeline of your own, [`parts`](../how-to/change-a-pipeline.md#which-parts-of-a-ticket-a-step-prepares) can limit a draft or a talk to the requirements or the design. A draft of one part takes `talk` but not `talk large`. The talk covers the same part.

### A large ticket in parts

`prepare_pipeline = "prepare-staged"` on a repo prepares its L tickets in parts. M tickets at high risk go the same way. M at low or medium risk keeps its one talk.

- `outline` is a short talk that splits the ticket into sub-topics. Each has an open question and a depth: `settled`, `light` or `explore`. You confirm or change each depth there.
- Each sub-topic then gets its own step, in the outline's order. A `settled` one gets none. A `light` one gets a short draft to mark up, as `prepare-draft` does. An `explore` one gets a full talk.
- `join`, a last talk, checks the parts against each other and puts the design together. Your yes there does what the design talk's yes does.
- Until that yes, the outline and the parts stay in the run's folder. Nothing writes to the ticket.
- `workshop stats` shows staged tickets apart, as `L, staged`.

## PRs

The same poll saves your open PRs, PRs you're asked to review or have reviewed, and those merged in the last week, in one GitHub call. Each gets whose move it is. They come only from the repos set up in `[repos]`, matched on each checkout's `origin`, since those are the only PRs workshop can review, so a repo you add shows with nothing else to change. `[prs] search` replaces that, in GitHub search terms.

| Status | Needs you | With people |
|---|---|---|
| `review`: nobody has reviewed it yet | Theirs, when you're asked | Yours, or theirs when you're not asked |
| `changes`: something must change first, whoever raised it | Yours: changes requested, comments to address, CI failing | Theirs: waiting for fixes, new commits |
| `re-review`: it's been addressed | Yours, fixed, where `a` asks. Theirs, when they ask you | Yours, once requested |
| `approved`: ready to merge | Yours | Theirs, once you approved |

Some of your PRs have nothing left but your merge. Such a PR is `ready to merge`, under Needs you. It is out of draft and its checks passed. Nobody is asked to review it. Its base asks for no approval. No requested changes, open thread or new review comment waits on you. In a stack, the base is the branch under the stack. A PR with no checks stays under With people. So does one where workshop can't read the approval rule. Only an admin can read that rule in full under classic branch protection.

`merged` shows under Done lately. A push to someone's PR stays with them until they ask again, since it may be work in progress. Bots' reviews don't count.
