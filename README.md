# Workshop

**Hand over a ticket. Get back a pull request that has passed your tests and a tough review.**

You decide what gets built and what gets merged. Workshop has Claude Code do the rest, on your own machine.

## The problem

Coding agents are fast. You are the slow part.

Start one, and it's magic. Start five, and you have a new job: chasing each one and reading code that nobody has tested. The agents write more, but you don't finish more.

Writing the code was never the whole job. Someone has to plan it, test it, doubt it and send it back. **Workshop gives that job to agents too.**

## How it works

1. **You pick a ticket** from GitHub, Jira or a Markdown file.
2. **One agent plans it. A fresh one builds it,** in its own copy of your repo.
3. **Your tests run. Then an agent that didn't write the code reviews it.** If it finds a fault, the work goes back to be fixed.
4. **You get a draft pull request,** with the review notes beside the diff.
5. **You merge it, or say what to change.**

Tickets move side by side, and one board says which of them need you.

## What makes it different

Plenty of tools help you run more agents. Workshop helps you **finish more work**.

- **It doesn't take the agent's word for it.** "Done" has to be proved, line by line, against what the ticket asked for. On bigger, riskier work, a second agent writes tests that the builder never sees.
- **Care matches risk.** A typo gets a quick, cheap run. A big change to your login gets a stronger model, more reviewers and your yes on the plan.
- **It knows when to stop.** Each run has a budget and a limit on retries. When it's stuck, it asks you one clear question.
- **There's nothing new to sign up to.** It uses the Claude plan and the tools you have.

**The proof is this repo.** Workshop built [more than 400 of the pull requests merged here](https://github.com/artislismanis/herdr-workshop/pulls?q=is%3Apr+is%3Amerged+head%3Aworkshop%2F).

## Get your first pull request

You need Linux or WSL, a Claude plan, a GitHub login and [a few tools](docs/reference/install.md). Pick a small ticket you've been putting off.

**1. Install it.** Open herdr, then run this in a pane.

```bash
git clone https://github.com/artislismanis/herdr-workshop.git && cd herdr-workshop && ./install.sh
```

**2. Point it at your repo.** Claude asks a few questions and writes the config. Type `/exit` when it's done. Then open Claude once in your own repo, so it trusts the folder. Type `/exit` there too.

```bash
claude "/workshop-config"
cd <your repo> && claude
```

**3. Hand over the ticket, and watch.** On GitHub, first give it a size label and a risk label, such as `size-s` and `risk-low`. `<repo>` is the name of your repo in the config.

```bash
workshop start <repo> <issue number>
workshop open-board
```

Go and do something else until your pull request is ready. If a step fails, [start here](docs/reference/install.md).

## Is it for you?

**Yes,** if you use Claude Code, live in the terminal and have more tickets than time.

**Not yet,** if you want a web app, a hosted service or an agent other than Claude Code.

## Go further

- [Follow a ticket from idea to merge](docs/reference/workflow.md)
- [See what an agent can't do](docs/reference/safety.md)
- [Start tickets on a timer](docs/how-to/run-on-a-schedule.md)
- [Open links and see toasts on Windows](docs/how-to/windows-and-wsl.md)
- [Browse all the docs](docs/index.md)

Workshop is a plugin for [herdr](https://github.com/herdrdev/herdr), a terminal for coding agents. [Help build workshop](CONTRIBUTING.md). MIT licence.
