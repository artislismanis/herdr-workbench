---
type: Reference
title: "Install"
description: "The tools workshop needs, help with a failed step, and the flags, files and keys of `./install.sh`."
tags: ["install", "config", "keys"]
status: draft
generated: { by: claude-code/opus-5.6, at: "2026-12-26T00:16:18Z" }
---
`./install.sh` puts the workshop plugin into `$HOME`. It adds the workbench too, which is the config for herdr, worktrunk and hunk. Run it as your own user, as often as you like. It skips a file that already matches.

## Tools

You need Linux or Windows Subsystem for Linux (WSL), and these tools on your `PATH`. Log in to Claude Code and `gh` before you start.

| Tool | Minimum version | What it does here |
|---|---|---|
| [herdr](https://github.com/herdrdev/herdr/releases) | 0.9.5 | Runs the agents and the board |
| [worktrunk](https://github.com/max-sixty/worktrunk/releases) (`wt`) | 0.85.1 | Makes a worktree for each work item |
| [hunk](https://github.com/modem-dev/hunk/releases) | 0.26.0 | Opens the diff for your review |
| [`gh`](https://github.com/cli/cli/releases) | 2.48.0 | Reads issues and opens PRs |
| Python 3.11 or newer | 3.11, at `/usr/bin/python3` | Runs the `workshop` command |
| Claude Code | None set | Runs each step that needs an agent |
| `git` | None set | Holds the branch of each work item |
| `jq` | None set | Reads JSON in the scripts for herdr and hunk |

The first four minimums come from [`pins`](../../pins). A work item is one ticket, such as a GitHub issue. On a new WSL distro, start with [wsl-starter-script](https://github.com/artislismanis/wsl-starter-script). It installs the tools, then runs this installer at a pinned commit.

The install checks the first four tools:

- When one is too old, the install stops before it writes anything. It says which tool to upgrade.
- When herdr or hunk is missing, the install warns and goes on. Without herdr, it skips each part marked "needs herdr" below. Without hunk, it skips the `hunk-review` skill.
- When `wt` or `gh` is missing, the install goes on without a warning.
- When it can't read a version, it warns and goes on.

## If a step fails

`workshop doctor` checks the whole setup. It starts a real agent, which costs a little.

- **A tool is missing:** `./install.sh --check` lists herdr, `wt`, hunk and `gh`. It says which are missing. `workshop doctor` fails without `git`, Claude Code, herdr, `wt` or `gh`. Check for `jq` yourself, as neither command does. Add the tool, then run `./install.sh` again.
- **The install says `would be invalid with our block`:** check that the `python3` on your `PATH` is 3.11 or newer. Then fix your own settings in the file it names. A table can't appear there twice.
- **The shell can't find `workshop`:** put `~/.local/bin` on your `PATH`. Without herdr, the install skips the `workshop` command and the plugins.
- **A GitHub issue has no size or risk label:** by default, workshop won't start it. In your repo, run `gh issue edit <issue number> --add-label size-s,risk-low`. A new repo has neither label. Create them once with `gh label create size-s` and `gh label create risk-low`.
- **Someone else was the last to edit or comment on the issue:** workshop won't start it. The text of an issue steers the agent. Read it, then run `workshop start <repo> <issue number> --over-cap`.
- **The key for the board does nothing:** herdr still has its old keys. That happens when it was open during the install. Run `herdr server reload-config`, then press `prefix+shift+b`.

## Flags

```bash
./install.sh            # install or refresh
./install.sh --dry-run  # show what would change
./install.sh --check    # exit non-zero if anything differs from this repo
./install.sh --rollback # print an undo recipe; runs nothing
```

`--check` also gives the path, version and minimum of herdr, `wt`, hunk and `gh`. A missing one gets a line, but doesn't change the exit code.

## What it writes

With `$CLAUDE_CONFIG_DIR` set, each path under `~/.claude` moves there. `~/.claude.json` does too.

"Refreshed" means the install puts its own copy back when the file differs. A "marked block" is the part of a shared file that the install rewrites. The rest of that file is yours.

### Claude Code

| Path | What | On a second run |
|---|---|---|
| `~/.claude/rules/herdr-workshop/workbench.md` | A rule that Claude loads in every session. It covers one worktree per task, `uv run` and `poetry run`, PR size, stacks with `gh stack` and waits on CI. The install removes `~/.claude/rules/herdr-workbench`, the folder under its old name | Refreshed |
| `~/.claude/skills/workshop-config/SKILL.md` | A skill that walks you through the config of workshop. It asks for the critical settings first, then writes or updates the file | Refreshed |
| `~/.claude/skills/operate-workshop/SKILL.md` | A skill for working with the runs of workshop. It reads state through `--json`. It sorts the commands into those that read and those that act for you. It brings a decision to you as one question | Refreshed |
| `~/.claude/skills/hunk-review/SKILL.md` | The skill that comes with hunk, so it matches the installed binary. Needs hunk | Refreshed |
| `~/.claude/skills/herdr/SKILL.md` | The agent skill that `herdr --skill` prints, so it matches the installed binary. Needs herdr | Refreshed |
| `~/.claude.json`, `diffSidebarOpen` | Set to `false`, as you review in hunk. The diff panel of Claude Code would open over the agent | Left alone once the key is there, whatever its value |
| `~/.claude.json`, trust for `~/.local/state/workshop/runs` | Marks the folder as trusted. Each run gives its agent a folder in there. Claude Code asks you to trust an added folder. That question would stop a run that nobody watches. With `$XDG_STATE_HOME` set, the folder is under that | Left alone once trusted |
| The herdr integration for Claude | `herdr integration install claude`. It adds a hook, so herdr can resume Claude sessions after a server restart. Needs herdr | Installed if missing or not current |

### Worktrees, reviews and notes

| Path | What | On a second run |
|---|---|---|
| `~/.config/worktrunk/config.toml` | A marked block at the top. It puts worktrees at `~/.herdr/worktrees/<repo>/<branch>`, the layout of herdr. It holds the two hooks below and a `wt rm` alias. It also lists what `wt step copy-ignored` leaves out | Block rewritten. Anything below it is yours |
| `~/.config/worktrunk/hooks/worktree-setup` | The `pre-start` hook. It sets up a new worktree for its stack. It knows mise, uv, poetry, npm, terraform and dbt. It drops a `VIRTUAL_ENV` that came from the calling shell | Refreshed |
| `~/.config/worktrunk/hooks/sync-default-branch` | The `pre-switch` hook. It fast-forwards the local default branch to its remote. New branches then start from the tip | Refreshed |
| `~/.config/hunk/config.toml` | A marked block at the top. It shows agent notes and wraps long lines | Block rewritten. Anything below it is yours |
| `~/.config/plannotator-tui/config.toml` | A marked block at the bottom. `S` sends from the annotate pane, as `E` does. That matches `prefix+shift+s`. Send and close moves from `S` to `Z`, because the pane refuses one key for two actions | Block rewritten. Anything above it is yours |

### The config and plugins of herdr

Each row here needs herdr.

| Path | What | On a second run |
|---|---|---|
| `~/.config/herdr/config.toml`, or the file in `$HERDR_CONFIG_PATH` | A marked block at the bottom. It holds [the keys](#keys) and the rows of the sidebar. `[update] version_check = false` stops herdr from updating itself. The pin in wsl-starter-script is then the one thing that moves it. `herdr config check` reads the file before the install writes it. A clash with your settings stops the install, as a table can't appear twice | Block rewritten. Anything above it is yours |
| The worktrunk plugin | [herdr-worktrunk](https://github.com/devashish2203/herdr-worktrunk) at the commit in `pins` | Installed if missing or at another commit |
| The hunk plugin | [herdr-hunk-diff](https://github.com/jhochenbaum/herdr-hunk-diff) at the commit in `pins`. It opens hunk beside an agent | Installed if missing or at another commit |
| `~/.config/herdr/plugins/config/jhochenbaum.hunkdiff/config.toml` | The settings of the hunk plugin. It uses your `~/.local/bin/hunk` instead of its own copy | Refreshed |
| The annotate plugin | [herdr-annotate](https://github.com/plannotator/herdr-annotate) at the commit in `pins`. It opens Markdown in a pane, where you comment on it | Installed if missing or at another commit. The install warns when `plannotator-tui` is missing |
| The workshop plugin | `plugins/workshop`, through `herdr plugin link`. It moves with this checkout | Linked if missing or linked to another checkout |

### Scripts in `~/.config/herdr/bin`

Each row here needs herdr. The install refreshes a script when it differs.

| Path | What |
|---|---|
| `wt-open` | Makes or reuses a worktree through `wt`. Then it files that under its repo in the sidebar. `--rm <branch>` removes it and closes its workspace |
| `wt-remove-current` | Removes the worktree of the focused pane after a Y/n, and closes its workspace |
| `wt-prune` | Lists the merged worktrees of a repo, and removes them after a Y/n |
| `hunk-review-open` | Opens a review in hunk beside an agent. It loads the threads of the PR from GitHub |
| `hunk-pr-notes` | Loads the threads of a PR into the review that is open |
| `hunk-pr-push` | Posts the notes in hunk to the PR as one review |
| `send-to-agent` | Sends your comments to the agent, for `prefix+shift+s` |
| `pane-at-end` | Puts a new pane after every other pane in its row |
| `herdr-lib.sh` | Code the other scripts share |
| `win-bridge`, `win-bridge-listener.ps1` and `win-bridge-go.ps1` | Open links and show toasts on Windows with interop off. They do nothing until you [run the setup](../how-to/windows-and-wsl.md#links-and-toasts-on-windows). An install restarts its server when `win-bridge` changed |
| `open-link` | Runs in place of `xdg-open`. It opens a link through `win-bridge`, or copies it |
| `notify-send` | Runs in place of `notify-send`. It passes a toast to `win-bridge` |

### Commands and timers

Each row here needs herdr.

| Path | What | On a second run |
|---|---|---|
| `~/.local/bin/workshop` | A link to the `workshop` command, for `workshop doctor`, `workshop start` and more. See [its commands](commands.md) | Pointed back if it differs |
| `~/.local/bin/win-bridge` | A link to the script above | Pointed back if it differs |
| `~/.local/bin/xdg-open` | A link to `open-link`, unless you have a real `xdg-open` | Pointed back if it differs |
| `~/.local/bin/notify-send` | A link to the `notify-send` script above, unless you have a real `notify-send` | Pointed back if it differs |
| `~/.config/systemd/user/workshop-sample.service` and `workshop-sample.timer` | `workshop sample`, every 5 minutes. It notes how busy the machine is, for the Usage tab. **The install turns this timer on**, as it records usage and starts no work | Refreshed, and turned on |
| `~/.config/systemd/user/workshop-tick.service` and `workshop-tick.timer` | `workshop tick`, every 5 minutes unless `workshop schedule` changes it. **The install leaves this timer off**, as it starts work items with nobody watching. See [Run on a schedule](../how-to/run-on-a-schedule.md) | Refreshed, and never turned on |

## Keys

Press the prefix of herdr first. `~/.config/herdr/config.toml` lists the rest.

| Key | Does |
|---|---|
| `shift+b` | Opens [the board](board.md) |
| `shift+g` | Picks or creates a worktree, with the hooks of worktrunk. It replaces the `new_worktree` that comes with herdr. To open the branch of a PR, type `pr:1572` or paste its URL. It refuses a new branch with a name like `PR1572` or `#1572` |
| `shift+e` | Removes the focused worktree. `wt` refuses one with uncommitted changes, and keeps an unmerged branch |
| `shift+s` | Sends your comments to the agent. In hunk it sends your review comments. Anywhere else it sends the annotations you saved |

If herdr is already open, run `herdr server reload-config` to pick up new keys.

## Your own settings

- **herdr:** put your own tables in `config.toml` above the block of the install, not below it.
- **worktrunk:** put the settings of one machine below the block, such as `[projects."<id>"]` entries. Never commit them to this repo.

## Worktree hooks

`wt rm` fetches first, then runs `wt remove`. worktrunk makes its check for a merged branch before any hook runs. A fetch in a `pre-remove` hook would come too late. It would miss a branch that GitHub squash-merged.

The `pre-start` and `pre-switch` hooks warn and carry on when something fails. A `pre-*` hook that fails would stop the switch.

## Commands in a worktree

Nothing activates a venv. Run each command through the tool of the project. It picks the `.venv` of the worktree in any shell, for people and agents alike.

| Project has | Run |
|---|---|
| `uv.lock` | `uv run pytest`, `uv run python -m app` |
| `poetry.lock` | `poetry run pytest` |
| `package.json` | `npm run test`, `npx eslint` (node finds `node_modules` itself) |

Don't run `source .venv/bin/activate`. An activated venv stays on your `PATH` after you switch worktrees. `python` then uses the environment of the other worktree, and gives no sign of it. `uv run` also syncs the venv from `uv.lock` first. It is then up to date after a pull.
