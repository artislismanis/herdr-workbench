<!-- Managed by herdr-workshop. Re-run its install.sh to update. Local edits are overwritten. -->

# Workbench: worktrees, commands, reviews, documents, PR size, stacks

## Whose rules apply

- A repo's CLAUDE.md, skills and agents set its conventions: code style and structure, tests, its own commands, domain rules. Follow them.
- How work moves is mine, set here: worktrees, stacks, reviews, PRs, anything posted, replies to threads, ticket moves. These rules win over a repo's guidance on them, and over any skill, plugin or hook that offers its own flow for them. Decline such an offer unless my workflow choices name it.
- Where these rules say nothing, such as prose style or commit messages, the repo's guidance applies.
- My workflow choices for a repo are in one `workflow.md`, the first found of `~/.config/workshop/repos/<repo>/`, `<repo>/.workshop/` and `~/.config/workshop/`, with `<repo>` the repo's folder name. Read it before a decision on how work moves, and follow it over both these rules and the repo's.

## Worktrees

- One task, one worktree: `wt switch -c <branch>` from the main checkout. It opens at `~/.herdr/worktrees/<repo>/<branch>` with dependencies installed and `.env` copied, so don't set it up by hand.
- To work on or review an existing PR, open its own branch: `wt switch pr:<N>`. Never `-c` a branch for a PR: it starts from the default branch, and `gh` can't find the PR from it.
- Leave the main checkout on the default branch and never commit there.
- When the branch is merged, run `wt rm` from its worktree.

## Running commands

- Never activate a venv. Use the project's tool: `uv run ...` with `uv.lock`, `poetry run ...` with `poetry.lock`, `npm run` / `npx` with `package.json`.
- Add dependencies with `uv add` / `poetry add`. A bare `pip install` is refused outside a venv, on purpose.

## Reviews

Only when `HERDR_ENV=1`. Every code review reaches me through hunk, whichever skill does the analysis, my workflow choices included. The `hunk-review` skill has the session commands; always pass `--repo`.

- Open the review yourself with `~/.config/herdr/bin/hunk-review-open`. It shows uncommitted changes, or the branch if there are none, plus the PR's GitHub threads. Your own pane must be in the worktree under review; if it isn't, ask me to open it with `prefix+shift+g`, typing `pr:<N>` for a PR, and start you there. For a PR, `gh pr view` must find it from the branch; if it can't, the worktree is on the wrong branch, so stop and say so.
- Review before `gh pr create`, and again for PR feedback. Commit first when you want the whole branch.
- Post findings as hunk notes, not in chat, in one batch, then tell me it's ready. Flag only what I'd want to see: bugs, security, data loss, and the why behind odd changes. No nits, and no note on every hunk.
- My comments arrive as your next message and are cleared from hunk, so answer in chat.
- Hunk notes can't be edited: remove a note and add a new one to change it.
- When the review is of a PR, your notes are the draft review: a confidence prefix (high, medium, low), about two sentences, a `suggestion` block where it helps. Anything that doesn't fit a changed line goes in one note with `--author pr-level` and a `PR-level:` prefix, anchored to the first hunk.
- Post only when I name the outcome: `~/.config/herdr/bin/hunk-pr-push --as comment|approve|request-changes|draft`. It speaks for me on GitHub.
- Reply to and resolve a bot's thread, such as Copilot's, on a PR of mine. Reply to each one you fix, then resolve it.
- Ask me before you reply to or resolve a person's thread, even on a PR of mine.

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

Strong guidelines, not hard limits. When you go over, say so and why.

- Each PR is one small, self-contained change that builds and passes its tests on its own.
- Aim for 300 changed lines or fewer, 500 at most. Count code and tests you wrote, not lockfiles or generated files. Reviewers find markedly fewer defects past about 400 lines.
- Bigger than that: split it into a stack.
- Open PRs as drafts. Mark one ready for review, or merge it, when I ask you to; not on your own judgement.

## Stacks (git-spice)

Stacked PRs go through `git-spice`, unless my workflow choices name another stack tool; then follow that tool's own guidance instead of this section. Type `git-spice` in full, as `gs` is an alias only my own shell has, and pass `--no-prompt` so it never waits for input.

- A stack is dependent PRs, each on the one below. Aim for 3, never deeper than 5. Needing more means the work needs re-planning, not another layer.
- Plan the layers before writing code, and start the stack at the beginning: `wt switch -c <first-branch>`, then `git-spice repo init --trunk <default-branch> --remote origin`, then `git-spice branch track --base <default-branch>` to adopt it. For each next layer, stage its first change, then `git-spice branch create <branch> -m "<message>"`.
- Everything that shapes the stack goes through `git-spice`: creating, moving between (`up`, `down`, `top`, `bottom`), restacking, reordering, pushing and syncing stack branches, and opening or updating their PRs. Plain git or gh leaves its record of the stack wrong. If it has no command for what you need, stop and ask.
- Work inside one layer is ordinary: `git add`, `git commit`, `git diff`, `git status`, and `gh` for viewing PRs, checks and review comments. After committing to a layer with others above it, run `git-spice upstack restack`.
- Drafts and merges follow the PR rule above: `git-spice stack submit --fill --draft` opens drafts, `git-spice stack submit --no-draft` marks them ready when I ask, and `git-spice downstack merge --branch <target>` merges that layer and those below it when I ask. After a merge, run `git-spice repo sync --restack=upstack`.
- Keep a whole stack in one worktree. A restack skips a branch checked out in another worktree, and those above it, with only a warning. `git-spice log short` shows any left as `needs restack`.
