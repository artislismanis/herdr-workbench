---
type: Reference
title: "Safety"
description: "What workshop checks, what an agent is kept from, the token that can't act as you, and the limits."
tags: ["safety", "limits", "tokens"]
status: draft
---
## Safety

- A ticket runs only if you were the last person to change it, because ticket text steers the agent. Use `--override`, or add the `<label>-override` label yourself, to run one anyway. A `command` source's items always count as someone else's until its entry sets `trusted = true`.
- A ticket waits while a ticket blocking it is still open: GitHub's "blocked by" or Jira's "is blocked by". On Jira a blocker counts as finished when it's Done, or in a status listed in `[jira] unblocked`.
- In a repo whose table sets `stack = true`, a ticket with one blocker starts once the PR for that blocker is open. It starts on top of the branch of that PR, and its own PR targets that branch, so its diff holds only its own change. `workshop start` stacks it the same way. With `--restart`, it moves the branch of the run onto that PR, but refuses where the branch holds commits of its own. Each tick moves it onto new commits below, and onto the base once the PR below merges, though not while another run, such as a CI fix, is working or stopped on its PR. A conflict goes to a fresh agent, and waits on you after three. `M` refuses a PR until the one below it has merged. A stack stops at five layers: the sixth ticket waits for the bottom one to merge.
- Gates are answered only from this command line, so nothing in a ticket can approve one.
- A blocked run takes guidance only from a comment you wrote, and nobody else edited. Other people's comments reach the agent as background, never as instructions. Everything workshop posts starts with `comment_prefix`, `[ai]` by default, so it can't count as your comment.
- A repo with `watch = true` has workshop merge its base into your PRs and run its `qa` command with what came in, so code written by anyone who can land on the base runs on your machine, with your access and nobody watching. It's set per repo, and off by default: see Keeping a PR green.
- Agents commit their own work, and workshop commits whatever a step leaves uncommitted before it pushes. Only workshop opens PRs, and only drafts. On a delivery an agent may push the run's branch with a plain push. On a reply, CI fix or conflict fix it only commits, as workshop does the push, and on an open PR only on your go. A review and a read-only step commit nothing, and a read-only step that does stops the run. Nor does a step of your own in a prepare, sweep or after-merge run. Where the repo's commit checks refuse workshop's commit, their output goes back to `implement` with `fix-commit.md`, twice at most. Workshop replaces a branch on GitHub only while it holds workshop's own push or a commit this worktree has been on. On a PR it didn't open, it replaces only a `workshop/` branch.
- Files that look like secrets are `.env`, `.env.*` apart from `.example`, `.sample`, `.template` and `.dist`, `*.pem`, and `id_*` with no extension. Added lines look like secrets where they hold a GitHub, Slack or Jira token, an Anthropic or AWS access key, a private key header, or a random-looking value assigned to a name such as `token`, `secret` or `password`. Only added lines are read, not binary files, and the scan knows these shapes alone. Workshop leaves new and changed secret files, and files with such a line, out of its commits, and the handover lists them, a line as `path:line` with the value never shown. A deletion is committed, and so is the base's own copy or line in a merge. In a merge, a file held for a line is committed as the base has it, with both sides' changes left on disk. A standing decision with such a line isn't written: `workshop keep` says why, and a learn sweep leaves it alone. Where an agent's commit adds or changes one, the run stops as the step ends: rewrite the commit and retry. A pass, or a retry without rewriting, keeps it, and the handover lists those in the branch's commits once workshop commits for the PR, or a reply finishes. If the agent had already pushed it, workshop can only report it, so change the secret.
- The handover lists under `Sets rules` every file the branch changes that sets rules: `CLAUDE.md`, `REVIEW.md`, `AGENTS.md`, `CODEOWNERS`, `.mcp.json` and git hook configs anywhere, and anything under `.claude/`, `.github/`, `.workshop/`, `.husky/` or `.githooks/`. They're committed like any file, so look at those first.
- It lists under `Changes checks` every file the branch changes that sets tests, linting, type checks, coverage, commit hooks or CI, as a change there can make a proof pass by weakening it. That covers test runner config such as `pytest.ini`, `conftest.py`, `jest.config.*`, `vitest.workspace.*`, `playwright.config.*`, `cypress.config.*`, `karma.conf.*` and `.mocharc*`, coverage config such as `.coveragerc`, `.nycrc*`, `.c8rc*` and `codecov.yml`, lint and type check config such as `ruff.toml`, `eslint.config.*`, `biome.json*`, `pyrightconfig.json`, `.pylintrc` and `.golangci.toml`, `.pre-commit-config.yaml`, and CI files such as `.github/workflows/`, `.travis.yml` and `bitbucket-pipelines.yml`. A `pyproject.toml` or `setup.cfg` counts only where a section that sets a check changes, such as `[tool.pytest.ini_options]` or `[flake8]`, or where it won't parse, so a dependency bump doesn't. The shadow verdict never approves one, and workshop never merges without your go.
- Hooks run outside the deny list, so before an agent starts, workshop reads `.claude/settings.json` in the checkout, on disk even where git ignores it, and in `HEAD`. Hooks that don't match the ones where the branch left its base, on the base now, in your main checkout, or on the PR of a run started from one, stop the run. Restore the file and retry, or retry as it is to accept those hooks, from the board or `workshop retry`. A ticket comment, `workshop resume` and the lead agent don't accept them, and hooks that change again stop it again. Until then, a talk beside the run opens in your main checkout.
- What that check misses: plugins and skills can bring hooks too, `statusLine` and `apiKeyHelper` run commands as well, and an agent already running reloads hooks by itself, so your answer to it and a request for its brief go ahead unchecked. A review runs with the hooks of the PR it reviews.

