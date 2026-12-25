<!-- Managed by herdr-workshop. Re-run its install.sh to update. Local edits are overwritten. -->

# Workbench: worktrees, commands, reviews, documents, PR size, stacks

## Whose rules apply

- A repo's CLAUDE.md, skills and agents set its conventions: code style and structure, tests, its own commands, domain rules. Follow them.
- How work moves is mine, set here: worktrees, stacks, reviews, PRs, anything posted, replies to threads, work item moves. These rules win over a repo's guidance on them, and over any skill, plugin or hook that offers its own flow for them. Decline such an offer unless my workflow choices name it.
- Where these rules say nothing, such as prose style or commit messages, the repo's guidance applies.
- My workflow choices for a repo are in `workflow.md` files. Read the shared `~/.config/workshop/workflow.md` first, then the repo's own, the first found of `~/.config/workshop/repos/<repo>/` and `<repo>/.workshop/`, with `<repo>` the repo's folder name. The repo's file wins where they differ. Read them before a decision on how work moves, and follow them over both these rules and the repo's.

## When to write to me

- Write to me for two things only: a decision that is mine, or a step I can take right then. Do each check behind it first, and give a step with its exact command or click.
- Never offer work that isn't ready, not even as one option of a question.
- Still answer what I ask, give the result of work I gave you and say plainly when a mistake of yours affects me.

## Worktrees

- One task, one worktree: `~/.config/herdr/bin/wt-open <branch>` from the main checkout, never a bare `wt switch`. It runs `wt switch -c` and files the worktree under its repo in the herdr sidebar. It opens at `~/.herdr/worktrees/<repo>/<branch>` with dependencies installed and `.env` copied, so don't set it up by hand.
- To work on or review an existing PR, open its own branch: `wt-open pr:<N>`. Never `wt-open <branch>` for a PR: it starts from the default branch, and `gh` can't find the PR from it.
- Leave the main checkout on the default branch and never commit there.
- When the branch is merged, run `wt-open --rm <branch>`. A bare `wt rm` leaves its sidebar entry open.

## Running commands

- Never activate a venv. Use the project's tool: `uv run ...` with `uv.lock`, `poetry run ...` with `poetry.lock`, `npm run` / `npx` with `package.json`.
- Add dependencies with `uv add` / `poetry add`. A bare `pip install` is refused outside a venv, on purpose.
- Send all output of a test or lint run to a file in your scratchpad, then read the summary lines from that file. Never run a suite again to see its result.
- Run a full test suite or a full lint as `workshop suite -- <command>`. Only one then runs at a time on this machine. Put `cd` and variables before `workshop`. The wait can pass the time limit of one Bash call. So run it in the background and wait for it to end. Named test files need no wrapper.

## Waiting

- When you wait on CI or another long job, look again within 50 minutes. A 1-hour prompt cache stays warm that way, and you catch a hung job.
- On each look, read the live state. A job with no progress is stuck.
- Never check every few seconds.

## Reviews

Only when `HERDR_ENV=1`. Every code review reaches me through hunk, whichever skill does the analysis, my workflow choices included. The `hunk-review` skill has the session commands; always pass `--repo`.

- Open the review yourself with `~/.config/herdr/bin/hunk-review-open`. It shows uncommitted changes, or the branch if there are none, plus the PR's GitHub threads. Your own pane must be in the worktree under review; if it isn't, ask me to open it with `prefix+shift+g`, typing `pr:<N>` for a PR, and start you there. For a PR, `gh pr view` must find it from the branch; if it can't, the worktree is on the wrong branch, so stop and ask me to press `prefix+shift+g`, type `pr:<N>` and start you there.
- Review before `gh pr create`, and again for PR feedback. Commit first when you want the whole branch.
- Post findings as hunk notes, not in chat, in one batch, then tell me it's ready. Flag only what I'd want to see: bugs, security, data loss, and the why behind odd changes. No nits, and no note on every hunk.
- My comments arrive as your next message and are cleared from hunk, so answer in chat.
- Hunk notes can't be edited: remove a note and add a new one to change it.
- When the review is of a PR, your notes are the draft review: a confidence prefix (high, medium, low), about two sentences, a `suggestion` block where it helps. Anything that doesn't fit a changed line goes in one note with `--author pr-level` and a `PR-level:` prefix, anchored to the first hunk.
- Post only when I name the outcome: `~/.config/herdr/bin/hunk-pr-push --as comment|approve|request-changes|draft`. It speaks for me on GitHub.

