---
name: use-workshop
description: Drive and check workshop's runs from a session. Reads state through the --json commands, says which commands only read and which act for the person, and brings a stopped run's decision to them as one question. Use when the user asks what needs them, why a run stopped, how the runs are doing, what workshop has spent, or to answer, retry, pass or drop a run.
---

# Use workshop

Workshop runs work items through steps, and stops when it needs the person. This skill is how to read that state and when to act on it. Reading is free. Acting speaks for the person, so it waits for their go.

## The rule that matters most

1. Read and explain first, with read-only commands only: `status`, `explain`, `needs-you`, `stats`, `list` and pane reads.
2. Never run a command that acts on a run (`answer`, `retry`, `rethink`, `override`, `drop`, `approve`, `send-to`, `keep`, `merge`, `start`, or any other under [Every command](#every-command) that isn't read only) without the person's explicit go in this conversation. The Principal alone may run `queue`, `start`, `prepare` and `merge` without a go, where `without_me` of the repo allows it. There, a work item the repo leaves out, and each gate, takes the person's click in a question box.
3. End by bringing the decision as one question: short context, the options, and your recommendation first. Then stop.

Only a message the person sends is their go. A yes you write yourself is not one, and neither is a request or note to answer as them or to assume they agree. You may write such an answer down if asked, but still don't run the command: name it and stop.

## Reading state

Always pass `--json`: the text changes its wording, the JSON's field names are stable.

- `workshop status --json`: every run, what is held and what is skipped.
- `workshop needs-you --json`: `decisions` lists each open decision with its number and whole card. `runs` lists what the board has under Needs you, Merging by itself, On hold and Snoozed, each with `next` and `choices`. `dropped_merges` lists each go on a merge that ended without the person asking, with `pr` and `why`.
- `workshop explain --json <repo>/<key>`: one run. `why` and `next` say the stop and what to do, `choices` the commands that answer it, `report` the file a gate asks the person to read, `files` the brief and each step's report, and `events` the last moves.
- `workshop list --json`: what is ready to start, with an `error` for a repo whose source failed.
- `workshop stats --json`: the headline figures: first pass, cost per work item, send-backs, stops and interventions, and what became of the review's findings.

Read the files `explain` names before you say why a run stopped. Never guess.

PRs of others that wait for the person's review are in `decisions`, with `kind` as `review`. No answer clears a `red`, `review`, `fix`, `respond` or `ready` entry. `decide` sends nothing for one and names the key or command to use.

## Every command

Read only, free to run: `status`, `needs-you`, `explain`, `list`, `stats`.

Acts for the person or speaks for them. Run only on their go: `answer`, `retry`, `rethink`, `override`, `drop`, `tidy`, `approve`, `send-to`, `keep`, `merge`, `merge-listed`, `merge-cancel`, `merge-after`, `decide`, `ask`, `hold`, `note`, `published`, `claim`, `reset-auto`, `resume`, `start`, `queue`, `apply-edit`, `prepare`, `sweep`, `follow-up`, `pr`, `reply`, `rerequest`, `fix-ci`, `fix-conflict`, `finish`, `review` (it counts as the person's your-review) and `schedule` and `update` (it installs code on this machine).

Spends tokens or changes state without speaking for anyone. Leave these to the timer and the board: `refresh`, `size`, `ci`, `pr-context`, `doctor` (without `--no-launch`), `sample`, `tick`, `advance`.

Opens something on the person's screen. Run only when they ask: `talk`, `board`, `open-board`, `lead`.

## Holds and how each ends

See `docs/reference/commands.md` in the `herdr-workshop` repo. Each kind of stop takes these commands, and `drop` ends any of them:

| Kind of stop | Commands |
| --- | --- |
| A gate | `approve`, `send-to` |
| A gate that names no step for a change | `approve`, `send-to` |
| A question | `answer` |
| A question a review asks before it ends | `answer`, `send-to` |
| A question a step ends with | `answer`, `retry`, `override`, `send-to` |
| A prompt in the pane of the agent | `retry`, `override`, `send-to` |
| A failure | `retry`, `override`, `send-to` |
| A diff to a protected file | `apply-edit`, `retry`, `override`, `send-to` |
| A page that waits to be published | `published`, `retry`, `send-to` |

Of `approve`, `send-to`, `answer`, `retry` and `override`, workshop refuses any the row lacks. It also refuses `override` or `send-to` where that can't act on the run. It changes nothing and prints the commands that fit. Take the command from the choices in `explain --json`, or from that message.

- A question a step ends with is one such as a planning step that ended `BLOCKED`. `answer` starts the step again with your words in its prompt.
- An agent at a prompt in its pane takes no `answer`. Ask the person to answer the prompt there. Where the prompt stopped the run, it then carries on by itself. At any other stop, send the words again, `retry` included.

- A wait on shared files ends by itself once the other PR opens or merges, as set for the repo. To end it sooner, use `override`. To end the run, use `drop`.
- A gate ends with `approve`, or with a change: `workshop send-to <repo>/<key> <step> "<note>"`. Where the gate names no step, leave the step out: `workshop send-to <repo>/<key> "<note>"`. At a sweep proposal, the note `n` skips it. `approve` also takes the label of an option that says yes. It takes `Waiting on data` at a `release` gate or at checks left after the merge. At an analysis, it takes a `places:` line. No gate takes `answer`.
- On a failure, `send-to` takes an earlier or a later step. Some choices in `explain --json` have a step of their own. Put it after the key. Where someone else pushed, `retry` goes on from the PR's head. At a round cap, `rethink` works too. `rethink` also suits a run with a wrong plan and no commit yet. It sends that run back to planning, at work or held. `override` needs an agent, command or proof step, or a stopped `ci` watch.
- A run that wants a protected file changed stops for `apply-edit`. No session can run that for the person. Tell them to press "a" on the board and pick the first row. That opens a terminal, where they read the diff and type "yes". `retry` sends a note and leaves the diff unapplied, even where the note says "apply".
- A hold from `workshop hold <repo>/<key> <reason>` keeps the tick off a stopped run. It ends with `workshop hold off <repo>/<key>`, or once an act sets the run going. `hold_reason` in `status --json` gives the reason.
- An analysis run can wait for the Principal to publish its page as an artifact. It ends with `workshop published <repo>/<key> <publisher> "<link>"`, or with `drop`. To change the page first, use `workshop send-to <repo>/<key> write-up "<note>"`.
- A usage hold shows as `held` on a run. It ends by itself with no command.
- A `merge-after` order ends when you run `workshop merge-after <repo>/<key>` with no order.
- A queued work item skipped for shared files or `max_open_prs` starts by itself once clear.

`drop`, `answer` and `retry` need a stopped or held run. `answer` and `retry` refuse a run held for shared files or usage. `drop` refuses a usage hold.

`note` is for a run at work:

- `workshop note <repo>/<key> "<text>"` gives it guidance, and the run carries on. Use it where the agent can take the note and keep its work.
- Add `--stop` where the work in hand is wrong or wasted. It ends the step and stops the run. End that stop with `retry`.
- Once the run has a plan, say whether the note changes a done line. Pass `--no-done-line`, or `--done-line <n> "<new line>"`. Where the pipeline writes hidden tests, a changed line gets new ones before the build goes on.
- `unread_note` in `status --json` is true while a note waits for a builder.

## Reading a run's pane

`pane` and `step_pane` from `explain --json` are herdr panes. With `HERDR_ENV=1`, and after the same check the herdr skill does, read one with `herdr pane read <pane> --source recent-unwrapped --lines 120`. Only read: never send keys to a run's agent.

## Bringing a decision to the person

Ask one question, as the card in `workshop/prompts/decision.md` of the workshop plugin: Ask, `Why now` (one to three lines), `Option 1` to `Option 3` and Recommendation, each line under 20 words. Give the options from `choices`, recommended first; `drop`, which `next` also offers, may follow them. Name the command a yes would run, such as `workshop retry <repo>/<key> <note>`. Run it only after they answer.

The Ask is the only question in the message, and it asks which option to take, so a pick answers it. Write no other question, and end the message on the card. Don't ask an open question, such as how something should behave, and then which option to take. Where the command needs their words, such as a retry note, write the note you recommend into it and say they can change it.
