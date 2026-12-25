# herdr-workshop

A workshop for building software with agents. It sets out your workbench: the config for [herdr](https://github.com/herdrdev/herdr), [worktrunk](https://github.com/max-sixty/worktrunk) and [hunk](https://github.com/modem-dev/hunk), the tools it's built on. It installs into `$HOME` and expects the tools themselves on `PATH` already: herdr, `wt`, hunk and `gh`, each at the minimum version in `pins` or newer. The install stops before it writes anything when one is older, and says which to upgrade. A tool that isn't there, or a version line it can't read, only warns. [wsl-starter-script](https://github.com/artislismanis/wsl-starter-script) installs the tools, then runs this repo's installer at a pinned commit.

Its workshop plugin for herdr takes work items from the backlog to draft PRs that agents have built, checked and reviewed, and stops for you at each decision. [docs/reference/workflow.md](docs/reference/workflow.md) shows the path a work item takes and the gates on the way, and the [workshop README](plugins/workshop/README.md) is the way in to its how-to and reference pages. The rest of the docs start at [docs/index.md](docs/index.md).

## What it installs

| Path | What | On re-run |
|---|---|---|
| `~/.config/worktrunk/config.toml` | A marked block at the top: worktrees at `~/.herdr/worktrees/<repo>/<branch>` (herdr's layout), the two hooks below, a `wt rm` alias, copy-ignored excludes | Block rewritten; anything below it is yours and stays |
| `~/.config/worktrunk/hooks/worktree-setup` | `pre-start`: sets up a new worktree for its stack (mise, uv, poetry, npm, terraform, dbt). Drops a `VIRTUAL_ENV` inherited from the calling shell | Refreshed if it drifts |
| `~/.config/worktrunk/hooks/sync-default-branch` | `pre-switch`: fast-forwards the local default branch to its remote, so new branches start from the latest | Refreshed if it drifts |
| `~/.claude/rules/herdr-workshop/workbench.md` | Claude rule, loaded in every session: one worktree per task, `uv run` / `poetry run`, PR size, stacks with `gh stack`, waits on CI. Under `$CLAUDE_CONFIG_DIR` when that's set | Refreshed if it drifts |
| `~/.claude/skills/workshop-config/SKILL.md` | Claude skill that walks you through workshop's config, critical settings first, then writes or updates it. Under `$CLAUDE_CONFIG_DIR` when that's set | Refreshed if it drifts |
| `~/.claude/skills/operate-workshop/SKILL.md` | Claude skill for driving workshop's runs: reads state through `--json`, says which commands only read and which act for you, and brings a decision to you as one question. Under `$CLAUDE_CONFIG_DIR` when that's set | Refreshed if it drifts |
| `~/.config/herdr/config.toml` | A marked block at the bottom: `[update] version_check = false`, so the starter's pin is the only thing that moves herdr, plus the keys below. Checked with `herdr config check` before it's written; a clash with your settings (a table can't appear twice) stops the install | Block rewritten; everything above it is yours and stays |
| `~/.claude/skills/herdr/SKILL.md` | herdr's agent skill, from `herdr --skill`, so it matches the installed binary | Refreshed if it drifts |
| herdr's Claude integration | `herdr integration install claude`: a hook that lets herdr resume Claude sessions after a server restart | Installed if missing or not current |
| `~/.config/herdr/bin/wt-open` | Makes or reuses a worktree through `wt`, then files it under its repo in the herdr sidebar. `--rm <branch>` removes it and closes its workspace | Refreshed if it drifts |
| `~/.config/herdr/bin/wt-remove-current` | Removes the focused pane's worktree after a Y/n, and closes its workspace | Refreshed if it drifts |
| `~/.config/herdr/bin/win-bridge` | Opens links and shows toasts on Windows with interop off, with `~/.local/bin/notify-send` linked to its stand-in unless a real one exists. Off until you run its setup: see [below](#links-and-toasts-on-windows) | Refreshed if it drifts |
| herdr's worktrunk plugin | [herdr-worktrunk](https://github.com/devashish2203/herdr-worktrunk) at the commit in `pins` | Installed if missing or at another commit |
| herdr's workshop plugin | `plugins/workshop`, linked with `herdr plugin link`, so it moves with this checkout | Linked if missing or linked to another checkout |
| `~/.local/bin/workshop` | Symlink to the plugin's command: `workshop doctor`, `workshop start` and so on. See [its commands](docs/reference/commands.md) | Repointed if it drifts |
| `~/.config/systemd/user/workshop-tick.{service,timer}` | `workshop tick`, every 5 minutes unless `workshop schedule` changes it. Installed but off, because turning it on starts work items unattended | Refreshed if it drifts; never enabled |
| `~/.config/plannotator-tui/config.toml` | A marked block at the bottom: `S` sends from the annotate pane, as `E` does, so it matches `prefix+shift+s`. Send and close moves from `S` to `Z`, because the pane refuses one key for two actions | Block rewritten; everything above it is yours and stays |

| Key, after herdr's prefix | Does |
|---|---|
| `shift+g` | Pick or create a worktree, with worktrunk's hooks. Replaces herdr's built-in `new_worktree`. Type `pr:1572`, or paste the PR's URL, to open a PR's own branch; a new branch named like `PR1572` or `#1572` is refused |
| `shift+e` | Remove the focused worktree. `wt` refuses a dirty one and keeps an unmerged branch |
| `shift+s` | Send your comments to the agent. In hunk it sends your review comments, and anywhere else the annotations you saved |

A running herdr picks up new keys after `herdr server reload-config`.

`wt rm` fetches, then runs `wt remove`. worktrunk decides whether a branch is merged before any hook runs, so a fetch inside a `pre-remove` hook would be too late to spot a branch that was squash-merged on GitHub.

Both hooks warn and carry on rather than fail: a failing `pre-*` hook aborts the switch.

## Running commands in a worktree

Nothing activates a venv. Commands go through the project's own tool, which always picks the worktree's `.venv`, in any shell, for people and agents alike:

| Project has | Run |
|---|---|
| `uv.lock` | `uv run pytest`, `uv run python -m app` |
| `poetry.lock` | `poetry run pytest` |
| `package.json` | `npm run test`, `npx eslint` (node finds `node_modules` itself) |

Don't `source .venv/bin/activate`: an activated venv stays on PATH after you switch worktrees, so `python` quietly runs the other worktree's environment. `uv run` also syncs the venv from `uv.lock` first, so it's never stale after a pull.

herdr's parts are skipped with a warning when `herdr` isn't on PATH. In herdr's `config.toml`, add your own tables above our block, not below it.

Machine-local worktrunk settings, such as `[projects."<id>"]` entries, go below the block. Never commit them here.

## Links and toasts on Windows

With WSL interop off, nothing in WSL can start a Windows program, so by default `xdg-open` (the board's `o`, `gh --web`) copies the link for you to paste. Links already on screen open with Shift+click, which Windows Terminal handles itself.

`win-bridge` lets Windows reach in instead: a script on Windows asks WSL for work over `localhost`, which WSL forwards by default, so it needs no interop, admin, firewall rule or `/mnt/c`. Then links open in your Windows browser, and herdr's notifications, such as an agent finishing, show as Windows toasts, workshop's included. Clicking one goes to its workspace in herdr and brings forward the Windows Terminal window and tab herdr is in, found by its tab title, and one with a PR has an Open PR button. Windows PowerShell can't hear a click on its own toast, so the listener registers a `win-bridge-<port>:` link type for you alone, no admin, and the click opens that. A toast that two workspaces could match goes to the board instead. herdr sends them through `notify-send`, which the install points at win-bridge, so herdr's config needs `delivery = "system"` under `[ui.toast]`; setup says so if it's missing. herdr only notifies while a herdr window is attached, and not for the tab you're looking at. To turn it on:

```bash
~/.config/herdr/bin/win-bridge setup                     # links to github.com and your workshop Jira
~/.config/herdr/bin/win-bridge setup github.com example.com  # or name the sites
```

It prints a few lines to paste into PowerShell on Windows, no admin needed. They fetch the listener and register a scheduled task that runs it now and at every sign-in, hidden by `conhost --headless`, so no window ever shows. It prints how to remove it too, and the [keep WSL running](#keep-wsl-running) task with your distro filled in, each step numbered and marked PowerShell or WSL. Each distro gets its own listener: distros share one network, so setup picks a free port for this one (kept on re-runs; `WIN_BRIDGE_PORT` overrides it), and the Windows folder, task and link type are named after the distro or port, so several distros can each have one. `win-bridge status` says whether Windows is listening; when it isn't, links are copied as before. Updates need no re-paste: an install restarts the server when `win-bridge` changed, and each poll tells the listener which copy is current, so an old one fetches itself again and hands over. A listener set up before that arrived needs one last re-paste.

For a click to find herdr for sure, run it in a tab named `herdr`. In Windows Terminal, add a profile with `"name": "herdr"`, `"tabTitle": "herdr"`, `"suppressApplicationTitle": true` and `"commandline": "wsl.exe -d <distro> -- bash -lc herdr"`, and to have it open with Windows Terminal, set `"startupActions": "new-tab -p herdr"`. Without one, a click looks for herdr's own title, then a tab named after the distro, and picks the first if there are several.

Windows opens only `https` links to the sites named at setup, so nothing in WSL can make it open anything else. Events reach the server through a folder, not the port, so a web page can't send any. Toasts need PowerShell in FullLanguage mode (`$ExecutionContext.SessionState.LanguageMode`); in ConstrainedLanguage, links still open but toasts don't show.

## Keep WSL running

WSL stops a distro a while after its last terminal closes, which stops workshop's timers and win-bridge with it. A scheduled task that holds a hidden `sleep infinity` keeps it up from sign-in. Paste this into PowerShell on Windows, no admin needed, with your distro's name from `wsl -l -v`:

```powershell
$distro = "Ubuntu"
$run = New-ScheduledTaskAction -Execute conhost.exe -Argument "--headless wsl.exe -d $distro --exec sleep infinity"
$keep = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "WSL-KeepAlive-$distro" -Action $run -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME) -Settings $keep -Force > $null
Start-ScheduledTask -TaskName "WSL-KeepAlive-$distro"
```

`wsl -l -v` should then say Running, and keep saying it after you close every terminal. The VM stays in memory all day, so cap it with `memory=` in `%UserProfile%\.wslconfig` if needed. Nothing runs while Windows sleeps or you're signed out. To remove it: `Unregister-ScheduledTask "WSL-KeepAlive-$distro" -Confirm:$false`.

## Install

```bash
./install.sh            # install or refresh
./install.sh --dry-run  # show what would change
./install.sh --check    # exit non-zero if anything differs from this repo
./install.sh --rollback # print an undo recipe; runs nothing
```

Runs as your own user. Re-running is a no-op when nothing changed.

## Known quirks

**Unreadable active tab on herdr's `terminal` theme (herdr 0.9.5, Windows Terminal).** herdr draws the active tab's text in its panel colour, or in the divider line colour when no panel colour is set, as in this theme. That gives dark grey on blue. herdr also makes renamed tabs bold, and Windows Terminal draws bold black as bright black by default, which is grey as well.

To fix it, do both:

1. In `~/.config/herdr/config.toml`, under your `[theme]` section, add:

   ```toml
   [theme.custom]
   panel_bg = "black"
   ```

2. In Windows Terminal, set Settings > Profiles > Defaults > Appearance > Intense text style to Bold font, or add `"intenseTextStyle": "bold"` under `profiles.defaults` in `settings.json`.

The install leaves this to you, because it would break on an existing `[theme.custom]` section and only suits the `terminal` theme. Side effects: bold text in all terminal apps no longer brightens, and in colour schemes where black differs from the background, such as Dark Modern, the tab row shows as a darker strip. Don't set `surface_dim` to fix the text, as it also recolours the divider lines. An exact colour such as `panel_bg = "#1f1f1f"` works without the Windows Terminal setting, but no longer follows the colour scheme.

## Develop

```bash
./lint.sh               # bash -n + shellcheck, and the docs check, which needs uv
uv run --script lib/docs_tool.py lint --root docs   # the docs check alone
bats tests/             # every test uses a throwaway HOME and temp git repos
uvx --with pytest-xdist==3.9.0 pytest@9.2.0 -n auto plugins/workshop/tests
(cd plugins/workshop && PYTHONPATH=. python3 evals/free/replay.py)   # free replayed evals
uvx ruff@0.17.6 check --select F821 plugins/workshop  # undefined names
```

CI runs all of these on every PR. Test installs on a throwaway distro, not your daily one.

Other workflows:

- `bump-plugins`, on the 1st and 15th: moves the plugin commits in `pins` to upstream's tip and opens a draft PR with a compare link for each. Reviewing those diffs and merging is the approval. Close and reopen the PR to run CI on it. Dependabot bumps the Actions on the same days, after a week's cooldown.
- `skill-evals`, when a skill or `config.example.toml` changes: runs eval cases against a real Claude. `workshop-config` and `operate-workshop` each have a job. A job runs its trials when its inputs change, and can reuse a stored pass. Needs a `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` repo secret and skips without one. The HTML report, and each case's full result with the judges' votes are attached to the run for 7 days, with each run's whole trace when a case fails ([pass rates, causes of past failures and cost](docs/reference/skill-evals.md)).
- `prompt-evals-ai-review`, `prompt-evals-security`, `prompt-evals-tasks`, `prompt-evals-build` and `prompt-evals-talks`, when their steps' prompts, its evals or the harness change: replay real review rounds against `ai-review.md` (recall, noise and cost per review), review a planted security hole and a sound change with `security.md` (graders passed and cost per run), plan a clear and a vague work item with `tasks.md`, build a small one with `build.md`, and hold two `interview-work-item` talks on a work item of build steps, one on requirements and one on requirements and design (graders passed and cost per run) ([how](plugins/workshop/evals/README.md)). All need a `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` secret and skip without one. The reports are attached to the run.

## Licence

MIT