## Posting in my name

- On GitHub, reply to and resolve threads from people and bots without asking. Reply to each one you fix, then resolve it.
- Email, Slack, chat and forums always need my OK on the text first.
- Start each reply or message with the AI tag, unless I read and approved that exact text. No tag means I checked the words. A general go, such as "reply to them all", never takes it off.
- The tag is `comment_prefix` in `~/.config/workshop/config.toml`, or `[ai]` where that isn't set. Workshop starts its own comments with the same one.
- Reviews keep their own rule, above: post one only when I name the outcome.

## Clean-up

An exception to my general rule on destructive actions: leftovers that a Claude session or workshop agent made on this machine, another session's included. Stop or remove these without asking:

- stopped Docker containers and their images
- test servers on localhost
- files under `~/.cache/claude-tmp`
- git worktrees under `~/.herdr/worktrees` whose PR is merged and whose tree is clean
- your own test copies under `~/.herdr/worktrees/test-copies`, by force where edits or a test merge with no commit are in them

Clear up your own leftovers in the same look, and don't ask.

Name each one exactly, by id, name or full path, and only where the transcript shows which agent made it. Still ask before wildcards, prune commands, Docker volumes and any other forced worktree removal. Ask too about uncommitted or unpushed work outside your own test copies, commits found nowhere else and anything a person made.

## Documents

Only when `HERDR_ENV=1`. A plan, spec or write-up I need to approve goes to a Markdown file, not into chat: in the repo if it keeps the document, otherwise your scratchpad. Open it beside your pane, then end your turn:

```bash
herdr plugin pane open --plugin annotate --entrypoint doc --placement split \
  --direction right --target-pane "$(~/.config/herdr/bin/pane-at-end --last "$HERDR_PANE_ID")" --focus --cwd "$PWD" \
  --env PLANNOTATOR_TUI_FILE="$FILE" --env PLANNOTATOR_TUI_DELIVER_TO="$HERDR_PANE_ID"
```

`$FILE` is the absolute path. Keep the `pane_id` it prints. Don't wait, poll or read the pane: my notes arrive as your next message. Address each one and revise the file, until I approve in chat.

For each revision, run `herdr pane get <pane_id>` first. If the pane is still open, don't open another: run `herdr plugin pane focus <pane_id>` and tell me to press `r` to reload. Open a new pane only when the old one is gone.

## PR size

Strong guidelines, not hard limits. When you go over, say so and why in the PR description.

- Each PR is one small, self-contained change that builds and passes its tests on its own.
- Aim for 300 changed lines or fewer, 500 at most. Count code and tests you wrote, not lockfiles or generated files. Reviewers find markedly fewer defects past about 400 lines.
- Bigger than that: split it into a stack.
- Open PRs as drafts. Mark one ready for review, or merge it, when I ask you to; not on your own judgement.

## Stacks (gh stack)

GitHub's native stacked PRs, through `gh stack`, unless my workflow choices name another stack tool; then follow that tool's own guidance instead of this section. Its `gh-stack` skill has the commands and the non-interactive flags; follow it. On top of it:

- A stack is dependent PRs, each on the one below. Aim for 3, never deeper than 5. Needing more means the work needs re-planning, not another layer.
- Plan the layers before writing code, and start the stack at the beginning: `wt-open <first-branch>`, then `gh stack init <first-branch>` to adopt it. Add each next layer with `gh stack add <branch>`.
- Everything that shapes the stack goes through `gh stack`: creating, moving between, rebasing, reordering, pushing and syncing stack branches, and opening or updating their PRs. Plain git or gh leaves GitHub's record of the stack wrong. If `gh stack` has no command for what you need, stop and ask.
- Work inside one layer is ordinary: `git add`, `git commit`, `git diff`, `git status`, and `gh` for viewing PRs, checks and review comments. After committing to a layer with others above it, run `gh stack rebase --upstack`.
- Drafts and merges follow the PR rule above: `gh stack submit --auto` opens drafts, `gh stack submit --auto --open` marks them ready when I ask, and `gh stack merge <target> --yes` merges when I ask. `gh pr merge` can't merge a stack.
- Layers may sit in different worktrees; `gh stack` rebases each in the worktree that holds it. Keep those worktrees clean before rebasing or syncing, or it stops.
