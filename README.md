# herdr-workshop

Workshop turns your work items into draft pull requests. Agents build, test and review each one. You make the decisions. It is a plugin for herdr, a terminal that runs coding agents side by side. It needs herdr, worktrunk (`wt`), hunk and `gh` on your `PATH`. Each must be at the minimum version in [`pins`](pins) or newer. It also needs `git`, `jq` and Python 3.11 or newer.

It is for developers who use Claude Code and have more work items than time. You keep a backlog in GitHub issues, Jira or Markdown files. Workshop takes each work item through a plan, a build and a review. It stops and asks when a choice is yours.

It runs on Linux and on Windows Subsystem for Linux (WSL). Log in to Claude Code and `gh` first. On a new WSL distro, start with [wsl-starter-script](https://github.com/artislismanis/wsl-starter-script). It installs the tools, then runs the installer of this repo at a pinned commit.

## Quick start

This takes you from a clone to your first run, on one GitHub issue. Run every step in a [herdr](https://github.com/herdrdev/herdr) pane.

1. Clone this repo and go into it.

   ```bash
   git clone https://github.com/artislismanis/herdr-workshop.git && cd herdr-workshop
   ```

2. Install the config, the skills and the `workshop` command.

   ```bash
   ./install.sh
   ```

3. Set up your config. The `workshop-config` skill asks you questions, then writes the file. Then type `/exit`.

   ```bash
   claude "/workshop-config"
   ```

4. Tell Claude Code to trust the folder of your own repo. Say yes when it asks, then type `/exit`.

   ```bash
   cd <path of your repo> && claude
   ```

5. Check the setup. This starts a real agent, which costs a little.

   ```bash
   workshop doctor
   ```

6. Give one issue a size and a risk. `<key>` is the issue number.

   ```bash
   gh issue edit <key> --add-label size-s,risk-low
   ```

7. Start a run on that issue. `<repo>` is the name of the repo in your config.

   ```bash
   workshop start <repo> <key>
   ```

8. Open the board and watch the run.

   ```bash
   workshop open-board
   ```

The run ends in a draft PR for you to review. The board says when it needs you.

### If a step fails

- **A tool is missing:** `./install.sh --check` lists it. Add it, then run `./install.sh` again. Without herdr, the install skips the plugins and the `workshop` command.
- **The shell can't find `workshop`:** put `~/.local/bin` on your `PATH`.
- **GitHub says a label is missing:** a new repo has neither. Create them once with `gh label create size-s` and `gh label create risk-low`.
- **Someone else changed the issue last:** workshop won't start it. The text of an issue steers the agent. Read it, then add `--over-cap` to the start command.
- **The key for the board does nothing:** herdr still has its old keys. That happens when it was open during the install. Run `herdr server reload-config`, then press `prefix+shift+b`.

## What you get

- **A worktree for each work item.** Agents work side by side and leave your own checkout alone.
- **Checks before you look.** The tests of your repo run, then a fresh agent reviews the change.
- **One board.** It lists what waits for you, what agents are working on and what is next.
- **Reviews in hunk.** You read the diff next to the notes from the AI review. Then you send your comments back.
- **You stay in charge.** By default, you start each run and merge each PR.

The install also sets up your workbench. That is the config for herdr, [worktrunk](https://github.com/max-sixty/worktrunk) and [hunk](https://github.com/modem-dev/hunk).

## Where to go next

| You want to | Read |
|---|---|
| Follow a work item from idea to merge | [Workflow](docs/reference/workflow.md) |
| Look up a command, a setting or a feature | [Workshop README](plugins/workshop/README.md) |
| See what the install writes, its flags and its keys | [Install](docs/reference/install.md) |
| Get links and toasts on Windows, or keep WSL running | [Windows and WSL](docs/how-to/windows-and-wsl.md) |
| Start work items on a timer | [Run on a schedule](docs/how-to/run-on-a-schedule.md) |
| Know what an agent can't do | [Safety](docs/reference/safety.md) |
| Change this repo | [Contributing](CONTRIBUTING.md) |
| Browse every page | [Docs](docs/index.md) |

## Licence

MIT