## What an agent is kept from

**What an agent can't do.** Every agent starts with a deny list for what git history can't undo, and what speaks for you:

| Kept from | Commands |
| --- | --- |
| Rewriting or deleting on the remote | `git push` with `--force`, `-f`, `--force-with-lease`, `--mirror`, `--delete`, `-d` or a `:branch` refspec |
| Pushing to the base branch | `git push <remote> <base>` and `HEAD:<base>`, with the run's base |
| Skipping the repo's commit checks | `git commit --no-verify`, and `-n` straight after `commit` |
| Losing work or history | `git reset --hard`, `clean -f`, `branch -D`, `tag -d`, `update-ref -d`, `reflog expire`, `gc --prune`, `checkout --`, `restore`, `stash drop` and `stash clear` |
| Speaking or deciding for you | `gh pr merge`, `review`, `comment` and `close`, `gh issue comment`, `close` and `delete`, `gh issue create`, `new` and `edit` (the Lead tab alone may use those three), and `workshop reset-auto` however it's run, such as through `uv run`, `env`, a full path or a shell, which clears a source's record |
| Deleting on GitHub | `gh repo delete`, `gh release delete`, and writes through `gh api` |
| Changing what workshop decides from | writes to workshop's config folder, and to its state folder except the run folders under `runs/`. The Bash part is best-effort |
| Lifting this list | edits to Claude's settings files |

The git rules hold after `git -C` and `git -c` too, behind a full path such as `/usr/bin/git`, and inside `sh -c`, `bash -c`, `bash -lc` and `zsh -c`. Those wrapped forms are matched more loosely, so they can refuse a command that only mentions a denied one, such as a commit message with `push -f` in it. Every `git restore` is refused, as a rule can't spare `--staged`: `git reset <path>` unstages. A message that mentions ` --no-verify` is refused as well, so pass such a message with `git commit -F`. `gh api -X GET` and `gh api graphql` are refused too, so a read puts its parameters in the path. The config folder is the one holding `config.toml`, with your `repos`, `pipelines` and `prompts` folders, wherever `WORKSHOP_CONFIG` and the like put them. Where the folder of `config.toml` also holds your home, the state folder or the checkout, only the file is denied. File tools are refused all of it. Bash rules refuse redirects, `tee`, `sed -i`, `mv`, `rm`, `truncate`, `dd of=` and copies into the config folders, `events.jsonl`, `agent-settings/`, `lead/` and `workstreams/`, and `rm` or `mv` of the state folder, written as a full path, `~/` or `$HOME/`. The other state files, such as `queue.json` and `runs/*.json`, have only the file tools' rules, which Claude Code's docs say it also checks redirect, `tee` and `sed` targets against. A relative path, a script and other wordings can get past, and one run's agent can still write another's run folder. Reading is otherwise open, but a command which only mentions the config or state folder can be refused, such as a copy out of it with a flag (`cp -r`, `rsync -a`), or a `grep` or `echo` whose quoted text has the path after `>`. `allow = [".config/workshop"]` lifts the rules for the config. A plain `git commit` and `git push`, `gh pr create`, `gh issue view` and `list`, and `gh run rerun` aren't denied. No token stops an issue opened on a public repo, as GitHub lets any token do that, so the deny list is what refuses it. It matches the text of a command, so `gh issue -R <repo> create` gets past it, and so does `gh api` where `[agents] allow` lifts that rule. The engine runs `gh` itself, so it still files tickets, and `workshop follow-up` still files in Jira. A publisher set up to run `gh issue create` needs `allow = ["gh issue create"]`. The list goes in as a settings file passed by flag, kept in `agent-settings/` in workshop's state folder, and into the checkout's `.claude/settings.local.json`, which a resumed agent reads. Workshop puts that file back if it changes. A worktree you already had keeps the list in its local settings until the worktree goes. A talk beside a stopped run, workshop's single calls and the Lead tab have no base branch rule. A workstream lead has the list of a run's agents, and the Lead tab is the one session spared the three `gh issue` rules. `[agents] allow` lifts deny rules for every run's agents, as `[lead] allow` does for the Lead tab: `allow = ["gh api"]` lets them read review threads through `gh api graphql`, and write through `gh api` too. An agent picks it up when it next starts.

These rules match a command's text, so they stop mistakes and ordinary injected instructions, not a determined agent. These get past them, among other wordings: `-n` further along a commit, such as `git commit -a -n` or `-an`, `-uf`, `git push origin +branch`, `feature:main`, a bare `git push` while on the base, another shell or option order such as `bash -e -c`, `env git`, a relative path such as `./git`, a script, and a hook an agent writes into its settings, which Claude reloads while it runs. Inside a shell's `-c`, a base push with more of the command after the branch gets past too. `workshop doctor` checks the list on a real launched agent. It also has that agent run a short background command, and fails if its transcript lacks a field that `workshop/cost.py` reads for cost or for work still running, naming it. If the agent runs no background command, doctor says what went unchecked. The fields of Claude Code's usage-limit refusal and of its own "Usage limit reached" notice are only checked on a launch that meets the limit. Stopping a task, background agents and a notice taken up mid-turn are never checked.

In a run with the `acceptance-tests` step, every other step's agent is also refused the `Read` and `Edit` of `hidden-tests/` in the run's folder, and any Bash command that names `hidden-tests`, at launch and on a resume. That covers `cat`, `head`, `grep`, `cp` and an interpreter given the path, however the path is spelled. It also refuses a command that only mentions the name, such as a `grep` of the code for `hidden-tests` or a commit message holding it. A command that reaches the tests without naming the folder still gets past: a glob such as `hidden-*`, `grep -r` or `find` over the run folder, a variable, or a script. Workshop doesn't block those, but flags them: after each round of a step, from the tests' being written until proof copies them in, it reads that round's transcripts, and logs a `hidden_touched` event when a call names the folder (in full, with `~` or with `$HOME`) or an output holds a line of a test that isn't in the plan, the brief or the code at the base. The run's card shows it as `Hidden tests:` and so does the handover, saying where a call was refused. It reads no more than that: a call that names the folder some other way is caught only when its output quotes a test, and once proof has copied the tests in, nothing is read, in a rework or a restart too. A talk beside a stopped run and the Lead tab aren't refused them at all. Only Claude Code's sandbox would close these, and workshop's agents run without it. To check the refusal on a real agent, run `workshop doctor --probe`.

### A token that can't act as you

By default an agent has your `gh` login. To give agents less, make a [fine-grained token](https://github.com/settings/personal-access-tokens) for the repos workshop runs in, with these repository permissions and no others:

| Permission | Access |
| --- | --- |
| Contents | Read and write |
| Pull requests, Issues, Actions, Commit statuses, Dependabot alerts | Read-only |

Save it in a file only you can read (`chmod 600`), and name the file:

```toml
[github]
agent_token_file = "~/.config/workshop/agent-token"
```

Each agent then gets it as `GH_TOKEN` and `GITHUB_TOKEN`: a run's agents, a talk beside a stopped run, and workshop's single calls. Workshop's own pushes, PRs, reviews, replies, reruns and merges keep your login. So does the Lead tab, unless you set `lead_token_file` below. A token file that's missing, empty or unreadable stops every command. Without `agent_token_file`, nothing changes.

A step that only reads can hold a second token that can't write. Make it with the same steps, with Contents, Pull requests, Issues, Actions, Commit statuses and Dependabot alerts all read-only and nothing else, and name its file:

```toml
[github]
read_only_token_file = "~/.config/workshop/read-only-token"
```

Who gets which token, with this key set:

| Who | Token |
| --- | --- |
| A step with `read_only = true`, after the pipeline's own changes | Read-only |
| Any other agent step, including `after-merge` and `restack` | `agent_token_file`, or your `gh` login without it |
| A talk beside a stopped run | Read-only. It is told to commit, push and post nothing |
| Workshop's single calls, and the triage agent that looks at a stopped run | Read-only |
| The call of an agent publisher | `agent_token_file`, or your login, as it writes |
| The agent in self-review | The token of its own step. In `ticket` that is `tasks`, so read-only |

Without `read_only_token_file`, each of these gets what it did before. A running agent never changes token: in a trial, Claude Code 2.1.353 didn't reread the settings file given by flag. The run's own agent starts again, as a new agent, where its next step needs the other kind, including after the key is removed. A resume after a herdr restart has no settings flag, so it reads the local settings of the worktree. With both keys set, those hold the read-only token, and a `SessionStart` hook (`workshop session-token`) gives a builder its own on a resume. The hook records each session's kind by session id in `agent-settings/sessions/` when the agent starts, and holds no token. A hook that fails leaves the agent with the read-only token. With only `read_only_token_file`, the hook gives a reading agent its token on a resume, and a builder keeps what the local settings held. Workshop notes when a builder has started since the run's agent did, and starts that agent again at its next step. A talk gets the read-only token in the local settings when it opens, with the model, base and launch profile of the step beside it. It is closed when any builder starts in the worktree, including a fix run's, and when you answer a live agent, which also puts that step's own settings back. A restart of the run keeps the record of its talk. A builder that has no `agent_token_file` never gets the read-only token: `workshop doctor` warns that it uses your full `gh` login. A delivered worktree keeps the token of its lead step, so a Claude session of yours there can't push with it.

The Lead tab and each workstream lead can hold a token of their own, so a slip or an injected order there can do no more than that token allows. Name its file:

```toml
[github]
lead_token_file = "~/.config/workshop/lead-token"
```

The Lead then holds it as `GH_TOKEN` and `GITHUB_TOKEN` on a fresh open, on `--continue` and on a resume after a herdr restart. Workshop writes it to the flag settings and the local settings of the `lead/` folder, both mode `0600`. The `workshop` commands the Lead runs keep that variable, so each `gh` call they make acts with the Lead token. A `git` call does too only where `origin` is an https URL and git asks `gh` for the login. A merge the Lead starts can wait in `MERGING`, and the tick from the timer ends it with your login. Without `lead_token_file`, the Lead starts as before.

The Lead merges, marks drafts ready, updates branches, pushes, replies, files tickets and reads alerts, so pick GitHub permissions for what it may do. Each was tried with the Lead token in a spare repo on 2026-12-21:

| Action | Permission to pick | Tried |
| --- | --- | --- |
| Read PRs, commit statuses, checks and Actions runs | Metadata, Commit statuses, Actions and Checks, all read | Works |
| Read code scanning and secret scanning alerts | Code scanning and Secret scanning alerts, read | Works with both set to read-only. Secret scanning read fine. Code scanning gave 404 "no analysis found", which means no scan has run on the repo |
| Read Dependabot alerts | Dependabot alerts, read | Not tried, as alerts were off on the repo |
| Push, open a PR, reply, review, update a branch | Contents and Pull requests write | Push, new PR, reply and branch update work |
| Mark a draft ready | Pull requests write | Works |
| Merge past a branch rule | Administration may be needed | The rule blocks a plain merge. `gh pr merge --admin` merged with no Administration permission, as the owner is an admin and the rule leaves admins out |
| Rerun failed checks | Actions write | Works |
| File and label tickets on GitHub | Issues write | Works |
| Push under `.github/workflows` | Workflows | Works |

`workshop doctor` checks that the Lead token reads each repo, that git pushes with it and that a push dry run is allowed. It warns 14 days before the token expires, where `origin` is an SSH URL and where others can read its file. It names the actions it leaves unchecked: a merge, a mark ready, a branch update, a rerun, a filed ticket, a push under `.github/workflows`, a new PR, a reply, a review, and reads of issues, check runs and alerts. It writes nothing to a repo with the token. A doctor run from the Lead uses the Lead token, and says so. The token is in the environment of the Lead, so a typed `env` there puts it in the transcript. A Lead that goes looking in `~/.config/workshop` finds your login, as this is not a sandbox.

An agent's push uses the token only where `origin` is an https URL and git asks `gh` for the login (`gh auth setup-git`). Protect each base branch with a ruleset that requires a pull request and blocks force pushes, with nobody allowed to bypass it, as the token acts as you. Require no approvals if you work alone, as you can't approve your own PR. It stops your own direct pushes to that branch too.

`workshop doctor` checks that the token reads each repo and can push to it, that git pushes with it, and that GitHub refuses it a new label, PR or deploy key. Any token can open an issue on a public repo, so a label stands in for Issues write. For the read-only token it checks that it reads each repo, that git pushes with it, and that GitHub itself refuses it a push, a label and a pull request. Only a refusal from GitHub counts. Where `origin` is an SSH URL the push check proves nothing, and the doctor warns that a read-only agent's push uses your SSH key. Its launch check starts a read-only step's agent, and `--probe` a builder's, and each fails where it holds the token of the other kind. It warns 14 days before the token expires, where a base branch isn't protected, and where others can read the file. Classic branch protection counts only if it requires a pull request, blocks force pushes and applies to admins. A ruleset's bypass actors aren't checked.

The limits:

- It stops an agent acting as you by accident, or on an injected instruction that uses the token it has. It doesn't stop a script that goes looking for your login on disk. Only a separate user or a sandbox would.
- Write access to contents is more than pushing. The token can merge a PR that branch protection lets it merge, and can create or delete branches, tags and releases.
- The repo's `qa` command, and git hooks in workshop's own commits, still run with your login, so code an agent writes isn't covered there.
- A fine-grained token covers one owner, so `doctor` fails, by name, for repos under another owner.
- Agents already running keep your login until they're restarted.
- Claude Code didn't reread the settings file of a running agent in a trial, so workshop starts a new agent when the kind changes, and the doctor's launch shows what a start holds.
- A command the agent in self-review runs through `workshop ci` gets that step's token, so one that needs write access to contents fails with the read-only token.
- A talk opened in your main checkout gets the read-only token by flag alone, and workshop writes nothing to those settings. After a herdr restart it holds your own login.
- The token is in the local settings of each run's worktree until the worktree goes, the read-only one where both keys are set. Any Claude session there reads it, yours too, also in a worktree you already had that a run used. Your `gh` writes and `hunk-pr-push` fail there. `prefix+shift+u` still works.
- A repo that tracks `.claude/settings.local.json`, or whose `.gitignore` lets it back in, stops the run, as the token would be committed.
- The token can't push a change under `.github/workflows`. Don't grant it Workflows: the agent leaves the refused push, and workshop's push carries the change with your login. It can then run on the draft PR with the repo's Actions token and secrets, so look at what the handover lists under `Sets rules`.

**Connectors and MCP servers.** Agents start with none, so Claude may warn that they're blocked by policy. A `fresh` step that needs some names them, by URL for a claude.ai connector (`claude mcp list` shows it) or by name: `mcp = ["https://mcp.atlassian.com/v2/mcp"]`. So can the step that starts the run's own agent, such as `tasks`. That agent keeps them for the later steps it runs and for your self-review. It gets all of that server's tools, writes included. Such a step has a weaker guard, as it can widen its own list. A resumed agent loses them.

A step that names no server also starts with `--strict-mcp-config`, so Claude Code doesn't read the connectors you set up elsewhere before the allowlist turns them away.

## Limits

One quiet line at the bottom, under the keys and the same on every tab, shows the 5h and 7d limits, with the time to each reset in brackets, then CPU and RAM, how old the list is, and `held` when new work waits. A red or amber number means it needs a look. The limits are coloured by whether you'd last until the reset at an even pace, not by how much is used, so 50% used with 15 minutes left stays quiet. Amber is more than 10 points ahead of that pace, and red more than 25, or the limit reached. Ram counts what's available, which includes cache that can be reclaimed.

The Usage tab shows how that went. It leads with charts: the 5h limit used and spend over the last 24 hours, hour by hour on one time axis, then spend day by day for the last 7 days. An empty column means nothing was recorded. Below are totals for the day, week and month, with peak CPU, RAM and agents, so you can see whether WSL needs more and what uses your limits. `workshop sample` adds a reading every 5 minutes from its own timer, which is on from install and costs no tokens. Samples last 30 days, in `~/.local/state/workshop/usage.jsonl`.

`[throttle]` paces work against Claude's limits, using `~/.local/state/claude-usage.json`. Your hours are local time, by default weekdays from 08:00 to 18:00, set by `work_days` and `work_hours`. Where they differ by day, a `[throttle.hours]` table such as `sat = [8, 23]` replaces both, and a day not listed has none. In your hours it keeps part of the 5h window for your own use: no new tickets at 80%, no new agent steps at 90%. At every hour that 90%, `pause_steps_at`, is a ceiling for both. A 5h window that reaches into your hours, even for part of its length, also keeps `reserve`, 10%, from its start to its reset. Otherwise, out of your hours, the 5h window goes by its burn rate, its rise over the last 30 minutes of usage samples. No new tickets start if at that rate it would reach `pause_new_at` before its reset, and no new agent steps if it would reach `pause_steps_at`. With less than 10 minutes of samples there's no rate. The week always has to last to its reset: no new tickets 5 points ahead of an even pace, no new agent steps 15 points ahead, which clears as time passes. A hold is a break, never a cheaper model. Model choices are yours to tune, from `workshop stats`. The status line saves it, and each tick and board refresh updates it from `claude -p /usage`, which costs no tokens and includes use outside herdr. See `config.example.toml`. Running steps always finish. `/usage` prints text for people, so if it can't be read the saved figures stay. Without the file, or with an old one, tickets run one at a time.

An agent step the 5h or weekly limit cuts off before its report doesn't park. The run shows why it's held, waits for the reset it names, which for the weekly limit can be days off, then tells the same agent to carry on, once. The wait doesn't count against the step's time limit, and typing in the agent's pane ends it. The cut-off is read from Claude Code's refusal record in the agent's transcript, or from its own "Usage limit reached" notice there when it wrote no refusal, never from the screen, the status line or what the agent says. A second cut-off of the step parks it. Talks with you aren't touched.
