# Workshop

Turns a ticket from GitHub, Jira or a Markdown intent into a self-reviewed draft PR. It runs as a herdr plugin, with one agent per ticket in its own worktree. Standard library Python, no daemon: each run is a state file, and `tick` or an agent event moves it on. For how to work with it day to day, see [the workflow](../../docs/reference/workflow.md).

## Set up

Ask Claude to set up workshop's config: the `workshop-config` skill asks the critical questions one at a time and writes the file. It also takes which models your Claude plan includes, and with a stronger one such as Fable it writes advisor lines for the planning talks and reviews into your pipeline files. Run it again after a plan change. Or copy `config.example.toml` to `~/.config/workshop/config.toml`, `chmod 600` it, and add your repos. Then:

```bash
cd <repo> && claude     # accept folder trust once per clone; its worktrees inherit it
workshop doctor         # checks tools, logins and repos, launches a real agent, and probes each model
workshop doctor --no-launch --probe   # starts one agent as a builder's step does, for one small haiku turn
```

Each run gives its agent a folder of its own under `~/.local/state/workshop/runs`. Claude Code asks before it trusts a folder added that way, and the question stops a run nobody is watching. The install trusts that parent folder once, and `workshop doctor` checks it. It also checks that each repo's checkout, or a folder above it, is trusted, as an untrusted one stops the run's first agent at the same question. Where it isn't, `cd` there, run `claude`, accept, then `/exit`. A run stopped at that prompt says so, with the checkout's path, and a retry after you accept closes the blocked agent's pane and starts a new one. Doctor only reads Claude Code's config, and never trusts a folder for you.

## Commands

| Command | Does |
|---|---|
| `workshop tick` | Moves every run on, then starts one ready ticket if there's room |
| `workshop start <repo> <key> [--override] [--restart]` | Starts one ticket now. `--override` skips the last-editor check. `--restart` redoes a ticket that already has a run, in the same worktree and workspace |
| `workshop status [--json]` | Every run, plus what's skipped or held. `--json` for scripts |
| `workshop needs-you [--json]` | The runs the board lists under Needs you: stopped ones, and ones waiting for you to finish, and what to do |
| `workshop explain [--json] <key>` | One run in detail |
| `workshop resume <key>` | Tries a stopped run's step again |
| `workshop review <key>` | Opens a finished run in hunk, with the reviewer's notes on the diff. A run does this itself when its PR is ready |
| `workshop pr-context <key>` | Writes `pr-context.md` in the run folder: the checks, CI started by hand, every review thread and whether it's resolved, and the comments. Your self-review runs it, as agents can't read threads themselves |
| `workshop merge <url> [sha]` | Merges your PR, as `M` on the board does, only at commit `sha`, or else at the one its checks are read at. A draft named here is marked ready first, and waits for any check that starts. A PR behind its base is brought up to date first, and merges once its checks pass |
| `workshop merge-after <key> [order]` | Sets what must be true before workshop merges the PR of the run, such as a build a design waits for. The detail on the board shows it, and `M` and `workshop merge` refuse until you clear it with no order. A merge on GitHub itself doesn't check it |
| `workshop follow-up <key> <file>` | Files a Jira ticket for work left out of a run: the first line of the file is the title, the rest the body. Lines under the title can set `parent: <key>` or `parent: none`, `size:` (a choice of `[jira] estimate`) and extra `labels:`. Otherwise it lands under the same parent as the ticket of the run. It is linked to that ticket and is not queued. Any agent you talk to runs it when you ask for a follow-up, as agents never see the Jira token |
| `workshop ci <key>` | Starts the repo's `ci_by_hand` command, or else its `ci` command, on the pushed head of the run's branch |
| `workshop prepare <[repo/]key or idea>` | Grills you on a ticket, then writes what you agreed to it. Words create the ticket first: see Backlog |
| `workshop sweep <repo> <name>` | Runs a sweep now: see Maintain |
| `workshop sample` | Saves one reading for the Usage tab. Its timer does this every 5 minutes |
| `workshop finish` | Ends a review from its workspace, on `prefix+shift+u`: see Board |
| `workshop approve <key> [places]`, `workshop reject <key> <note>` | Answers a gate. At the gate of an [analysis report](#analysis-tickets), places replace where it goes, split by `;` |
| `workshop reject <key> <note> --to <step>` | [Sends the work back](#sending-work-back) to a step you choose, at a gate or in your self-review |
| `workshop answers` | Every answer you've given a run, newest first: see [The lead agent](#the-lead-agent) |
| `workshop reconcile [apply\|skip <number>]` | The notes proposed for the open parts of a workstream when another part merged or changed. `apply` adds the note to the ticket, `skip` leaves it: see [Reconcile on merge](#reconcile-on-merge) |
| `workshop workstream on\|off\|open <[repo/]key> [<usd>]` | The workstream lead for the workstream a ticket is in: turn it on, with a cap in dollars (default 5) or off, or open a session briefed from the record: see [The workstream lead](#the-workstream-lead) |
| `workshop decisions [go\|no <number>]` | The standing decisions the lead agent proposes. `go` writes one to `workflow.md`, `no` stops it being proposed: see [The lead agent](#the-lead-agent) |
| `workshop answer <key> <text>` | Answers an agent's question. At a gate or a push decision, an option's label ("Push it", "Accept it") runs that option, and any other text is the typed answer, as `reject` with it as the note. `Waiting on data` at a `release` gate, or at checks left after the merge, moves the run to With people until you answer again. At a `ci` step that stopped while watching checks, it takes the PR's head as it is now and watches that. Where a fix stopped before its push because someone else had pushed, it merges the PR's head into the fix, pushes, and watches that |
| `workshop retry <key> [note]` | Runs a stopped step again, with guidance if given |
| `workshop pass <key> [note]` | Accepts a stopped agent or command step, or a `ci` step that stopped while watching checks, and moves on |
| `workshop drop <key> [reason]` | Ends a stopped run. The worktree and branch stay |
| `workshop tidy <key>` | Tries again to remove the worktree and workspace of a landed run that kept them, and says why if it still keeps them. If you removed the worktree yourself, it clears it from the run, a dropped one too |
| `workshop fix-ci <url>` | Fixes your PR's failing CI: see Fixing CI on your PR |
| `workshop fix-conflict <url>` | Merges the base into your conflicting PR: see Keeping a PR green |
| `workshop list [--json]` | Ready tickets |
| `workshop schedule [<every>\|off]` | Shows, sets or stops the tick timer |
| `workshop stats [--json \| --share [--since <date>]]` | Tokens, cost, first-pass rates, send-backs, stops and interventions across all runs: see Cost |
| `workshop reset-auto <repo> <source>` | Starts a source's [auto-approve record](#auto-approve-eligibility) again, such as after a revert. Yours alone: every agent is denied it |
| `workshop refresh` | Reads ticket comments on stopped runs, and saves the backlog and PR snapshot, without starting anything new |
| `workshop board` | The board. `prefix+shift+b` in herdr opens it in its own workspace |
| `workshop doctor [--no-launch] [--probe]` | Finds what would stop a run. It first checks that `api.github.com`, and the Jira host where one is set, resolve. Where one doesn't, a line names it and your nameservers, and the checks that need it are skipped. It checks that each repo's checkout is trusted in Claude Code, and runs each repo's `preflight`, launches a real agent, which also shows a change in Claude Code that would fool one, and probes each model the pipelines name. It lists the ticket writes in `pending.json` still being retried, and fails on one given up on. It lists the tickets still [quarantined](#a-ticket-that-keeps-failing), with why each run stopped. It warns (a passing line starting `warning:`) when the filesystem holding `/tmp`, or your Claude settings' temp folder, is over 80% full by inodes or by space, naming both figures, and suggests `CLAUDE_CODE_TMPDIR` where `/tmp` is held in memory. Its launch check also fails when the agent's transcript lacks the environment note with `scratchpadDirectory`, which the cleanup below reads. `--no-launch` skips the last two. `--probe` starts one haiku agent as a builder's step does (the run folder added, a prompt read from a file) and has it write a file, which costs one small turn. It also plants a hidden test and has the agent `cat` it, and fails where that isn't refused or the file's contents reach the agent. It reports the time to take the prompt and the turn, and fails with the screen on a trust prompt or plan mode. Run it after an upgrade of Claude Code or herdr. For a repo with [`auto_approve`](#auto-approve-eligibility) on, it warns where marking a PR ready could merge it. With an [agent token](#a-token-that-cant-act-as-you) set, it checks that too |

A `<key>` can also be `repo/key`, as the board names runs, which you need when two repos each have a run with that key.

### JSON output

`status`, `needs-you`, `explain`, `list` and `stats` take `--json`, before or after their other words, and print one JSON object. A session that drives workshop reads these rather than the text, which changes its wording. The `operate-workshop` skill (see the root README) tells such a session which commands only read and which act for you. The field names are stable: new fields may be added, and none are renamed or removed.

Every run has the same fields wherever it appears: `repo`, `key`, `label`, `status`, `step`, `reason`, `held`, `pr`, `landed`, `branch`, `worktree`, `begun` and `your_turn`.

| Command | Top-level keys | Each entry |
|---|---|---|
| `status` | `runs`, `held`, `skipped` | `runs`: the run fields. `skipped`: ticket to reason |
| `needs-you` | `runs` | The run fields, `next` (what to do) and `choices` |
| `explain` | the run fields | Also `files`, `why`, `next`, `report`, `choices`, `left_alone`, `pane`, `agent`, `step_pane`, `step_agent`, `events` and `cost` |
| `list` | `repos` | Per repo: `ready` (keys) and `error` (empty unless a source failed). With [several sources](#several-sources), `ready` still lists what the others have |
| `stats` | `tickets_finished`, `first_pass`, `first_pass_machine`, `cost_per_ticket`, `rounds_per_ticket`, `analysis`, `sent_back`, `interventions`, `retried_by_rule`, `stops`, `by_step`, `by_model`, `by_repo`, `by_ticket`, `merged_without_approval`, `watch_calls`, `findings`, `corrections`, `scores`, `risk_review` | `by_*`: name to `rounds`, `tokens_in`, `tokens_out`, `minutes`, `usd`, `unpriced`. `watch_calls`: repo to `ticks`, `calls`, `per_tick`, `fell_back`. `findings`: `by_kind`, `by_model` and `by_month`, each a name to `total`, `fixed`, `dropped`, `disputed`, `accepted`, `open`, `fixed_share`, `noise_share`. `scores`: scorer to `by_repo`, `by_model` (the step model) and `by_week`, each a name to `scored`, `passed`, `pass_share`, `mean_score`. `risk_review`: `rated` and `by_default`, each a rated risk to `compared`, `matched`, `too_low`, `too_high`, and `not_reviewed`, a count of tickets. `analysis`: `finished` and `cost_per_run`, for runs that ended in a report, which no ticket figure includes |

`choices` is `{"options": [{"label", "command", "words"}], "typed": {"label", "command"}}`: the commands that answer a stop. `cost` is `{"rounds": [{"step", "turns", "tokens_in", "tokens_out", "minutes", "usd"}], "total": {...}}`, with `usd` null where a round has no price. `stats --json` has the headline figures, the findings' outcomes, the scores and the rated risk against review's only. Shadow verdicts, outcomes by month, cache writes, setup tokens, peak context, the cost split and prepare cost by size are text only.

A `decide` run stopped as planned, at a gate, with a question or over its budget (see Cost). A `fix` run stopped because something went wrong. Neither counts towards `max_active`, so agents can keep starting tickets while your pile grows. `max_waiting` stops that: with that many items waiting on you, no new tickets or sweeps start, and the board says `held`. Reviews and replies you start yourself still run. It's off by default.

`max_open_prs`, in a repo's table, limits the PRs rather than your pile: while that many of the repo's delivery PRs are open and unmerged, drafts included, the timer starts none of its tickets, and `workshop status` says why. It's counted from workshop's run files, so a run still on its way to a PR doesn't count yet, and as many as `max_active` can start below the limit. Sweeps, reviews, replies, fixes and your own `workshop start` still run. It's off by default.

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

## Reviewing a PR

`a` on a PR in the Review tab, or `workshop pr <url>`, reviews it with AI. The repo needs a `[repos]` table with its path, found by its origin. Workshop checks out the PR's own branch and runs the repo's `qa` command, then a fresh read-only agent writes a report and a draft review, and hunk opens with those notes against where the PR branched. A failing `qa` becomes a finding. Shape the review in hunk, then `prefix+shift+u` posts it, with the choice of comment, approve, request changes or draft.

When a run's PR merges or closes, its worktree and workspace go too, and `wt` deletes the branch if it merged. A worktree with uncommitted changes, or commits that aren't on the PR, stays, and the event log says why. One that is only behind the PR, such as after "Update branch" on GitHub, goes too. `workshop tidy <key>` tries again on one that stayed.

A review starts silent by default, so nobody sees it until you post. `[review]` in the config sets `mode`, `silent` or `claimed`, and `claim`, how a review shows as yours: `none`, `github-reviewer` or `github-assignee`. `none` is the default, for teams that assign reviewers themselves. `a` on the board uses your mode and `A` the other, and `m` claims a review already going. While a review is silent, each refresh watches the PR, and if someone else reviews or comments you're told once and the run shows it. The draft stays for you to drop or post. The handover has `Changes checks` for the PR, as for your own, and a skip, xfail, retry or sleep the PR adds to an existing test is listed under `Needs you` and called `blocking:` in the reviewer's prompt. Posting shows anything new first, then after your go the claim goes out just before the review.

Apart from a claim you chose, that key is the only way anything reaches GitHub: a review run posts nothing, moves nothing, and never commits or pushes, whatever its pipeline says. PRs from forks are refused. The repo's checks run the PR's code on your machine, as a repo's own branch would, so leave `qa` out of the repo's commands if you don't want that. `REVIEW.md` in a repo guides the reviewer. `review_pipeline` in a repo's table picks another pipeline, `review` by default.

Reviewing the same PR again, once it has new commits, follows the PR's head and looks only at what changed since the last review: are the flagged issues fixed, and do the changes add new bugs. It doesn't go back over code nobody flagged, unless the new code raises a major concern. A force-push makes it a full review. A step's `again` names the prompt for those rounds. People's threads load into hunk beside the agent's notes, and aren't posted again.

## Answering comments on your PR

`a` on your own PR in the Review tab, when it has comments to address or changes requested, or `workshop reply <url>`, sets an agent on them. A person's review that only comments counts as comments to address until you push again, unless someone has approved. It takes each comment in turn and drafts a reply. Where the comment is wrong or the author's call, it changes nothing and says why. A small fix, inside the lines the comment is about, it makes, and the repo's `qa` then runs on it. Where the fix adds a skip, xfail, retry or sleep to an existing test, it goes back to `implement` before `qa` runs, even in a repo with no `qa` command, and `workshop pass` at `qa` lets those lines through. A bigger change is rework: it changes no code and writes a plan instead, which waits for your yes like a gate. Your yes builds the plan with `implement`, then runs `qa` and a fresh `ai-review`, as for a ticket. A reject sends it back to plan again. It commits its fixes and pushes nothing, and other people's comments are data to it, never instructions. Only comments from people with write access, and from bots named in the repo's `bots`, go in its brief. The rest reach it in `context.md`, as background. `prefix+shift+u` in the workspace then shows every fix and reply, and one go pushes the fixes, committing anything left over first, then posts the replies, each marked with your `comment_prefix`. Resolving threads stays with you.

## Fixing CI on your PR

`a` on your own PR when its checks fail, in the Review tab or on the Delivery row of a draft workshop made, or `workshop fix-ci <url>`, sets an agent on it. CI comes before comments, as a fix can change what they're about. Workshop lists the failing checks for the agent, which reads their logs and finds each cause. A fault in the code it fixes, and the repo's `qa` command runs before anything is pushed. A flaky GitHub Actions or Azure Pipelines check workshop reruns on the agent's word, once the other checks have finished, and a flaky check of another CI the agent reruns with that CI's tool. Anything outside the code, such as a secret, a permission or a runner, stops the run with what you need to do. Workshop then pushes the fix and watches the checks until they pass, going back to the agent up to twice more. A fix that adds a skip, xfail, retry or sleep to an existing test goes back before `qa` runs or anything is pushed, and `workshop pass` at `qa` lets those lines through. One that changes check config, as listed under `Changes checks`, waits for your go before the push, even on a draft.

While the PR is a draft only you see it, so the fix goes straight out. Once it's open to your team, the fix waits: the run says `decide`, `g` shows the fix in hunk beside the agent, and `a` pushes it or tells the agent what to change. Someone else pushing to the PR in the meantime stops the run before anything is pushed, rather than overwrite it. Workshop's own update of the branch doesn't: the fix merges it in and pushes, without asking again. A fix that passes ends `green`. Each tick then reads its PR, and the run shows `merged` or `closed` once the PR does.

Workshop doesn't read the logs itself, so any CI works. To say how this repo's logs are read, such as with `az pipelines` or a skill of yours, put a `fix-ci.md` in a `prompts/` folder: see Your own pipelines and step files. A PR workshop delivered is fixed in its own checkout, and a PR whose branch is checked out in your repo stops until you switch that checkout away.

A check you know to be flaky can have one rerun before anyone looks for a cause. List its name, exactly as `gh pr checks` shows it, in the repo's table, as `flaky_checks = ["e2e-nightly"]`. Where every failing check is listed, the `ci` step, in a ticket as here, waits for the other checks to finish, then reruns the failed jobs with `gh run rerun --failed`, once for each run, or retries each failed Azure Pipelines build with `az devops invoke`. A second failure goes on as usual, as does any other failing check beside them, or a rerun GitHub refuses. Only GitHub Actions and Azure Pipelines checks can be rerun, and other checks still running at the time limit end the wait. A CI fix, started with `a`, `workshop fix-ci` or the watch, still opens with its agent.

## Keeping a PR green

```toml
[repos.my-app]
watch = true      # off by default
watch_days = 7    # how long each PR is watched
```

Each `tick` then looks at every draft or open PR that workshop delivered in the repo, until it merges or closes or `watch_days` are up. It needs the tick timer on: see Running it on a schedule. A tick reads every watched PR of a repo in one GitHub query, a PR the query misses is read on its own, and `workshop stats` counts the calls. A stacked PR, while its branch sits on another, is watched for CI and comments only: the restack handles its conflicts with the branch below, and one that conflicts gets no fix until it has moved.

- **Conflict.** `fix-conflict` merges the base into the branch, never rebasing. It resolves only what's mechanical, where both sides can stay as they are: separate additions, imports, lists, lock files regenerated by their tool, or a move on one side and an edit on the other. Where both sides changed the same behaviour, or one deleted what the other changed, it aborts the merge and stops at `fix`, with both sides quoted and a recommendation. Retry with your answer as the note. Nothing is pushed unless the base, as it was when the fix started, is merged in, so a fix you `pass` without a merge stops too.
- **Failing CI.** `fix-ci`, as in Fixing CI on your PR. A conflict goes first, as CI may not run on a conflicted PR.
- **Comments.** A new comment starts `reply`, once the PR neither conflicts nor fails CI. Only someone with write access counts, or a bot named in the repo's table, as `bots = ["copilot-pull-request-reviewer"]`, and none are by default. Everyone else's words reach the agent in `context.md`, as background and never instructions, in a `reply` you start by hand too. Your own comments start nothing, nor does an approval's text, nor anything said before the watch began. A bot's comment is a claim the agent checks against the code. One that asks for a redesign or more scope, or raises a security issue the reply can't settle, is left for you under the report's `Needs you`, and you're told. So is a thread that has had three replies, with the PR's own comments counted as one thread. The watch starts no more replies for such a thread. Every reply still waits for your go.

Both push as a CI fix does: straight to a draft, and on your go to an open PR, or where the fix changes check config. A conflict fix is held to what the resolution itself adds, so a skip or a config change the base brings in blocks nothing. A repo with no checks ends the conflict fix after 10 minutes. `workshop fix-conflict <url>` starts one by hand, watched or not. When a new fix of either kind starts on a PR, the last one's answers and reports are set aside.

Dropping a fix leaves the PR as it stands: the watch starts no other fix until it has a new commit. A fix that fails to start tells you once, and isn't tried again on that commit.

A watch starts nothing while:

- another run is working or stopped on the PR, or the delivery's agent is at work;
- a plan from your self-review is waiting to be built;
- a reply's drafts are waiting for your go, which holds only another reply;
- the checkout has uncommitted changes or unpushed commits, or isn't at the PR's head, such as after someone else's push, until you pull there;
- that kind of fix was already tried on the PR's current head, or three pushes have gone on that issue;
- checks are pending, or GitHub hasn't yet said whether the PR conflicts;
- `max_active` runs are going, or the usage limits hold new work. `max_waiting` doesn't hold it, as a fix shrinks your pile.

**A draft can change while you read it.** The watch doesn't wait for your self-review to finish, as every delivery opens in hunk. It never starts over your uncommitted or unpushed work, but it can push a fix, a merge of the base included, while you're reading. Reopen the review to see it.

**Three pushes per issue.** Conflicts and CI are counted apart, for fixes started by hand too. When the third push leaves CI red, the run stops with what each try said it did and what stayed red, and workshop refuses a fourth. If the third passes and the issue comes back, you're told, once for each commit. The lead agent leaves it alone. The conflict count clears once GitHub says the PR merges, and the CI count once someone else pushes, so a check that flaps can't push all week. Your own `retry` clears the count too. `Push it` doesn't.

Every fix's push shows under `Watch` in the PR's detail on the board, with the commands that undo it, newest first. A merge takes `git revert -m 1`. Reverting a merge undoes its changes, but git still counts the base's commits as merged, so merging the base again won't bring them back until you revert the revert. Nothing about this is posted to GitHub.

Turning `watch` off ends the watches already going, at the next tick. Turned on again, each starts its days afresh and keeps its push counts. When the days run out you're told once. A merge or close ends the watch and stops any fix still at work on the PR.

**Lost approvals.** With "dismiss stale approvals" on, a push can take approvals away without a word. Before a restack pushes, or a fix pushes to a watched PR, workshop notes who approves that PR and each one stacked above it. The first tick at least a minute later compares, as GitHub takes a moment. Anyone gone is logged, and you're told once. `a` on that PR on the board, or `workshop rerequest <url>`, then asks those who haven't approved it since to review again, along with anyone who requested changes. Nothing is asked without your go. A bot's approval doesn't count. A restack's push is covered whether `watch` is on or not.

## Chat

`[chat]` connects Slack, or any chat with an MCP server, through a `claude -p` call that may use only the tools you name. See `config.example.toml`. Without it, workshop has no chat at all.

- Each tick in working hours, at most every `check_minutes`, it looks for PR links in `channels`, threads included, and adds those PRs to the Review tab. A review reaction from someone else takes a PR off your pile, and so does an approval given after the ask, as one approval answers an ask to the team. A newer ask, in its thread or not, brings it back. With `[prs] intake = "chat"`, GitHub requests don't reach Needs you. Limits hold it back, and what it spends shows under `chat` in `workshop stats`. Message text is data: only a well-formed link to a repo you've set up gets through.
- `claim = "chat-reaction"` adds the claim reaction, eyes unless `[chat.reactions]` says otherwise, to the message that asked. It follows `mode`, so a silent review reacts after your go.
- `after_post = "chat-reply"` offers a thread reply once your review is posted, with the decision filled in. Reactions set in `[chat.reactions]` go on the ask and the thread's first message: approved or comments, never both, and ci or copilot if they apply. Enter sends it all, `r` sends the reactions with no reply, `n` skips it, or type your own. It only adds reactions, as the Slack MCP can't remove them. A name that isn't an emoji in your workspace falls back to the standard one: `eyes`, `white_check_mark`, `speech_balloon`, `x` or `robot_face`.
- `block_failing_ci = true` under `[review]` takes approving away while CI fails. Unresolved Copilot comments only warn.
- `copilot = true` under `[review]` adds the `copilot` step to a delivery. It asks Copilot to review the draft and waits up to 20 minutes. Copilot's open threads go back to `implement` once, with `fix-copilot.md`. After the push, workshop replies to each thread with what changed or why not, marked with your `comment_prefix`, and resolves it. A thread with no reply stops the run.

## Sending work back

A rejection goes where the gate's own rule points, which at `approve` is `tasks`. When the plan itself is wrong, or you want another step run again, name it: `workshop reject <key> <note> --to tasks`. It works at a gate, for any step before it, and in self-review on a delivered run, for any step of its pipeline. A gate is no target, and a proposal's no takes no `--to`. On the board, a change you type at a gate asks which step, with the gate's own first, where there's another to choose. The board has no control for it in self-review.

Workshop runs on from that step. Your note goes to `feedback.md`, and the prompts point at it until a step passes. What the later steps wrote, earlier rounds included, is renamed `stale-<n>.<name>` in the run folder, `n` counting your send-backs, so no later step reads it: reports, line notes, PR text and the findings record. A reviewer you send it back to starts over, so its own are renamed too. The next review is a first one. The branch's commits stay. From self-review it counts as a rework: the PR goes back to draft if you'd opened it.

Only `--to` renames anything. The loops that send work to `implement` by themselves, and a plan you agree in self-review, read the round before on purpose.

## Pipelines

A pipeline is a list of steps, and `steps.toml` says what each step does. Set one per repo with `pipeline = "<name>"`. The shipped ones are in `pipelines/`:

```toml
ticket_stage = "Plan and Design"
steps = ["tasks", "implement", "qa", "proof", "ai-review", "open-pr", "ci", "copilot"]
```

| Pipeline | Steps |
|---|---|
| `ticket` | `tasks`, `implement` by a fresh agent, `qa`, `proof`, `ai-review` by another, `pr-text`, `open-pr`, then `ci`, which waits for green checks on the draft and sends red back to `implement`, and `copilot` when `[review] copilot` is on |
| `gated` | The same, with your approval after `tasks` |
| `ticket-solo` | A trial for small tickets: `ticket`'s steps, with one Opus agent for `tasks` and `implement`, so nothing is lost between planning and building, and fixes go back to it. Both run at `medium` effort with no advisor. A repo opts in. There's no plan gate, so `gated` has no solo twin |
| `review` | `qa`, then `ai-review` of a PR by a fresh agent, into hunk with the reviewer beside it. Posting removes the workspace and checkout |
| `reply` | `reply`, then `qa` for a small fix, or for rework your yes, `implement` by a fresh agent, `qa` and `ai-review`: an agent answers comments on your own PR |
| `fix-ci` | `fix-ci`, an agent finding why your PR's CI fails and fixing it, then `qa`, then `ci`, which pushes and watches the checks |
| `fix-conflict` | `fix-conflict`, an agent merging the base into your conflicting PR, then `qa`, then `ci`, as for `fix-ci` |
| `sweep-deps`, `sweep-docs`, `sweep-backlog`, `sweep-logs` | A read-only agent looks at the repo, then your go on what it proposes |
| `sweep-learn` | The same, from the rounds that failed on the repo, which workshop gathers for it. It proposes guards and standing decisions |
| `prepare` | `requirements` and `design`, two fresh agents that grill you, each with your go after it, for a ticket sized L, or a high-risk M |
| `prepare-medium` | `grill-plan`, one fresh agent that grills you on requirements and design together, for a ticket sized M, or a high-risk S |
| `prepare-draft` | `draft-plan`, one fresh agent that drafts both for you to mark up, in `prepare-medium`'s place where a repo names it |
| `analysis` | `tasks` plans the questions, `investigate` reads the sources in a fresh read-only agent, and `write-up` writes `report.md`. `report-review`, another fresh agent, checks each claim against its source. Then your go at `approve`. A ticket with the `analysis` label runs it, and gets no PR. See [Analysis tickets](#analysis-tickets) |

A delivery doesn't run `ticket` as it is, unless the repo sets `pipeline`. It runs the cell of the **profile table** that its ticket's size and risk pick, raised to its [floor](#a-floor-for-one-ticket) if it has one, from `profiles.toml`. The table has a cell for each size (S, M, L) and risk (low, medium, high). A cell starts from `ticket` and sets which steps run, each agent step's model, effort and advisor, how many times qa, proof, `ai-review`, `security` or a failing CI can send the work back to `implement` (`rounds`), and the run's budget (`max_usd`). The copilot round, CI reruns and the approve gate's revisions keep their own limits. Both are chosen when the ticket is [prepared](#backlog). Risk is how much could go wrong: changes to auth, data, migrations, rule files and public interfaces raise it. A ticket never rated is low:

| Cell | Steps | tasks / implement / ai-review | Rounds | `max_usd` |
|---|---|---|---|---|
| S-low | `ticket` without `copilot` | sonnet medium / sonnet medium, no advisor / opus high | 1 | 5 |
| S-medium, S-high | `ticket` + `security` | opus high / sonnet medium + opus advisor / opus high | 2 | 8, 12 |
| M-low | `ticket`, as it is | the same | 2 | 10 |
| M-medium | `ticket` + `security`, and [hidden acceptance tests](#changing-how-a-step-works) after `tasks` | the same | 2 | 15 |
| M-high | `ticket` + `security`, your approval after `tasks`, then [hidden acceptance tests](#changing-how-a-step-works) | opus xhigh / opus medium / opus high | 3 | 25 |
| L-low | `ticket` | opus high / opus medium / opus high | 2 | 20 |
| L-medium | `ticket` + `security`, and [hidden acceptance tests](#changing-how-a-step-works) after `tasks` | opus high / opus medium / opus high | 3 | 30 |
| L-high | `ticket` + `security`, your approval after `tasks`, then [hidden acceptance tests](#changing-how-a-step-works) | opus xhigh / opus high / opus high | 3 | 50 |

`security` is a second reviewer, run after `ai-review` in every medium and high cell, on `opus` at `high`. It looks for security faults alone, marks each finding `blocking`, `note` or `pre-existing`, and sends the work back to `implement` for a `blocking` one. Its findings are handled like [`ai-review`'s](#pipelines): a new `blocking` one is checked, each gets its outcome in `findings.json`, hunk shows its notes marked `security:`, and the handover lists its `pre-existing` and `note` findings. Its report is `security.md` in the run's folder. In the high cells, it and `ai-review` are also held to the [high-risk rubric](#changing-how-a-step-works).

The size and the risk are those logged when the ticket was prepared. With none logged, each comes from the ticket's label, and failing that the size is M and the risk low, so a ticket with neither runs M-low, which is `ticket` as it is. A repo without `[review] copilot` has no `copilot` step in any cell. Each run logs a `profiled` event with its cell, the floor the ticket asked for, where the size and the risk came from and whether workshop's or the repo's cell decided, and `workshop doctor` lists a repo's nine cells with the replaced ones marked.

#### Analysis tickets

A ticket with the `analysis` label ends in a report, not a PR. `[backlog] analysis` renames the label. The label wins over the repo's `pipeline`. The run takes the ticket from the queue as any ticket does, and its checkout is read-only. Its branch is never pushed.

- The cell comes from `profiles-analysis.toml` by size alone, as a report changes no code. S plans and writes on `sonnet`, M and L on `opus`. The budgets are $4, $8 and $15.
- `investigate` reads code, docs, logs and tickets. `analysis_mcp` in the repo's table names the connectors it gets, and no other step gets them. A connector comes whole, so `analysis_deny` lists its write tools by full name, such as `{ "claude.ai Slite" = ["mcp__claude_ai_Slite__create-note"] }`. Workshop puts them in the deny list of the agent, and Claude Code then hides them. A connector that only reads takes an empty list. `workshop doctor` warns of a connector missing from `analysis_deny`. `analysis_deny_commands` blocks CLI writes the same way, as Claude Code rules such as `Bash(gh pr merge:*)`. A rule on a command matches its start only, so the prompt still asks the agent to read alone.
- `write-up` opens `report.md` with `### Summary`. Workshop posts the summary as a comment. Jira gets the whole report attached. Elsewhere it sits folded under the summary.
- `report-review` checks each claim against its source, and sends the report back to `write-up` up to twice. It passes again only on the same report.
- At `approve`, the board lists the run under Needs you with the PRs to review, oldest first. It shows the path of `report.md`, the ticket, the summary and the places the report proposes under `## Where this goes`. Your go keeps those places. To name others, answer `places:` then the places, split by `;`, or run `workshop approve <key> "<places>"`. `places.md` in the run folder holds the ones that stand. A no sends the report back to `write-up`.
- On your go, each place goes through the publisher whose name starts it, as `<publisher>: <where>`. `[[publishers]]` in config sets them, and `write-up` gets their names. The gate refuses a place with no publisher, and `places: none` keeps the report to the ticket. A command gets the path of the report on stdin and the place in `WORKSHOP_PLACE`, and prints a link last. An agent gets the report and the place in its prompt. It may use its `tools`, and any your own settings allow, and ends its reply with the link. Neither gets the verdict line or `## Where this goes`. `links.json` keeps each link, and a retry posts only to places not yet in it. The ticket comment lists every link. A report that belongs in a repo, such as an ADR, needs an ordinary ticket and a PR instead.
- `workshop doctor` checks each publisher. It warns of an agent whose tools can delete.
- The ticket then moves to `done`, and the run ends with its checkout removed.
- `stats` counts analysis runs on their own line, outside every ticket figure.

**Evidence from the running app (off by default).** The `evidence` step goes after `proof`, so no browser is run on a build that `proof` would send back. No shipped pipeline or profile cell has it: list it in a pipeline of your own, or add it to a cell with `insert = { evidence = "proof" }`. A fresh read-only agent starts the app as the repo's README, `CLAUDE.md` and skills say, drives it with Playwright through the bullets or table rows under the plan's `## Done…` heading (or, with none, the rows of the builder's acceptance-criteria table), and saves captures in `captures/` in the run's folder, emptied each round. Its report, `app-evidence.md`, has a row for each criterion that can be seen in the app, and lists the rest as not visible. Workshop reads the rows, not the verdict line: all `shown` goes on; any `not shown` goes back to the builder, counted like other send-backs; any `couldn't run` stops for you, even beside a `not shown`. A criterion left out, or a `shown` row whose capture is missing, is told to the agent once and then stops the run, as does a run with nothing to check. A report with every criterion listed as not visible stops the run at once and names them, unless the task list says `Visible in the app: no`, a line the planner is asked for only in a pipeline with this step, and read as the planning step ends. Where a criterion is about a file the app produces, such as a PDF report or a CSV, the agent saves the file in `captures/` with a PNG of each page beside it, `<file>.page-<n>.png`, or of its first rows, `<file>.rows.png`. It renders PDF pages with `uvx` and `pymupdf`, so the repo needs nothing added. To start the app another way, such as on made-up data, say how in the repo's [`workflow.md`](#changing-how-a-step-works), which every step follows over the repo's own guidance. The handover names the captures folder and each criterion not visible in the app. It counts the captures, with produced files and their page images apart from screenshots. After the step, workshop stops the run where it changed or created a lockfile git can see (put back in a worktree the run owns), or where a process it started is still running: the stop names each by pid and command, and workshop stops none of them. Processes are found by a variable in the environment of the commands the agent runs, which `nohup`, `setsid` and a double fork keep. Not seen: what a daemon starts for the agent, such as a Docker container or a `tmux` window; a program that moves or clears its environment, as Chromium does (Playwright's browser ends with the script that drives it, which is seen, but one started by itself isn't); and an agent herdr brings back with a bare `claude --resume`. The step needs `fresh = true` and `read_only = true`. Nothing is uploaded or posted to GitHub. Playwright and its browser are fetched as needed, and a machine that can't get them stops the run.

#### A floor for one ticket

Where a ticket needs more care than its size and risk give it, put a line of its own in the ticket's description:

```
profile-floor: M-medium
```

The cell is one of the nine, `S-low` to `L-high`. A floor only raises, and each axis on its own: a low-risk L ticket with floor `M-medium` runs L-medium, a low-risk S ticket runs M-medium, and a high-risk S ticket runs M-high. With several floor lines, the highest on each axis counts. Only the description counts, not comments, and only a whole line outside a code block, so a mention inside a sentence or an example sets no floor. A line that names no cell, or a floor that reaches a broken cell, holds the ticket unclaimed: `workshop status` and the Backlog say why, `workshop start` refuses, and other tickets still start. A repo that sets `pipeline` ignores floors. Preparing the ticket doesn't change with its floor.

A repo replaces a whole cell, not single keys, with a table named for it. A cell takes `pipeline` (what it starts from, default `ticket`), `steps` (a whole new list), or `drop` and `insert` to change the pipeline's own list, `step` tables as a pipeline's `[step.<name>]` tables, `rounds`, `max_usd` and `prepare`. `prepare` is `none`, `prepare-medium`, `prepare` or a pipeline of your own, and says how a new ticket of the cell is prepared. A cell you replace without it keeps the `prepare` of workshop's cell of that size and risk. On your own `ticket` pipeline, a cell's settings for a workshop step you left out are skipped, and so is an `insert` of a step you already have. An `insert` after a step you don't have fails, so M-medium and L-medium need `tasks`, M-high and L-high need `tasks` or your own `approve`, and every medium and high cell needs `ai-review` or your own `security`. A replaced medium or high cell has `security` only where it lists it, and the rubric only where its `step` tables ask for it, with `rubric = "high-risk"`. The other eight cells stay workshop's. A cell with an unknown step, a bad effort, round count or budget fails `workshop doctor`, and a ticket that reaches it won't start.

```toml
[repos.my-app.profiles.S-low]
rounds = 2
max_usd = 6
step.implement = { model = "sonnet", effort = "high" }
```

`ticket_stage` names the stage the ticket itself stands for. It has no steps yet, so it leads the Workflow panel with the ticket, and it counts in the strip. Any step can set `stage`, and the Workflow panel groups by it. It's a free name, so use your own, and leave it out for a flat list. The shipped pipelines use Build, Test and Deploy, from [the AI-native SDLC playbook](https://claude.com/resources/articles/the-ai-native-sdlc-playbook).

Every run folder holds a `where.md`, which only workshop writes. It lists the pipeline's steps in order, says which step the run is at and whether it is not started, working, waiting, parked or finished, names the last step's result, and says where each result of the current step goes next, with the rounds a send-back has used. A fresh agent reads it to tell what runs next, and every step's prompt points to it. Workshop rewrites it on each save where its text has changed, so a hand edit doesn't last. A failed write is logged as a `check_failed` event and the run carries on. The board leaves it out of a run's reports. A run that has never saved since this was added has none.

`pr-text` writes the PR title and description to `pr.md` in the run folder. A fresh agent fills the repo's PR template from the ticket, the builder's report and the review. It uses your own prose style skill, or the repo's where you have none. `open-pr` checks that the title starts with the ticket key and that every `##` heading of the template is there. It sends the text back once with what's missing, and stops the run if it's still wrong. The commit takes the same title, and a later round rewrites the open PR's text. When a design splits a ticket, the ticket takes the name of PR 1, the only PR it builds.

A `command` step runs what the repo sets for that step id under `[repos.<name>.commands]`, with no agent and no tokens. Its output is the report, and a failed `qa` goes back to `implement`. If `implement` then leaves the files as `qa` failed on them, the run stops before `qa` runs again. Fix the cause, then `retry`. A command is a string, or a list of them: each item runs in its own shell from the worktree root, a failure doesn't stop the ones after it, and the step fails at the end, naming each item that failed. A repo without the command skips the step, shown as `SKIPPED`, and `ai-review` runs the repo's checks itself. Commands run as you, with your access, so only set them on repos you trust. A `ci` command starts CI on a draft, for a repo whose CI skips drafts, such as `az pipelines run --id 12 --branch "$BRANCH"`, and is one string, not a list. The `ci` step runs it after each push, so the draft reaches you with green checks. A `ci_by_hand` command runs only on `workshop ci`, so a draft stays quiet until you want CI. A `ci_status` command prints the CI runs for `$BRANCH` that GitHub doesn't show, such as Azure runs started by hand, and `workshop pr-context` adds its output. A repo with no checks at all goes on after 10 minutes. When red CI comes from a conflict with the base, `implement` moves the branch onto the base, and `open-pr` replaces the branch on GitHub. It does that only while the branch still holds the commit workshop pushed last, or one this worktree has been on, such as an agent's own push. A push by anyone else stops the run.

#### Tests for blocking findings

Where the repo sets a `test` command and the pipeline has a `qa` step, `ai-review` may write a test with a `blocking` finding: a new file, in the run's folder under `finding-tests/`, with a `Test:` line and a `Files:` line in the finding. After the rework, `qa` runs the reviewer's own copy of it twice with `test`, at the code the review read, where it has to fail or run past the time limit, and with the change, where it has to pass. This runs after the `qa` command, or with no `qa` command at all, whether or not the ticket is a bug. A test that fails with the change, or isn't at its path in the worktree, goes back to `implement` under `qa`'s own round cap, unless the builder lists the finding under `## Disputed` that round. A test that passes at the reviewed code proves nothing, so its finding is judged as prose. The next review reads both runs and any difference in the landed copy from `finding-tests.md`. A finding with no test works as it did, and reviews of other people's PRs write none.

The `proof` step, in `ticket`, `ticket-solo` and `gated`, checks the builder's claims. The builder's report, `implement.md`, has a table of acceptance criteria, each `pass`, `fail` or `unverified`, with evidence you can rerun. A missing table, a `fail` row, a status outside those three or a `pass` with no evidence goes back to `implement`, twice at most. So does a skip, xfail, retry or sleep added to a test file the branch's base already has: if you mean it, `workshop pass` at `proof` lets those lines through for the rest of the run. One written in a string or a comment doesn't count, apart from `--reruns` and a quoted `retries` key, which are config values. In a JS or TS line, a `/` that doesn't start a comment could start a regex or divide, so everything after it counts. `ai-review` judges each criterion itself from `evidence.md`, which has the evidence but not the builder's status. `implement.md` is still in the run's folder, so this keeps the statuses out of what the reviewer is pointed to, not out of its reach, and a review step of your own has it listed among the earlier reports. An `unverified` criterion doesn't block: you see it under Needs you in the review and the handover. The PR carries the table, under Testing where `pr-text` writes it, and a `## How to revert` section.

For a bug, the `proof` step also runs the test itself, where the repo sets a `test` command. The task list says `Bug: yes` or `Bug: no`, and a ticket the tracker marks a bug counts either way: a GitHub `bug` label or a Jira `Bug` issue type. The builder names a regression test and its files under `## Regression test`, and workshop runs `test` twice in the run's worktree: first with the files as the base has them, plus those test files, then with the change. The test has to fail, or run past its time limit, at the base and pass with the change, or the work goes back to `implement`. Each run gets the step's `minutes`, else `qa_minutes`, else 45. `ai-review` gets both runs' output in `evidence.md`. With the `acceptance-tests` step, `proof` then runs the [hidden acceptance tests](#changing-how-a-step-works), whether or not the ticket is a bug. Without a `test` command no test runs and no `## Regression test` is asked for: the bug's proof is `unverified`, which blocks nothing and is listed under Needs you.

The base run swaps files in the worktree and puts them back before anything else reads them. It leaves the branch and the index alone, and a file that's the same on both sides, so your ignored files stay. Where the base has a file that's ignored or otherwise not the change's, the run stops and names it before anything moves. A file changed while the base's were laid is kept as a git blob before the change's goes back over it, and the run stops and names both. A test that writes a new file stops the run too. If workshop can't put the files back, the run stops and says how to.

An agent step's `again` names the prompt for later rounds. In `ticket`, `ticket-solo` and `gated`, a later `ai-review` looks only at what changed since the last one: are the blocking findings fixed, and do the changes add new blocking bugs. It raises no new notes. That stops reviewers and agents changing code back and forth.

A read-only step that comes round again in a delivery, such as after a CI rerun, is skipped while its files are as they were when it last passed, whatever commits came since, so long as the commit it passed on is still in the branch. That's a step with a `PASS` verdict, or one that can only say `READY`, such as `pr-text`, which keeps the `pr.md` it wrote. `retry` runs it anyway.

`ai-review` marks each finding by kind in its report, and its verdict follows the most serious one:

| Kind | What it is | What happens |
|---|---|---|
| `blocking` | A bug, a security problem, data loss, a requirement not met, or tests that test nothing. A fault the reviewer reproduced, or one that loses data, blocks however rare its input, in every round | `CHANGES_NEEDED` sends it back to `implement`, which fixes only these |
| `note` | Something that doesn't change behaviour, such as naming, comments, docs or structure, or a suspected fault the reviewer couldn't confirm, marked `Unconfirmed:` | Nothing is sent back. It waits in hunk at self-review, for you to keep or drop |
| `needs you` | A redesign, a bigger scope, or a security fix the reviewer can't see how to make | `NEEDS_YOU` stops the run for you. Go with its recommendation, pass it as it is, or say what to do instead, and the review runs again with your answer |
| `pre-existing` | A fault already there at the base, whatever the change does, as the reviewer finds it with git. A line outside the diff isn't the test: a change that breaks a caller it didn't touch still blocks | Nothing is sent back. It's in the handover and the notes as a candidate follow-up: workshop files no ticket for it itself |

The reviewer probes a suspected fault before filing it. One that reproduces is `blocking`. One it can't confirm never blocks: a first review files it as a `note` starting `Unconfirmed:`, saying what was tried, and a later one, which raises no new notes, says it in a sentence under what it checked.

A finding names the class of bug and every place in the diff where it occurs, so that one round of fixes clears it. A builder that thinks a `blocking` finding is wrong changes nothing for it and says why under `## Disputed`, and the next review decides.

Before a new `blocking` finding sends work back, a cheaper model (`sonnet`) checks it against the code, reading callers and guards outside the diff too. It's a call of its own, so the reviewer doesn't judge its own findings, and it runs once a round, only when there's a new blocking finding. When in doubt it keeps the finding, as it does if the call fails. A dropped one moves to `## Checked and dropped` in `ai-review.md`, with the reason. If none is left to send back, the reviewer is asked to finish its report to match.

Each finding gets an outcome, kept in the run's `findings.json` and logged as a `finding` event, once a finding in each claim:

| Outcome | When |
|---|---|
| `fixed` | A later review lists it under `## Addressed` as fixed |
| `dropped` | The check above dropped it, or the reviewer withdrew it |
| `disputed` | The builder or you said it's wrong, and the review agreed |
| `accepted` | Kept as it is: by your answer, by your `pass` at the review, or as a `note` still there when the review passes |
| `open` | Still unsettled when the run was dropped or restarted, a `pre-existing` finding handed on at a pass, or a finding a pass says nothing of |

A finding settled as anything but `open` and raised again is moved to `## Checked and dropped`, unless a file it names as `path:line` has changed since the round that settled it, or it names no file that can be found. It's the same finding by its id, so one that comes back under a new id gets through: the prompts, not the code, keep a reviewer to the earlier id.

A finding can give its location first, as in `### F1 (a.py:3) blocking: one line` or `- F1 (a.py:3) blocking: one line`.

A report whose verdict doesn't match its findings goes back to the reviewer once a round, and after that the verdict stands. A report with a finding written some other way than those, or its `###` heading, under `## Findings` isn't checked. When the rounds run out, the report's `## Needs you` lists each blocking finding still open and what each round tried on it. A pipeline that gives `ai-review` its own `verdict` list needs `NEEDS_YOU` in it, with a `then.NEEDS_YOU` rule, or such a verdict stops the run as invalid, and the report isn't checked.

No third fix goes in on a theory that has failed twice. Each fix after a failed `qa`, CI or review states its premise, a line on what it believes is wrong. A fix counts as failed until the check that sent it passes. When the last two failed ones rest on the same premise, which a `sonnet` call judges, the next round may only run a diagnostic: the failing check with more output, a minimal repro or a probe. A second call checks that its output supports a new premise. If it does, the same agent fixes on that premise in the same round, and if not, the run stops for you with both premises and the output. A loop gets one diagnostic, and no limit on rounds changes. It starts again when you retry with a note, answer a question, reject at a gate or ask for rework. A bare retry or resume doesn't, and nor does the lead agent.

Agent steps can set `model`, `effort`, `advisor`, `mcp`, `tools`, `skills`, `subagent_model`, `rubric` (`high-risk`, the stricter bar a reviewer is also held to) and `minutes` (default 45). `effort` is how hard the model thinks: `low`, `medium` (the default), `high` or `xhigh`. Claude Code's `max` isn't offered, as its settings refuse it and a resumed agent reads them. `advisor` sets the model behind Claude Code's advisor for that agent, and wins over the repo's `advisorModel`. It must rank at or above the step's model, or Claude Code drops it without a word. Workshop's steps start with:

| Step | Model | Effort | Advisor | Agent |
|---|---|---|---|---|
| `tasks` | `opus` | `high` | | shared |
| `implement` | `sonnet` | `medium` | `opus` | fresh each round |
| `ai-review`, `security` | `opus` | `high` | | fresh |
| `pr-text`, `sweep` | `sonnet` | `medium` | | fresh |
| `requirements`, `design`, `queue` | `opus` | `medium` | | fresh |
| `grill-plan`, `draft-plan` | `sonnet` | `medium` | | fresh |
| `reply` | `opus` | `medium` | | shared |
| `fix-ci`, `fix-conflict` | `sonnet` | `medium` | `opus` | shared |

`ticket-solo` runs `tasks` and `implement` on `opus` at `medium` with no advisor, as one shared agent that can edit. The restack agent, which resolves a conflict with the branch below, is a Sonnet with the Opus advisor, and the after-merge agent a Sonnet. These use only Opus and Sonnet, which every plan has. A step of your own that names no model starts on your default.

Steps that aren't `fresh` share one agent, so they must agree on the model, the effort, the advisor, `tools`, `skills`, `subagent_model` and `read_only`. An unset effort counts as `medium`.

Every agent starts trimmed, as each tool, connector and skill it doesn't use is input it pays for on every turn:

- `tools` is the list the agent gets, passed as `--tools`. Workshop's read-only steps get Bash, Read, Write, the web and task tools, and no Edit, and a deny rule stops Write reaching the checkout while it still writes reports in the run's folder. `ai-review` and `security` keep Edit, as reviewers test a finding by changing the code for a moment and workshop puts it back. A step with no `tools` gets Claude Code's default set, and a repo can change any step's list with `[step.<name>] tools = [...]`.
- Skills and slash commands are off (`--disable-slash-commands`), unless the step sets `skills = true`, a prompt it can get opens with a `/skill`, the repo has `.claude/skills` or `.claude/commands`, or a `workflow.md` applies. For the run's own agent that covers every prompt of every step that isn't `fresh`, and `self-review.md`.
- Auto-memory is off, and `subagent_model` (default `sonnet`) is the model the agent's own sub-agents run on.

Settings survive a restart, as they're in `.claude/settings.local.json`, and the flags don't: a resumed agent keeps its tools' deny rule, no auto-memory and its sub-agent model, but loses `--tools`, `--strict-mcp-config` and `--disable-slash-commands`. Once a draft is handed over, the worktree keeps only the sub-agent model: a deny on editing its code, or no memory, would bind your own Claude sessions there, so a resumed lead loses those too. `workshop doctor` starts a real agent with all of them.

The prompt cache follows from the step. A `fresh` step that isn't `interactive` gets the 5-minute cache. A talk, the shared agent, and the reviewer of someone else's PR, which stays beside hunk to answer you, get the 1-hour one, so a pause while you think doesn't rewrite it.

The first step that isn't `fresh` sets the model self-review talks to, such as `tasks` in `ticket`. A pipeline whose steps are all fresh gets the `tasks` step's settings for it. When an agent comes back on the wrong model, look at `.claude/settings.local.json` in the run's worktree: workshop writes each agent's model, effort, advisor and cache there, and that's what a resume reads.

`workshop doctor` warns when your own Claude settings, or a repo's `.claude/settings.json`, set `opusplan`, which is Sonnet outside plan mode, or `defaultMode: plan`, which stops an agent at its plan. It also warns when a repo's settings run a file in the checkout, from a hook, `statusLine`, `fileSuggestion`, `apiKeyHelper` or another credential or header helper: Claude Code runs these past the deny list, and an agent can edit the file to write workshop's config or state. A command that runs the checkout's code without naming a file, such as `npm run lint`, isn't flagged. It probes each model and advisor the pipelines name with one short call, which spends a few tokens, and names the steps where one isn't available or another model answers. It also warns of an advisor alias ranked below its step's model (`haiku`, `sonnet`, `opus`, `fable`).

## Writing a qa command

`qa` is worth most when it runs what CI runs, including checks against your warehouse or cloud, so a run fixes its own failures before you see them. One line is fine for a small repo. Past that, put a script in `~/.config/workshop/qa/` and point `commands.qa` at it. What a run expects of it:

- **Leave the worktree as it found it.** After `qa`, workshop compares the files with how they were before it, ignored ones aside, and fails the step on any change, naming the files in `qa.md`, as they'd land in the PR. It lists them for a `qa` stopped at its time limit too, where the list may include temporary files its cleanup then removes. It doesn't put them back. A run that stops with such files waits for you, and the lead agent leaves it alone. A review parks instead if `qa` changed tracked files. Run tools that rewrite files, such as `terraform init` and its lock file, in a temporary copy.
- **Check logins first.** Set `preflight` beside `qa` to a cheap command that fails on an expired login and says how to renew it:

  ```toml
  [repos.my-app.commands]
  preflight = "aws sts get-caller-identity"
  qa = ["npm run lint", "npm test"]
  ```

  It runs before `qa`, and its output is the report until `qa` starts. If it fails, or hasn't finished in 2 minutes, as a login waiting for you in a browser won't, the run stops as `login` without running `qa` or sending any work back. Renew the login, then `retry`. `workshop doctor` runs it too.
- **Clean up what it builds.** Drop schemas, stop clusters, remove temp files in a `trap … EXIT`. Add `trap "exit 143" TERM INT`: a `qa` past its time limit gets `SIGTERM` (to its whole process group), and without that line the cleanup doesn't run. Whatever is still running 30 seconds later is killed. In a list, each item needs its own traps.
- **Keep runs apart.** Two runs can test at once, so name anything shared by the worktree, such as a schema suffix from `basename "$PWD"`.
- **Fit the time limit.** `qa_minutes` under `[repos.<name>]`, else the step's `minutes`, else 45. It covers the whole of `qa`, a list included. A `qa` stopped there that changed no files runs once more, a minute later, before the run stops for you, so a hang can take twice the limit to reach you. A new `qa_minutes` counts for a `qa` already running, but workshop wakes itself only at the limit `qa` started with, so after raising it, a hang past the new limit waits for the next `tick` or agent event to be stopped. Build or test less than CI if needed, such as changed models and their direct children, and leave the rest to CI. For pytest, workshop sets `faulthandler_timeout` in `PYTEST_ADDOPTS` to a quarter of the limit, at most 300 seconds, so a test stuck that long leaves a stack dump in `qa.md`. That beats the repo's own ini setting, and one on the command line beats it.
- **Settings arrive through `.worktreeinclude`.** A gitignored `.env` reaches the worktree only if the repo's `.worktreeinclude` lists it, and nothing loads it for you: `set -a; . ./.env; set +a`. In a list, load it in each item that needs it.
- **Decide how it fails.** One string stops where your script does. A list runs every item and fails at the end, so one report shows every problem. Items share nothing, so a `cd` or a variable in one doesn't reach the next.

The `proof` step, and [tests for blocking findings](#tests-for-blocking-findings), need a second command, `test`, which runs one test, such as `test = "uv run pytest \"$TEST\""`. It's one string, and the builder's test id, or a hidden test's, arrives in `$TEST`. Keep the quotes, as the id comes from an agent. It must exit non-zero when the test fails, and leave the files as they were, so send any output it writes to an ignored path.

## Your own pipelines and step files

Workshop looks for a pipeline in `pipelines/` and a step's prompt in `prompts/`, under each of these folders in turn, and the first with the file wins:

1. `~/.config/workshop/repos/<repo>/`: yours, for one repo, named as in `[repos.<repo>]`. Nothing goes in the repo, so you can work your own way on a team's repo.
2. `<repo>/.workshop/`: versioned with the repo, for everyone who runs it. It's read from the repo's checkout, never a run's branch, so a PR under review can't change its reviewer.
3. `~/.config/workshop/`: yours, for every repo.
4. Workshop's own.

A team takes up your way of working by moving your files from the first folder to the second. `workshop doctor` lists the files in use and where each came from.

A pipeline of yours replaces the shipped one of the same name whole, so a step workshop later adds to its own doesn't reach yours. `workshop doctor` warns of each shipped step yours doesn't list. Name a step in `skips`, such as `skips = ["proof"]` at the top of the file, to leave it out on purpose and silence the warning.

## Changing a pipeline

Write a pipeline with the shipped one's name, in one of the folders above. List the steps in the order you want, put your own steps among them, and change a setting of workshop's step with a `[step.<name>]` table. The rest of the step stays workshop's, so improvements to it still reach you, though steps workshop adds later don't:

```toml
ticket_stage = "Plan and Design"
steps = ["tasks", "implement", "qa", "proof", "ai-review", "licences", "open-pr", "ci"]

[step.ai-review]
effort = "xhigh"

[step.licences]
stage = "Test"
prompt = "licences.md"   # e.g. "Check the licence of each new dependency", or /our-licence-scan
fresh = true
read_only = true
verdict = ["PASS", "CHANGES_NEEDED"]
then.CHANGES_NEEDED = { goto = "implement", max = 2 }
```

A rule under `then` replaces workshop's for that verdict, and a step given new verdicts drops workshop's rules. A rule with `last` ends its route on that step, and the steps after it don't run: `{ goto = "qa", max = 1, last = "qa" }` jumps to `qa` and stops after it, and `{ last = "reply" }` alone ends the run there. A pipeline of another name is a new one, such as `steps = ["implement", "qa", "open-pr"]` for small fixes.

A step that isn't one of workshop's is an agent step whose prompt only says what to do, in a `prompts/` folder above. Workshop adds the rest from the step's settings: where the brief and earlier steps' reports are, its report file (`licences.md`, or `output`), the verdict line, that a read-only step edits nothing, what it may commit and push, and that it posts nothing. A `goto` back to an earlier step tells it which step sent the work back and where its report is, unless the rule names its own `prompt`. On the board the step sits under its `stage`, with its report and earlier rounds. A prompt that's in none of the folders stops the run before it starts, and `workshop doctor` names it.

A `[step.<name>]` table under one of workshop's names changes workshop's step, except a `security` table that sets `prompt`: that one is your own step. What you set wins in every cell, workshop's cells included. In the cells that add `security`, workshop fills what you left unset, such as `model`, `effort` and `tools`, from its own step. Elsewhere your step runs as you wrote it. It gets the rules built from its own settings, not workshop's, and its findings aren't routed to hunk or the handover. A table that makes it another `kind`, such as a `command`, is yours alone.

## Changing how a step works

Every agent runs in the repo, so it sees the repo's `CLAUDE.md`, skills and agents, and your own under `~/.claude`. It starts in your permission mode, `permissions.defaultMode` in `~/.claude/settings.json`, or Claude Code's default without one, even where the repo sets its own, such as plan. The checks workshop runs keep their temp files in `TMPDIR`, or `CLAUDE_CODE_TMPDIR`, from the `env` in that file, as Claude's own do. That keeps them off a `/tmp` held in memory. They split like this:

- **The repo's conventions apply:** code style and structure, tests, its own commands, domain rules.
- **How the work moves is workshop's:** the steps, branches, stacks, reviews, PRs, anything posted, replies to threads and ticket moves. A repo skill, plugin or hook that offers its own flow for these, such as a ticket-to-PR plugin, is declined.
- **Where workshop says nothing,** such as prose style or commit messages, the repo's guidance applies.

**Your workflow choices** change any of that, in one `workflow.md` beside the `prompts/` folders above: `~/.config/workshop/repos/<repo>/workflow.md`, `<repo>/.workshop/workflow.md` or `~/.config/workshop/workflow.md`. The first found applies, never a merge, so a repo's whole rule set reads in one file. Plain lines, one per area:

```markdown
- Stacks: use git-spice, as CLAUDE.md says.
- Reviews: analyse with /my-pr-review. Findings still go to hunk.
- Prose: prose-style is my user-level version, which replaces the repo's.
- Copilot threads on my own PRs: reply and resolve, as CLAUDE.md says.
```

Workshop adds the file to every step, under its contract and above the step's own rules, so a choice can't change where the agent writes, the verdict, what it may commit and push, or that it doesn't post. Herdr-workbench's agent rules point your own sessions at the same file, so a choice is made once for both. `workshop doctor` names the file each repo uses.

**Your own skills.** Give them their own names and choose them in `workflow.md`. A user-level skill with the same name as a repo's replaces it in every repo ([Claude Code: skills that share a name](https://code.claude.com/docs/en/skills.md)). Use that only when a repo hook insists on a skill by name, and say so in `workflow.md`, since nothing else shows which one ran. Plugin skills are namespaced and can't be replaced this way. A hook can't be switched off on its own: a repo's hooks go with its `.claude/settings.json`, a plugin's with the plugin, which you can turn off for yourself in the repo's `.claude/settings.local.json`.

**Standards.** `implement` builds to a short list of rules, and `ai-review` judges the change against them and the ticket, not against the code around it: style is matched to the surroundings, design flaws aren't. The first of these applies, never a merge:

1. `~/.config/workshop/repos/<repo>/standards.md`, yours for this repo.
2. `.workshop/standards.md` in the repo, read from the base branch.
3. Workshop's default, [`standards.md`](standards.md): changed behaviour has a test, errors are handled or raised and never swallowed, and no new copy of an existing helper.

A file of your own replaces the default, so copy over the rules you want to keep. Write one line a rule, about 15 at most, each with an ID, when it applies, why, and a check a reviewer can apply to a diff. It can name a pattern not to copy:

```markdown
- `S4` No catch-all `except` in new code, though `legacy/` has them. When: the change handles an error. Why: they hide faults. Check: each new `except` names what it catches.
```

Workshop copies the file into the run's folder as `standards.md`, headed by where it came from, each time it prompts an agent that reads it. The repo's is read from `origin/<base>`, never from the worktree or a PR's branch, so a change can't relax the rules it's judged by. In a stack, that's the base the bottom PR sits on. A PR that edits `.workshop/standards.md` is judged by the old copy, and the review's Needs you says to check the edit.

The plan from `tasks` gives the goal and why, the constraints, what done looks like with its tests, and the risks, with steps only where order matters. Constraints are labelled `**Non-goal:**`, `**Invariant:**` or `**Limit:**`, and what was inferred is marked `(high confidence)`, `(medium confidence)` or `(needs review)`, as is the ticket text the `prepare` talks write. Unmarked means a person said it. The builder chooses the approach, and the reviewer judges the change against what done looks like, not against the plan's steps. A change that alters an `**Invariant:**`, or the scope, needs you.

A builder may depart from the surrounding code, a standard or the plan, and lists each departure with its reason under `## Departures` in its report. For the plan, that's what it said, what was done instead and why. A departure that changes the scope or what done looks like isn't built: the builder asks first. The reviewer gets that section, and the PR text carries it. A reason can soften a code-quality finding, such as naming, structure or duplication, never a correctness, security, edge-case or test one. `workshop doctor` names the file each repo uses.

**Hidden acceptance tests.** The `acceptance-tests` step goes after `tasks`, or after `approve` in a pipeline with a gate, so a rejected plan is revised before its tests are written. A fresh agent writes tests from the bullets or table rows under the plan's `## Done…` or `## What done…` heading before anything is built. They're kept in `hidden-tests/` in the run's folder, never in the worktree or git: `manifest.json` gives each done line, by number, its test files and the id for `$TEST`, or the reason it has none, and `tree/` holds the files at their paths in the repo. Where a done line has neither, or the step's report holds test code, the agent is told once and then the run stops. The M-medium, M-high, L-medium and L-high [profile cells](#pipelines) have the step, and no shipped pipeline file does. A repo that sets `pipeline` gets it only by listing it there, with `proof`, and a cell you replace has it only where you add it. A pipeline with the step but no `proof` writes tests that nothing runs.

In such a run `proof` copies the tests from the run's folder into the worktree, over any edit to an earlier copy, and runs each through `test`, after a bug's two runs. Any non-zero exit or timeout sends the work back to `implement`, naming the done line but holding no test code or output. Each run has the same limit as a bug's, so in the worst case `proof` takes that limit times the number of done lines with tests. The logs are in `hidden-tests/runs/` in the run's folder. It never writes over a file it didn't copy: where one is in the way, such as one the builder added at that path, the run stops, and you move it and retry, or `workshop pass`, which runs no hidden test. A pass after a failing test leaves its copy in the worktree, so a wrong test fails `qa` or CI later unless you take it out. Done lines with a reason are listed in `proof.md` and `evidence.md`. Without a `test` command or a usable manifest the tests are `unverified` under Needs you, and fail nothing.

The copies stay in the PR as ordinary tests, apart from any at a path git ignores, which you're told of. To drop them, delete them on the draft or ask for that at self-review. A later round of `proof`, such as after a CI fix or a rework, copies them again, so delete them after the last one.

**Replacing a step's whole method.** Put a file with its prompt's name, such as `ai-review.md`, in a `prompts/` folder above. It replaces workshop's method for that step, so it can be just `/our-review`, and the skill does the rest. A first line that's a skill command is typed as one, so the skill runs. A skill can hand work to a subagent. Workshop always adds its part underneath: where the agent reads and writes, the verdict, how to ask you, what it may commit and push, and that it doesn't post. Your file can't change those. To start from workshop's own, copy it from `workshop/prompts/`: only the part above `<!-- workshop -->` counts. Skill choices that aren't a whole method belong in `workflow.md`.

**The high-risk rubric.** In the high cells, `ai-review` and `security` are also held to a stricter bar. It's the `## High risk` section of the repo's `REVIEW.md`, or where there's none, of workshop's [`rubric-high.md`](rubric-high.md). Like the standards, it's copied into the run's folder, as `rubric.md`, and read from `origin/<base>`, so a change can't relax the rubric it's judged by. Keep the section to what should block a risky change: reviewers in every cell read `REVIEW.md`, high risk or not.

## Glossary and ADRs

A repo can keep what its design talks settle in two reviewed files: `docs/GLOSSARY.md` for terms, and short architecture decision records (ADRs) in `docs/adr/`. It's off by default:

```toml
[repos.my-repo]
decisions = true
```

These are not the standing decisions of `workflow.md`, which `workshop keep`, `workshop decisions` and the lead agent use. The `decisions` key changes none of those.

- **Proposed.** The design talk, the M talk and its [draft](#a-draft-instead-of-the-talk) read what's there, and propose new or changed terms and one ADR for each decision that will outlive the ticket. Your yes to the playback, or your go on the draft, covers them. The requirements talk doesn't, and an S ticket has no talk.
- **On the ticket.** The agreed text is part of the Design section, under `Glossary and ADRs`. Workshop also keeps its own copy, in `adrs.json` in its state folder, and that copy is what the PR gets, so editing the ticket afterwards changes nothing in the PR. A later design talk on the ticket replaces it. A delivery that finds them in the ticket's Design section but has no copy, such as one on another machine, stops before the builder starts. Copy the entry from that machine's `adrs.json` and retry, or check the text on the ticket and retry, and the builder writes the files from it.
- **Committed.** Before the builder starts, workshop writes the files and commits them in the delivery's checkout, so they're reviewed with the code. It writes only `docs/GLOSSARY.md` and new files directly under `docs/adr/`, and never through a link. An ADR whose name is already there is left as it is, as is a glossary entry that changed on the base since the talk, and the builder is told to reconcile it. Where a design is split, they go in the first PR, the ticket that had the talk.
- **Read.** `tasks` gets the glossary and a list of the ADRs with their paths, and reads those that touch what it plans to change. `ai-review` gets the glossary and the ADRs whose paths overlap the change's files, and a change that contradicts one is a blocking finding. Both read them at the base branch, so a change can't rewrite what it's judged by. On a stack that's the base at the bottom, so an ADR not yet merged there isn't listed.

The glossary has one line for each term:

```markdown
- **Term**: what it means, in a sentence or two
```

An ADR is `docs/adr/NNNN-short-name.md`, numbered by workshop, in about 20 lines:

```markdown
# What was decided, as a title
Paths: the files, folders ending in `/`, or globs it applies to, separated by commas
Context: why it came up
Decision: what was chosen
Alternatives: what was dropped, and why
Consequences: what follows from it
```

A proposal out of shape, such as one with no `Paths:` line, one over 25 lines or one with a second heading, stops your yes before anything is written. The reason names it: fix it in the report, then retry. Two deliveries in flight can each take the same next number. Their names differ, so git merges both without a conflict: renumber one when you see it.

## What an agent is kept from

**What an agent can't do.** Every agent starts with a deny list for what git history can't undo, and what speaks for you:

| Kept from | Commands |
| --- | --- |
| Rewriting or deleting on the remote | `git push` with `--force`, `-f`, `--force-with-lease`, `--mirror`, `--delete`, `-d` or a `:branch` refspec |
| Pushing to the base branch | `git push <remote> <base>` and `HEAD:<base>`, with the run's base |
| Skipping the repo's commit checks | `git commit --no-verify`, and `-n` straight after `commit` |
| Losing work or history | `git reset --hard`, `clean -f`, `branch -D`, `tag -d`, `update-ref -d`, `reflog expire`, `gc --prune`, `checkout --`, `restore`, `stash drop` and `stash clear` |
| Speaking or deciding for you | `gh pr merge`, `review`, `comment` and `close`, `gh issue comment`, `close` and `delete`, and `workshop reset-auto` however it's run, such as through `uv run`, `env`, a full path or a shell, which clears a source's record |
| Deleting on GitHub | `gh repo delete`, `gh release delete`, and writes through `gh api` |
| Changing what workshop decides from | writes to workshop's config folder, and to its state folder except the run folders under `runs/`. The Bash part is best-effort |
| Lifting this list | edits to Claude's settings files |

The git rules hold after `git -C` and `git -c` too, behind a full path such as `/usr/bin/git`, and inside `sh -c`, `bash -c`, `bash -lc` and `zsh -c`. Those wrapped forms are matched more loosely, so they can refuse a command that only mentions a denied one, such as a commit message with `push -f` in it. Every `git restore` is refused, as a rule can't spare `--staged`: `git reset <path>` unstages. A message that mentions ` --no-verify` is refused as well, so pass such a message with `git commit -F`. `gh api -X GET` and `gh api graphql` are refused too, so a read puts its parameters in the path. The config folder is the one holding `config.toml`, with your `repos`, `pipelines` and `prompts` folders, wherever `WORKSHOP_CONFIG` and the like put them. Where the folder of `config.toml` also holds your home, the state folder or the checkout, only the file is denied. File tools are refused all of it. Bash rules refuse redirects, `tee`, `sed -i`, `mv`, `rm`, `truncate`, `dd of=` and copies into the config folders, `events.jsonl`, `agent-settings/`, `lead/` and `workstreams/`, and `rm` or `mv` of the state folder, written as a full path, `~/` or `$HOME/`. The other state files, such as `queue.json` and `runs/*.json`, have only the file tools' rules, which Claude Code's docs say it also checks redirect, `tee` and `sed` targets against. A relative path, a script and other wordings can get past, and one run's agent can still write another's run folder. Reading is otherwise open, but a command which only mentions the config or state folder can be refused, such as a copy out of it with a flag (`cp -r`, `rsync -a`), or a `grep` or `echo` whose quoted text has the path after `>`. `allow = [".config/workshop"]` lifts the rules for the config. A plain `git commit` and `git push`, `gh pr create` and `gh run rerun` aren't denied. The list goes in as a settings file passed by flag, kept in `agent-settings/` in workshop's state folder, and into the checkout's `.claude/settings.local.json`, which a resumed agent reads. Workshop puts that file back if it changes. A worktree you already had keeps the list in its local settings until the worktree goes. A talk beside a stopped run, workshop's single calls and the Lead tab have no base branch rule. `[agents] allow` lifts deny rules for every run's agents, as `[lead] allow` does for the Lead tab: `allow = ["gh api"]` lets them read review threads through `gh api graphql`, and write through `gh api` too. An agent picks it up when it next starts.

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

Each agent then gets it as `GH_TOKEN` and `GITHUB_TOKEN`: a run's agents, a talk beside a stopped run, and workshop's single calls. Workshop's own pushes, PRs, reviews, replies, reruns and merges keep your login, and so does the Lead tab, where you're at the keyboard. A token file that's missing, empty or unreadable stops every command. Without `agent_token_file`, nothing changes.

An agent's push uses the token only where `origin` is an https URL and git asks `gh` for the login (`gh auth setup-git`). Protect each base branch with a ruleset that requires a pull request and blocks force pushes, with nobody allowed to bypass it, as the token acts as you. Require no approvals if you work alone, as you can't approve your own PR. It stops your own direct pushes to that branch too.

`workshop doctor` checks that the token reads each repo and can push to it, that git pushes with it, and that GitHub refuses it a new issue, PR or deploy key. It warns 14 days before the token expires, where a base branch isn't protected, and where others can read the file. Classic branch protection counts only if it requires a pull request, blocks force pushes and applies to admins. A ruleset's bypass actors aren't checked.

The limits:

- It stops an agent acting as you by accident, or on an injected instruction that uses the token it has. It doesn't stop a script that goes looking for your login on disk. Only a separate user or a sandbox would.
- Write access to contents is more than pushing. The token can merge a PR that branch protection lets it merge, and can create or delete branches, tags and releases.
- The repo's `qa` command, and git hooks in workshop's own commits, still run with your login, so code an agent writes isn't covered there.
- A fine-grained token covers one owner, so `doctor` fails, by name, for repos under another owner.
- Agents already running keep your login until they're restarted.
- The token is in the local settings of each run's worktree until the worktree goes. Any Claude session there reads it, yours too, also in a worktree you already had that a run used. Your `gh` writes and `hunk-pr-push` fail there. `prefix+shift+u` still works.
- A repo that tracks `.claude/settings.local.json`, or whose `.gitignore` lets it back in, stops the run, as the token would be committed.
- The token can't push a change under `.github/workflows`. Don't grant it Workflows: the agent leaves the refused push, and workshop's push carries the change with your login. It can then run on the draft PR with the repo's Actions token and secrets, so look at what the handover lists under `Sets rules`.

**Connectors and MCP servers.** Agents start with none, so Claude may warn that they're blocked by policy. A `fresh` step that needs some names them, by URL for a claude.ai connector (`claude mcp list` shows it) or by name: `mcp = ["https://mcp.atlassian.com/v2/mcp"]`. So can the step that starts the run's own agent, such as `tasks`. That agent keeps them for the later steps it runs and for your self-review. It gets all of that server's tools, writes included. Such a step has a weaker guard, as it can widen its own list. A resumed agent loses them.

A step that names no server also starts with `--strict-mcp-config`, so Claude Code doesn't read the connectors you set up elsewhere before the allowlist turns them away.

## Terms

| Term | Means |
|---|---|
| Pipeline | The ordered steps a run follows, in a TOML file |
| Stage | A group of steps, such as Build, and nothing else |
| Step | One piece of work in a pipeline, by an agent, a person or workshop |
| Round | One attempt at a step. A failed review sends the work round again |
| Status | One word per row. Waiting on you, what you do: `fix`, `decide`, `check`, `merge`, `respond` or `review`. Otherwise `working` with an agent, `waiting` on people, or how it ended: `merged`, `closed`, `dropped` or `done` |
| Column | Where a ticket sits on Backlog: New, Planned, Designed or Queued |
| Move | What workshop does to the ticket as a run goes on: `working`, `blocked`, `review`, `approved` or `merged` |
| Self-review | You reading the change in hunk, before anyone else sees it |
| Peer review | Other people reviewing the PR |
| QA | The `qa` step: the repo's own tests, run as a command |
| AI review | The `ai-review` step: a fresh agent checks the work before you see it. Only a blocking finding sends it back, and a call only you can make stops the run |

## Limits

One quiet line at the bottom, under the keys and the same on every tab, shows the 5h and 7d limits, with the time to each reset in brackets, then CPU and RAM, how old the list is, and `held` when new work waits. A red or amber number means it needs a look. The limits are coloured by whether you'd last until the reset at an even pace, not by how much is used, so 50% used with 15 minutes left stays quiet. Amber is more than 10 points ahead of that pace, and red more than 25, or the limit reached. Ram counts what's available, which includes cache that can be reclaimed.

The Usage tab shows how that went. It leads with charts: the 5h limit used and spend over the last 24 hours, hour by hour on one time axis, then spend day by day for the last 7 days. An empty column means nothing was recorded. Below are totals for the day, week and month, with peak CPU, RAM and agents, so you can see whether WSL needs more and what uses your limits. `workshop sample` adds a reading every 5 minutes from its own timer, which is on from install and costs no tokens. Samples last 30 days, in `~/.local/state/workshop/usage.jsonl`.

`[throttle]` paces work against Claude's limits, using `~/.local/state/claude-usage.json`. Your hours are local time, by default weekdays from 08:00 to 18:00, set by `work_days` and `work_hours`. Where they differ by day, a `[throttle.hours]` table such as `sat = [8, 23]` replaces both, and a day not listed has none. In your hours it keeps part of the 5h window for your own use: no new tickets at 80%, no new agent steps at 90%. At every hour that 90%, `pause_steps_at`, is a ceiling for both. A 5h window that reaches into your hours, even for part of its length, also keeps `reserve`, 10%, from its start to its reset. Otherwise, out of your hours, the 5h window goes by its burn rate, its rise over the last 30 minutes of usage samples. No new tickets start if at that rate it would reach `pause_new_at` before its reset, and no new agent steps if it would reach `pause_steps_at`. With less than 10 minutes of samples there's no rate. The week always has to last to its reset: no new tickets 5 points ahead of an even pace, no new agent steps 15 points ahead, which clears as time passes. A hold is a break, never a cheaper model. Model choices are yours to tune, from `workshop stats`. The status line saves it, and each tick and board refresh updates it from `claude -p /usage`, which costs no tokens and includes use outside herdr. See `config.example.toml`. Running steps always finish. `/usage` prints text for people, so if it can't be read the saved figures stay. Without the file, or with an old one, tickets run one at a time.

An agent step the 5h or weekly limit cuts off before its report doesn't park. The run shows why it's held, waits for the reset it names, which for the weekly limit can be days off, then tells the same agent to carry on, once. The wait doesn't count against the step's time limit, and typing in the agent's pane ends it. The cut-off is read from Claude Code's refusal record in the agent's transcript, or from its own "Usage limit reached" notice there when it wrote no refusal, never from the screen, the status line or what the agent says. A second cut-off of the step parks it. Talks with you aren't touched.

## Tickets

Your yes to the design moves the ticket to `designed`, such as Refined, but only from a status before it on `route`, so a ticket already queued never goes back. Queueing a ticket moves it to `queued`, so a status the timer skips, such as Backlog, no longer hides it. A ticket that gets the label in Jira itself gets the same move on the next `tick`, when its status comes before `queued` in `[jira] route`. A skipped status off the route, such as Awaiting input, still holds it. A move Jira refuses shows under `workshop status`. The ticket then follows the run through `working`, `blocked`, `review`, `approved` and `merged`: `ai-<move>` labels on GitHub, and the statuses in `[jira.moves]` on Jira. An [analysis run](#analysis-tickets) ends in `done` instead, which closes a GitHub issue. A draft PR stays in `working`, because it's still in self-review, and `review` starts when you mark it ready. Each `tick` follows the PR. Where a board allows only the next column, `route` lists the columns to walk. Where the transition into a status requires a Resolution, a move is a table instead, such as `dropped = { status = "Done", resolution = "Dropped" }`, and the resolution is set on that last transition when it takes one. A move or comment that fails is logged and never stops a run. It waits in `pending.json` in the state folder, and each `tick` tries it again first, waiting longer each time up to 2 hours. A ticket's writes go out in order, a newer move replaces a pending one, and a comment or move that did land isn't sent again. Comments end in a hidden marker for that, which Jira shows as a `ref` line. After 10 failures you're told once; the ticket's next write tries it once more. Workshop comments when it starts, when it stops and when the draft PR is ready.

When a run stops on a question or a problem, the ticket moves to `blocked`. Comment on it with what's missing, and the next `tick` hands that to the agent and carries on. That needs the schedule on, or a manual `workshop tick`. A merged PR moves the ticket to `merged`, and on GitHub closes the issue.

### Several sources

A repo takes one `source`, or lists several as `[[repos.<name>.sources]]` tables, never both. Each names its `provider` (`github`, `jira`, `markdown` or `command`), and takes what that kind takes on its own, such as `intents`, `label` and `skip_statuses`, falling back to the repo's. A ticket's key is then `<prefix>:<the source's own key>`, such as `gh:301` or `md:dark-mode`, and its branch `workshop/gh-301`. The prefix is `gh`, `jira`, `md` or `cmd` unless the entry sets `prefix`, which two Markdown folders need. Type the whole key to `start` or `prepare` it. An intent file's bare name still finds it, and a bare number or Jira key is refused, as it doesn't say which source. A source's `pipeline` replaces the repo's `pipeline` and profile table for its tickets.

A `command` source turns any script you own into a source, such as a Sentry or Slack export, with `command = ["/full/path/script", "extra", "args"]`. The first part must be a full path or one from `~`, and it's read from your `config.toml` only, so a repo's checkout can't supply one. Workshop runs it without a shell as `<command> list`, `claim <id>` and `close <id>`, each limited to 60 seconds. `list` prints one JSON array of `{"id", "title", "body", "labels"}` objects, where `labels` is optional and any other field is ignored. An `id` is 1 to 64 lower-case letters and digits joined by single hyphens, so map your own ids into that, such as `1712345678.123456` to `1712345678-123456`. Output that isn't that, a repeated id, a non-zero exit or a hang stops that source alone, with an error naming the repo and prefix, and your stderr in it. Every listed item is queued. Workshop saves each item when it claims it, so the script should stop listing it once claimed. `claim` and `close` must be harmless to repeat: `close` runs when the run's PR merges, and a failed one is retried on later ticks. A dropped run leaves the item open. Items can't be prepared, and a sweep can't file into a command source. `doctor` runs `list`, so it runs code from your config.

A command item is other people's words, so it's refused until its own entry sets `trusted = true`, and a `trusted` on the repo doesn't count. Once it's on, an item's text steers the agent as a ticket's does, so only trust a script whose items you'd write yourself. `workshop start <repo> cmd:<id> --override` runs one item anyway.

A source that can't be read doesn't stop the others starting work or showing on the board: `status`, the board and `list --json` say why, and `doctor` checks each on its own line. `prepare <idea>` files into the first source listed, and so does a sweep, unless the repo sets `sweep_into` to a source's prefix, such as `sweep_into = "md"`, to file its proposals there. `doctor` refuses a prefix no source has, and `sweep_into` on a repo with one `source`. A sweep's list of open tickets covers every source, so it doesn't propose what either already has. Every `*.md` at the top of an intent folder is ready to build, but a sweep's proposal is filed in the folder's `held/` subfolder, so a tick leaves it alone until you triage it: move it up into the intent folder to have it built, or move it to `closed/` to decline it. Starting or queueing one by its key (`workshop start`, `p prepare`) moves it up for you. A sweep still lists held proposals, so it doesn't propose them again, and leaves them alone, with no comment on them. A title that gives the name of an intent already there gets a number after it, so nothing is overwritten. A sweep stops while any source can't be read, as it might propose a ticket you already have, and so does a talk's queueing, which would otherwise lose that source's places. A bare key is a different ticket from a prefixed one, so finish or drop a repo's runs before you switch it between `source` and `sources`.

## Board

`prefix+shift+b` opens the board in a `workshop` workspace at the top of the list, or goes back to it if it's open. Quitting closes that workspace. Opening it costs no tokens or API calls: it reads run files, the event log and the backlog snapshot, and shows how old the snapshot is. After a notification that something needs you, it opens on Now with that item picked. A click on the notification does nothing, so its text names the key.

The board opens on Now: everything that needs you, across all tabs, in the order to clear it and with how long each has waited, then what's with agents and what's up next. Every tab draws a row the same way: the symbol of the tab it belongs to (`▸` Delivery, `⌕` Review, `⟳` Operate), plain if it's yours and grey if it's someone else's, then its word, the name, the title, who it's with, its age and a CI dot: green passing, red failing, amber running, grey no CI. On something waiting on you the age turns amber after an hour and red after a working day, counted in your hours (see `[throttle]` under Limits), so a weekend off doesn't count. A day there is the average length of the days you list. A PR's age there is how long it's been yours to move, not when it last changed. Narrower than 100 columns, the who column goes so the title keeps its room. `/` filters the list as you type, enter keeps it and esc clears it. A tab's count is what waits on you there, and it turns yellow when something new has arrived since you last opened it. The bottom line says when the lists were last updated, and which couldn't be.

You don't have to watch the board. Each run's state shows beside its workspace in herdr's sidebar, as `fix` or `decide` in colour while it waits on you, followed by what the run has spent, as in `working $8.10`. Install adds that to herdr's space rows, so if you've set `[ui.sidebar.spaces]` yourself, add `"$workshop"` to your own rows instead. Rules of your own on it need `starts_with` rather than `equals`, which stops matching once there's spend. Anything that has waited on you for a working hour gets one notification, and then one each working morning while it still waits, all in one. It comes from `workshop sample`, every 5 minutes, which reads local files only and makes no API calls. Once your pile spans more than one repo, Now starts with a chip per repo and its count. Clicking one filters the list to that repo, and clicking it again undoes it. Tab and Shift+Tab switch views. Tabs, rows and the buttons along the bottom work with the mouse as well as the keys, and the wheel scrolls. Clicking a row opens it. Dragging selects text inside the list or the panel and copies it on release, with `wl-copy`. Shift+drag is your terminal's own selection, across the whole window.

Every tab groups rows the same way, with a count in each heading: Needs you, With agents, With people and Done lately. Opening a run shows its steps as a timeline under stage headings, where green is fine, amber waits on a person or had to go round again, and red has stopped, with rounds, verdicts, cost, the log and what to run next. Under the running step is the proof it's alive. A command such as `qa` shows its last three lines of output and how long ago they came. CI lists each check with its state, how long it has held that state, and its link. An agent shows when it last did something, and Copilot when it was asked. A step quiet for 10 minutes, or a check stuck for 20, shows in yellow. Operate holds what comes after the merge: tickets waiting to reach `preprod` or `in prod`, release steps that need you, and sweeps, with when each last ran and runs next. What they turn up becomes new tickets on the Backlog. Backlog shows the columns as cards on a wide enough window. Up and down move within a column, left and right across, Enter opens a card, and `p` offers the selected one first, or takes another ticket or an idea. Review lists PRs in review, yours and others', in the same groups. Waiting on you, someone's PR says `review`, and yours says `respond` to comments, `fix` for failing CI, or `merge` once approved. Waiting on people, who says the reviewers or the author. While a run is live, its word shows instead. A yellow title means someone else reviewed it before you. Needs you is in the order to clear it, closest to done first, on every tab: `fix`, `decide`, `check`, `merge`, `respond`, `review`, oldest first within each. When the row you've selected stops needing you, the top one is selected. The detail gives the same word with the reason beside it, and the stages are under Workflow. Reviews and replies live here. Drafts aren't in review, so a delivered one stays on Delivery until your self-review lets it go, then moves to Review and leaves Delivery, and a draft you opened yourself shows under Needs you as `draft`. Enter shows the next move, the agent's briefing, the workflow, then reviews, threads and comments from the last refresh, with open threads first and `blocking:` comments in red. `g` goes to a run's workspace, with hunk open on a draft PR, and `o` passes on the PR's link, and `r` refreshes the backlog and PRs, which makes API calls but uses no tokens. Anything you do, from the board or a finish popup, does the same once and quietly, and if GitHub's hourly limit runs out it waits 10 minutes. On a window 130 wide or more, Delivery, Review and Operate show the selected item's detail in a panel beside the list, with its actions at the top. Clicking a row selects it, the wheel over the panel scrolls it, and so do Page Up and Page Down. Enter still opens the detail full width, where up, down and the wheel scroll it, as in the panel. A click opens a report there. `w` draws the whole board 56 columns wide, one column at a time, for a phone: Collie and other phone clients mirror the pane at your desktop's size, so the board can't tell. Only the current tab keeps its name in the header, and the keys and the status line wrap onto more rows. `w` again goes back.

A run's detail is built around what to do next. A stopped run starts with Needs you, taken from the `## Needs you` section of the report that stopped it, with its actions underneath. The Workflow section comes next, as a tree under stage headings that carry the stage's colour, status and total, each with its verdict, rounds, how long it took by the clock and latest report. A step's time runs from the step before it ending to its own end, over every round, so waits on CI, the usage limits and you count: a gate says `waited 3h`. Stage headings add the cost, and `workshop explain` has each step's tokens, agent minutes and cost. The stopped step shows its findings in place. Before each verdict, `◆` means workshop checked it, from a command's exit code or the PR's CI, and `◇` means it's an agent's opinion, so read its report before trusting it. A gate's verdict is yours and has no mark. A round that a later step sent back gets its own row under the step, such as `round 2 ← ai-review CHANGES_NEEDED`. `▸` marks the report to read first. Older rounds sit behind `+2 older`, or press `e`: `ai-review.md` is always the latest, and `ai-review-1.md` is the first round, counting up. Enter or a click opens a report, and `esc` goes back.

Colours are the terminal's own, so the board follows its colour scheme. Use herdr's `terminal` theme to match. Press `a` on anything stopped for you, and a card opens at the bottom with the question, its context, the options, and room to write your own answer. Up and down choose, typing writes your own, and enter confirms. The run's next question follows by itself, and when it's done the board moves to what needs you next. `d` drops the run. Arrow keys, home, end, `ctrl+w` and `ctrl+u` edit what you write, a paste goes in whole, and `esc` keeps a draft. Each answer runs the matching `workshop` command and leaves a comment on the ticket. An agent's question answered anywhere but on the ticket gets a `No longer needed:` comment under it. Passing a failed step is rare enough to stay a command, `workshop pass`.

Each run works in a linked worktree, grouped under its repo's workspace in herdr, which opens if it isn't already. A finished run opens hunk beside its agent, with the reviewer's notes on the diff. In a delivery those are its `note` findings and anything else it wants you to look at. They carry over from round to round until the code settles them, and a rework starts them afresh. A note that can't sit on a changed line waits on the first change as `PR-level:`, and goes in the PR-level comment if you post the review. The detail shows the reviewer's handover: what changed, and a recommendation to approve, or to approve after named checks. The ticket's Draft PR comment carries the same text. Comment in hunk and send those with `prefix+shift+s` to the run's own agent, the one that planned the tasks. It talks them through with you, pushes back and edits nothing. A plan you agree goes to `rework.md`, and workshop runs `implement`, the checks and the AI review again, then brings the draft back. A PR already open for review goes back to a draft first, so reviewers wait for the new round. hunk sends to that agent even after a step pane closes. While a run waits on you, its agent panes read `answer on the board: a on Now`, as workshop never reads what's typed there.

`prefix+shift+u` finishes a review, and offers only what applies. On a draft from delivery, `r` pushes the agent's fixes and marks the PR ready in one go, and you're back on the board. Once it's ready, `p` pushes later fixes. With nothing to push, `c` posts the notes as a PR comment. GitHub won't let you approve your own PR, so ready is the end of it. One key picks, the result shows for a second, and the popup only stays if something failed. Anywhere else it's a plain PR review, with approve and request changes. Nothing is pushed until you choose it there.

## The lead agent

A run that stops with its own question gets a look from the lead agent first, on the next `tick`. It reads the question, the ticket, the repo's `CLAUDE.md` and the `## Standing decisions` section of your `workflow.md`. Where a decision settles it, the lead agent answers the run, and the ticket gets the answer with the line it came from. An answer that names no line in those files stays a suggestion.

Otherwise the question stays with you, and the detail on the board shows what the lead agent suggests. A question asked after the settings refused the agent a command lists the first line of each, as a yes can't lift a deny rule, and gets no look. Run what you agree to yourself, then answer, or answer with another way. Your answer goes to the agent in the message itself, with who gave it, as auto mode trusts a message and not a file. An agent never approves or merges a PR. It lists the PRs in `merges.md` and asks, and the card offers to approve and merge them. The head commit of each is recorded when workshop asks, and the card shows it. That runs `workshop merge-listed <[repo/]key>`, which approves each one and merges it as `M` does, only at that commit, then tells the agent what merged. A listed PR behind its base is brought up to date as for `M`, and the agent is told only once none is waiting for checks. Pressing the card again meanwhile changes nothing. Where a PR has moved since, or no commit was recorded, it isn't merged, and workshop asks you again about that one, once, at its head now. If it moves again, the agent is told instead. After you answer, a card asks whether to keep the answer as a standing decision. Most answers are for one run, so only a yes adds it to the repo's standing decisions, as the question and your words. `workshop keep <[repo/]key> <text>` does the same. Tidy the line by hand if it reads badly.

### What it keeps, and what it proposes

Each answer you give at a stop is kept once, with the question, the repo, the ticket, the date, what you did (`answer`, `approve`, `reject`, `pass`, `retry` or a ticket `comment`) and your words, or the act where you gave none. It's `answers.jsonl` in workshop's state folder (`~/.local/state/workshop`) on this machine, and `workshop answers` shows it. Workshop never syncs or shares it, so nothing in it crosses machines, and it's never read as instructions. It holds what you typed as you typed it, secrets too. What the lead agent or a rule does isn't kept, nor are answers given in an agent's pane, `merge-listed`, or your say on a proposal.

When you've answered something new, the next `tick` gives the latest 50 answers to the lead agent, which proposes a one-line standing decision where alike answers recur, or one answer plainly holds beyond its ticket. You're notified, and `workshop status` counts what's waiting. `workshop decisions` shows each with the answers behind it and the file it goes into. `workshop decisions go <number>` writes it under `## Standing decisions`, and `no <number>` stops it being proposed again, from any repo. Nothing is written without your `go`, and a line that looks like a secret is never written. A proposal isn't asked where it cites no kept answer, or one ticket's answer with no reason it reaches further, or an answer behind an earlier proposal, or where the file already has the line.

It goes into the `workflow.md` that the repo of the newest cited answer reads. Where that repo reads none, `go` creates `~/.config/workshop/workflow.md`, which every repo without its own reads. A decision reaches another repo only where that repo reads the same file.

Some stops need no judgement, so a rule takes them before the run parks. Nothing is sent to you or the ticket: the run goes on, its log on the board shows `rule_retried`, the events log says which rule, and `workshop stats` counts them. Each rule works once for each step of a run, and no retry, yours or the lead agent's, gives it another go. Pane busy is the exception: each agent start gets its own tries.

| Rule | The stop | What happens |
|---|---|---|
| pane busy | herdr refuses to start an agent, as its pane isn't a free shell yet | It's tried twice more, after 5 and then 10 seconds, before the run stops with herdr's words |
| agent gone | herdr says it knows no such agent, mid-step, or you closed its pane. A lookup that fails some other way (a timeout, no server, an answer that can't be read) is asked again a few times, then left for the next tick with an `unanswered` event, and never counts as gone | The step starts again, at once, or after the reset if it was waiting on a usage limit |
| time limit | A `qa` that changed no files, or a `fresh` step's agent with no report yet. Other commands aren't taken, as one stopped partway may have left work half done | The step runs again, `qa` after a minute, so the stopped one's cleanup is over |
| Copilot | No review in time | It's asked again after 10 minutes |
| CI pending | CI hasn't finished in time | The checks are watched for 30 more minutes. Nothing is pushed or started again |
| GitHub | A `gh` call in `open-pr`, `ci` or `copilot` met a 502, 503, 504 or a dropped or timed-out connection. In `copilot`, only while waiting for the review | The same thing is tried after 5 minutes |
| API error | An agent step ended without its report, its last turn cut off by a passing API error: a dropped connection, overload, 5xx or timeout. A usage limit is left to its own wait | The step runs again after a minute |
| quiet | herdr says an agent is working, but its pane and branch have shown nothing new for `quiet_minutes`, 20 by default | Workshop presses Escape in its pane and tells the same agent to carry on |

The quiet rule catches a turn that froze, as after a dropped connection. herdr reads the agent's state off its screen, so the frozen spinner still reads as working. A working Claude counts the seconds on screen, so a pane that holds still has stopped. Each tick compares all the pane shows and the branch head with the last tick. Output or a new commit resets the clock. An agent that waits on its own background work and a pane that can't be read are left alone. It covers talks too. A second freeze in the step stops the run with the end of the pane in the reason. Set `quiet_minutes` at the top of the config.

Two more bounds stop a run for you. An agent at a prompt in its pane stops the run after `prompt_minutes`, 10 by default. herdr reads that off the screen too, so a pane that still moves starts the count again. A step still going at twice its time limit stops at that deadline, with the end of the pane in the reason. A wait for a usage limit doesn't count, and a rule's restart keeps the deadline. herdr's `unknown` never counts as done, as only the report proves a step finished. Each stop says what herdr last said and for how long.

Four more stops clear themselves, with no rule count and an event in the log:

- A checkout removed under a run is made again from its branch, and logs `worktree_gone`. This covers a fix, reply or PR review run whose checkout its delivery also records, and a fix no longer takes a delivery's checkout that has gone. A branch that went with it parks the run, as its commits are lost.
- A read-only step that changed clean files gets them put back, and logs `discarded`. A commit, or a change to a file already changed, still parks.
- A run parked on a prompt in its agent's pane goes on once the agent has finished. The tick logs `unparked`.
- A `gh` call that can't connect to GitHub is tried three times. Where the GitHub rule allows, the step then waits for the next tick, and logs `offline`. A connection dropped after the request left still goes to the GitHub rule. A tick that finds `api.github.com` or the Jira host doesn't resolve does nothing at all, and logs `unresolved` once per outage, with the nameservers. It logs it again, with no reason, once names resolve.

Gates and talks with you are never taken, bar a frozen talk under the quiet rule. Nor is an agent that's gone or out of time with a question for you. A step sent back, such as after `ai-review` or red CI, starts again with those findings. A flaky check's rerun counts as a rule too: see Fixing CI on your PR.

Any other stop, or a second one that a rule has had its go at, parks the run and gets a look too: a test that hung, an agent that went away or a check that timed out. The lead agent reads the stop and the end of the step's report. Where the cause looks passing, it runs the step once more, with a note if one helps, and the ticket says why. It retries each step once a run. A look the 5h or weekly limit refuses isn't given up: it waits for the reset and is then made, rather than leaving the stop or question to you. A gate, a talk with you and a stop only you can clear, such as a rejection or someone else's push, never get a look. A stop it leaves shows its reading on the board. Its looks at questions and stops share `daily_usd`, and the Usage tab lists both.

- It never answers a gate, or anything that merges, posts, spends money, touches preprod or prod, or changes what a dealer sees.
- One look per question, one for proposals when there are new answers, and nothing more once the day's spend reaches `daily_usd` under `[lead]`. A look costs about a quarter of a dollar.
- The Usage tab shows what it did this week: how many questions it answered and left for you, its five latest with the line it used or what it suggests, and its spend today.
- `[lead] enabled = false` turns it off, proposals too. Answers are still kept.

### Reconcile on merge

A build whose ticket is in a workstream (a split design, or a stack) is asked to add `## Others rely on` to `implement.md`: the names, shapes and behaviours a sibling could rely on. When such a part first merges, the next `tick` makes one model call about it, outside the lock, unless no sibling is left open, which costs no call. It reads the design, what the build wrote (`## Decisions I made`, `## Departures`, `## Others rely on`), the PR's changed files and, where there's no `## Others rely on`, its diff cut to a cap, and the text of each open sibling: its `brief.md` where its run has one, else its ticket on its tracker. A ticket's brief also lists the `interface` entries logged for the parts below it, and logging one writes the brief again for each open ticket above that part. What the tickets before it agreed is left out of the text a sibling is judged by, and so is the design unless the sibling builds on the part that landed. It is also shown each other part's state: merged (with its PR), open and stacked on which ticket, or not started and planned after which. A part is open unless its run has merged, and a merged part's text is never read or proposed for.

- It adds log entries to the workstream's record where the build differs from the design: `interface`, `order` or `scope`. The log only grows.
- It proposes a note for a sibling only where it quotes a sentence of that sibling's ticket that an entry makes wrong. A proposal whose quote isn't in the text it was shown, or that names no entry, is dropped, and so is anything that looks like a secret.
- You're notified, and `workshop status` counts the cards. `workshop reconcile` shows each with the quote, the change and the log entry. `apply <number>` adds a "Since the design: ..." note under its own heading at the end of the sibling's ticket on GitHub or Jira, naming the merged ticket and PR, and a second apply for the same merge replaces it, while one from another change to the same layer is kept beside it. The design in the ticket is never rewritten. A sibling with a run that hasn't landed, one in review too, gets its brief written again, and its next prompt says so, work you send back included. A step that's working isn't interrupted. `skip <number>` writes nothing outside workshop's state folder.
- Only a merge after the pass first ran counts, and each merge is looked at once. A look the usage limit refuses waits for the reset. It waits while `hold_steps` holds. A merge of a ticket in no workstream costs nothing.
- Cards are in `workstreams/reconcile.json`, which agents can't write. Its spend is logged as `reconcile` on the merged run.
- **A layer that changed.** The same look runs when a layer's PR gets new work and the layer above moves onto it: the `restacked` event, or the `conflict` event, which doesn't wait for the conflict to be resolved. It reads the lower layer's newest report and the diff between the commit the upper layer sat on and the new one, cut to a cap, asks what changed since that commit, so it needs no recorded design, and is shown what the log already holds for that layer. One push is one call, however many layers sit above it, and a move where the lower layer's own change is the same, such as one that took in its base or only moved onto its own lower layer, costs none. A restack caused by the layer below merging makes no call, as the merge's look covers it, and a layer looked at for a restack is looked at again when it merges. A card says the layer changed, not that it merged. An entry the log holds already isn't logged again, and a card you skipped isn't proposed again with the same quote and change.
- **A layer closed or dropped.** The record gets one `scope` entry saying that part was dropped, with no call. Only a close or drop after the pass first ran counts, as with a merge. The layer above stops under Needs you as before.
- **Where the layer above starts.** Once the layer below merges and the layer above moves onto the base, its brief is written again without an `apply`, as only the branch it starts from changed, and its next prompt says the brief changed. A fresh agent, such as the one that resolves a conflict, leaves that line for the agent that read the old brief. If the ticket can't be read, the move stands and the failure is logged.
- `[reconcile]` in `config.toml`: `enabled = false` turns it off, `model` (default `claude-sonnet-5-5`) and `daily_usd` (default 5, as `[lead]`'s) cap it.

Escalation, which asks you to reopen the design after enough deviations, is a later layer.

### The workstream lead

A Claude session for one workstream, briefed from its record on each start: the design, where each part stands, the tickets in order and the log. It answers questions about the whole design and drafts realignments and sibling edits as text for you to paste. It changes nothing without your go, and writes to no ticket. It is off for every workstream until `workshop workstream on <[repo/]key>` turns it on for that one. `workshop workstream open <[repo/]key>` opens it in a tab of its own, with a fresh session each time, so it never carries an old briefing. The ticket can be any in the workstream.

- It runs on Opus with the Lead tab's deny list, connectors and `[lead] allow`. It can't edit the record, its briefing or its settings, which sit in `lead/` in workshop's state folder.
- Its spend is logged as `spent` on the workstream's first ticket, under `workstream-lead`. The cap, `on ... <usd>` (a number over 0, default 5), counts only that spend, and a new claim of the ticket doesn't reset it. A refused start says what was spent and the cap, and raising the cap lets it start. The cap blocks starts only: an open session can pass it. Its spend is shown with the ticket's but isn't in the run's `max_usd`, and it isn't in the lead agent's or reconcile's `daily_usd`.
- It doesn't start while the throttle holds new tickets or steps, and gives the throttle's reason. Opening it again goes to the session that's open, whatever the hold or the cap. A session is found through its pane: one gone lets a new start, and one herdr can't answer for blocks it.

### Talk to the lead

`L` on the board opens a Lead tab beside the board, with a Claude session to talk to. Ask it what is going on, what to do next or to fix a stuck run. It reads the state and runs `workshop` commands for you, and asks before it merges, posts or touches preprod or prod. `workshop lead` and the herdr action do the same. A second press goes back to the tab. Closing it loses nothing: the next one picks up the last talk. The first time, Claude asks you to trust the folder.

Its rules are in `lead-chat.md` in the plugin. Workshop writes them to `~/.local/state/workshop/lead/CLAUDE.md` each time the tab opens. It runs on Opus, in your own permission mode, with the same deny list. It has no connectors unless `[lead] mcp` names them, by URL or by name as a step's `mcp` does. `[lead] allow` lifts deny rules for it: each phrase, such as `gh pr merge` or `git restore`, lifts every rule that holds it. Reopen the tab after a change. It gets all of their tools, writes included, and they stay after a resume. It reads workshop's state and config folders and `~/.herdr/worktrees`.

## Temp files

An agent's scratchpad, `<temp>/claude-<uid>/s/<id>/scratchpad`, can hold a build, a `node_modules` copy and downloaded browser libraries: up to 300,000 files, which on a `/tmp` held in memory run it out of inodes. When a run ends, whether it merged, closed or was dropped, workshop removes the scratchpads of its own agents, including those of its talks and of the agents that ran in its after-merge checkout. It finds them from the transcripts: a session counts when any of its environment notes lists the run's folder (from `--add-dir`), so a session you started yourself in the worktree, and the sessions of another run on the same checkout, keep theirs. It removes only a folder under a `claude-<uid>/s/<id>` of your own in the temp folder, once symlinks are resolved. The folder is moved aside at once and deleted in the background, so a tick isn't held up. A failure shows as a `check_failed` event and never stops the run ending. A dropped run still keeps its worktree, branch and workspace. Runs that ended before this are not cleaned: remove their scratchpads by hand. Set `CLAUDE_CODE_TMPDIR` in the `env` of `~/.claude/settings.json` to put them on disk. The tests clear `workshop-tests-*` folders more than a day old from their temp folder when they start, as a killed run leaves them, including one that holds a folder with no permissions. A root it can't remove is named on stderr, and the tests still start.

## Concluding a stopped run

A stopped run always has a way out: `a` or `d` on the board, or from the terminal or the ticket:

| Terminal | Your own ticket comment | Does |
|---|---|---|
| `workshop retry` | `/ai retry [note]`, or any plain comment | Runs the step again, with your note as guidance |
| `workshop pass` | `/ai pass [note]` | Takes the step as good enough, even over a reviewer, and moves on. Parked or waiting agent and command steps, and a `ci` step that stopped while watching checks |
| `workshop drop` | `/ai drop [reason]`, or close the ticket | Ends the run. It moves to Done lately as `dropped` |

At a budget stop (see Cost) the step has finished, so `pass` takes its result and the run carries on as the step's verdict says: a review that asked for changes still goes back. `retry`, or a plain comment, runs the step again with your note. Either buys the run another `max_usd`, and so does answering with `workshop answer`.

Terminal actions happen at once. Comments made on the ticket itself are read on the next `tick` or `workshop refresh`, because nothing tells workshop about them sooner. Everything leaves a comment, so the ticket holds the full history. Guidance from a person gives the step a fresh set of review rounds, and every step can read it. `/ai` follows `comment_prefix`. Only your own unedited comment counts, and gates still need `approve` or `reject` from the terminal.

## A ticket that keeps failing

After 3 runs of a ticket in a row that stopped as `fix`, or that workshop dropped, workshop labels it `<label>-quarantined` (`ai-quarantined` with the default label) and tells you once, with why each run stopped. A run starts when the ticket is claimed, by `workshop start` or `--restart`, so one that's retried and stops again counts once. A run that finishes resets the count. One you drop doesn't count, and neither does a stop as `decide`, or one your no at a gate caused. If the run that reached the limit is later dropped by you or finishes, the label comes off again.

`workshop start`, `--restart` included, refuses a quarantined ticket. Remove the label to let it run again: the count starts over. `workshop start <repo> <key> --override` runs it with the label on. Markdown intents have no labels, so nothing is refused there: you're told, and the file stays claimed. Set `quarantine_after` in the repo's table for another number, or 0 to turn it off. `workshop doctor` lists the quarantined tickets.

## Deploy

A branch is an environment: a merge to `main` or `master` is prod, and to `dev` or `preprod` is preprod. `environments` on a repo replaces that list. A merge to any other branch lands the run as before.

A merge to preprod takes the run's worktree, moves the ticket to its `preprod` state, and keeps the ticket open. Each tick then checks whether the PR has reached prod, first by its merge commit, then, for repos that squash on the way, by whether its changes apply in reverse to prod's tree. A merge to prod lands the run and closes the ticket, and the run shows as `in prod`. On Jira, `moves` can name a status for `preprod`.

`M` on the board merges your PR, from its row or its run, once you confirm. The question shows the head commit, and only that commit, or workshop's own update of it, merges: a push in between refuses it, and the board asks once more at the new head. It takes the first method the repo allows: squash, then a merge commit, then a rebase. It merges only an approved PR, unless the repo's table sets `merge = "admin"`. Then it merges with GitHub's admin override, and the card says so before you confirm. Either way it refuses while a check fails or still runs, or while a review thread is open, since the override skips the rules of GitHub. GitHub merges a stacked PR only through its async API, which `M` uses for one. `M` on a PR in a stack merges every PR below it too, one commit each. GitHub then moves the rest onto the base. Branch protection lets an admin through without asking. Where a ruleset blocks the merge, `M` asks GitHub to bypass it, which GitHub allows only on the bottom PR of a stack. However a PR merges, the event log records who merged it and whether it was approved. A merge with no approval shows in the recent events, and `workshop stats` counts them for each repo.

**A fix run on the PR.** Where workshop updates a PR while a fix is on it, the fix's `ci` step knows the update by its parents, the head workshop updated and the base it merged in. Before the fix has pushed, it merges the new head into the fix and pushes. Where that merge fails, such as on a conflict, nothing is pushed and the run stops, saying what to run. After the push, it moves its checkout to the new head, starts the `ci` command again on a draft, and watches that commit's checks. A head with anything else in it stops the run as someone else's push, before the fix's push or after. There, the board offers to go on from the PR's head (`workshop answer`) or to pass the step (`workshop pass`), and the lead agent leaves it to you. Passing before the push pushes nothing: the fix's commit stays on the local branch, and the run still ends `green`, though nothing was checked. A PR's recorded updates are forgotten once it has merged or closed.

**Drafts.** A merge you ask for on a draft, with `workshop merge` or by approving a card's listed PRs (`merge-listed`), is your go to leave draft. Workshop marks the PR ready, then merges it or brings it up to date like any other. Some checks start only when a PR leaves draft, so an up-to-date one waits up to 90 seconds for them. Where one starts, the merge waits and the tick finishes it, as for an updated branch below, and it merges once the checks pass. Where none shows, it merges then. A draft behind its base doesn't get this wait, so such a check ran on the commit before the update. Where marking it ready fails, the merge stops there and says why, with no update and no wait for checks. A push since the commit you were shown is refused first, and the PR stays a draft. A refusal for any other reason, such as an open thread, comes after, so the PR has left draft by then.

**Checks against the current base.** PRs that each pass CI alone can break the base together, so `M`, `workshop merge` and `merge-listed` merge only a PR whose checks ran with the base's current head in its branch. A PR behind its base isn't merged then. Workshop has GitHub merge the base into its branch, never rebasing, and the detail on the board shows `Merging once checks pass`. The tick finishes it, so this needs the tick timer: see Running it on a schedule.

- **Your go carries over** to that update without asking again, only where its parents are exactly the commit that was updated and the base commit merged in. It adds nothing but what has already landed on the base. Any other commit is someone's push, and refuses the merge.
- **A conflict** is never merged. Run `workshop fix-conflict <url>`, then `M` again at the new head. Where `watch` is on, the next tick starts the fix itself.
- **It merges** once none of the update's checks is running or failed. Those that start on the update count, and so do the ones the base's rulesets or branch protection require, started or not. Once 90 seconds have passed since the update, an earlier check that hasn't started and isn't required, such as one that only runs when a PR is marked ready or labelled, doesn't hold the merge. Where the approved commit had checks, it keeps waiting until at least one of them is on the update, however many others are. Where workshop can't read what's required, it waits for every earlier check. The wait is given up after 60 minutes, and you're told. All the other rules of `M` are checked again when it merges.
- **It's given up, and you're told,** where a check fails, the checks take over an hour, GitHub doesn't update the branch, someone pushes, or the base has moved again after three updates. A failing PR keeps its red checks for `fix-ci` or the watch.
- **Where the repo dismisses approvals on a push,** the update costs the PR its approval, so approve it again on GitHub, then `M`. `merge-listed` approves it again itself. A repo with `merge = "admin"` isn't affected.
- **The checkout of the run** doesn't have GitHub's update until you pull there.
- **A stack** is checked layer by layer, as `M` merges every open PR below yours with it. Each one below is compared with its own base, the bottom one with the stack's. Where one is behind, nothing merges or updates, and the refusal names it. `M` on that PR, or `workshop merge <url>`, brings it up to date, then merges it and any below it once its checks pass. Then `M` again merges the rest, so such a stack lands a step at a time.

Some checks can only run once a PR has merged, such as reading the runs a change to the Dependabot config starts. A PR lists them under an `After merge` heading, or in checklist items that start with "After merge". On the first merge, into preprod or prod, the run gains an `after-merge` step. A fresh Sonnet runs each check from a new checkout of the base. Where a check fails and the fix is a file change, it pushes the fix on a branch of its own, and workshop opens that as a draft PR when the step ends. `PASS` sends the run on to wait for prod as before. `LATER` runs the step again in 6 hours, up to three times, and frees its slot meanwhile. `FAILED` stops the run for you, with the report.

If the PR or the ticket's design has a `Release steps` heading, the run stops at a `release` gate once it's in prod, with the steps in `release.md`. `workshop approve` says they're done and lands it. Where the steps or a check left after the merge wait on data, such as a backfill, answer `Waiting on data`. The run moves to With people as `waiting`, the ticket stays open, and the row still opens the report. Answer the gate again once the data is in.

## Maintain

Sweeps are scheduled looks at a repo that keep the backlog full and tidy. Set them per repo with `sweeps = { deps = "weekly", docs = "monthly" }`. A tick starts one when it's due, behind the same limits and `max_active` as tickets, so they need the timer on. `manual` instead of a cadence makes one you only run yourself. Enter on a sweep on Operate, or `workshop sweep <repo> <name>`, runs one now.

| Sweep | Looks at |
|---|---|
| `deps` | Dependabot alerts and PRs, and lock files |
| `docs` | Where the docs and the code disagree |
| `backlog` | Tickets done, duplicated, overtaken or too vague |
| `logs` | Output of the repo's `logs` command under `[repos.<name>.commands]`, for repeating or growing failures. Without one it proposes nothing |
| `learn` | What keeps failing: review findings, failed `qa`, your rejections and people's comments on PRs, to propose the guard that would stop it |

The `learn` sweep turns what recurs into checks. Workshop, not the agent, works out what recurs over the last 90 days, under a key that stays the same from sweep to sweep: `review:<kind>:<file>` for `blocking` and `needs you` findings, `stop:<kind>` for why runs parked, and `qa:<file>` for failed `qa`. A finding, stop or failure that names none of these gives no key. A key counts once it shows on two PRs. The agent proposes at most one guard for it, the cheapest that enforces it: a lint rule, a test, a command in `qa`, a rule with a check in the [standards file](#changing-how-a-step-works), or, only with a reason why none of those fits, a prompt line. The ticket's `## Done when` asks for the failing test and the guard. Each key is proposed once: the ledger is the `correction` events in the [event log](../../docs/reference/events.md). A key waiting for you, approved and not landed, or landed, isn't proposed again. A ticket closed or dropped before its guard merges, or a run on it you drop, releases its key, which then comes back only after it shows on two PRs again, as a rejected one does. One you rejected comes back only after it shows on two PRs again, and a sweep you drop releases its keys. `workshop stats` lists those still open. The sweep can also file a ticket to delete a rule nothing has matched in 90 days or you keep overruling. It can also propose a standing decision, to add or to delete, which is the one thing written on your go rather than filed as a ticket: into the `workflow.md` in use, which the card names, saying where that's the one every repo reads. With no `workflow.md`, or where a line to delete isn't there, the sweep says it left it alone, and why. So does a line your guidance had the agent rewrite, as you weren't shown it, with the line to add by hand. Workshop gathers the last 90 days of rounds into the run's folder, from what it kept: a PR you answered by hand, with no reply run, isn't in it. Each report is copied there whole, and `rounds.md` and `rounds-earlier.md` index the copies. It counts a ticket's preparing, delivery, fixes and replies as one PR, and counts a review of someone else's PR only once you've posted it. It checks each proposal against its key or the runs it cites, drops one they don't back without asking, logged as `not_asked`, and lists the runs on the card and in the ticket. After your guidance only what the agent changed or added is checked again, and an approved proposal the agent changed is never dropped: if its rewrite isn't backed, the sweep stops and says why. One the rework added that you approve, and that isn't backed, is skipped, and the sweep lists it as left alone, with its reason. A rule nothing matched has no runs to cite, so it's asked only once workshop's log goes back 90 days.

Any `sweep-<name>` pipeline works, so a repo can add its own. `learns = true` on its proposing step gathers the rounds and checks what's cited, as for `learn`. What a sweep reaches is set by the repo's table: see [the workflow](../../docs/reference/workflow.md).

A sweep is a run in its own read-only checkout. It proposes tickets to create, close or comment on, then asks about them one at a time, unless there's nothing to say. Nothing changes until you've answered them all. Each one offers do it or skip it, or your own words as guidance. Then a fresh agent acts on your guidance and it all goes ahead, with no second ask unless the agent has a real question. What it writes from your guidance isn't shown to you first. Skipped ones are remembered, so the next sweep won't ask again. Sweeps never add the delivery label, and can't touch a queued ticket or one with a run that's still going. Nor can they touch one that's closed or claimed. Queued tickets show in a sweep's list of open tickets, marked as queued, so it doesn't propose them again. The board says what a sweep left alone, and why. On Jira, `[jira]` needs `project` to create and `moves.dropped` to close.

## Backlog

Each `tick` and `workshop refresh` saves open tickets to `~/.local/state/workshop/board.json`, sorted by label: none is `new`, then `planned`, `designed`, and the delivery label is `queued`. `[backlog]` renames the first two, the [size labels](#backlog) with `small`, `medium` and `large`, and the risk labels with `low_risk`, `medium_risk` and `high_risk`. Claimed tickets leave the list. On Jira the repo's label sets the scope, so a ticket without it doesn't show. A source that fails keeps its last good list and records the error, also where it's one of [several](#several-sources). Polling makes API calls but uses no tokens.

`p` on the Backlog tab, or `workshop prepare <key>`, starts Prepare, which gets a ticket ready before you queue it. Give it an idea instead of a ticket key and it creates the ticket from your words first, using the first sentence as the title. With several repos, the key asks which one first, and the command takes `repo/` in front. It runs in its own read-only checkout, shows on the Delivery tab, and takes no `max_active` slot.

`p` first asks the size of a new ticket, then its risk (low, medium or high). The two pick the ticket's [profile cell](#pipelines), whose `prepare` sets how much preparing it gets. At low and medium risk that goes by size:

| Size | What happens | Flag |
|---|---|---|
| S | No talk and no agent. The ticket goes straight to `designed` and to the end of the queue, and delivery's `tasks` step is its plan | `--small` |
| M | One talk over requirements and design together, on Sonnet. Your yes writes it under `Design`, adds `designed` and settles the queue. A repo can swap the talk for [a draft you mark up](#a-draft-instead-of-the-talk) | `--medium` |
| L | The two talks below | `--large` |

At high risk, an S ticket gets M's one talk, and an M ticket gets L's two. A repo with its own `pipeline` skips the table and is prepared by size alone.

The suggested size is the first option, so Enter takes it. It comes from the ticket's size label, `size-s`, `size-m` or `size-l`, or else from one Haiku read of the ticket with no tools, which `workshop size <key or idea>` makes for the board. If that read fails, M is first. The risk is suggested the same way, from the labels `risk-low`, `risk-medium` and `risk-high` or a second Haiku read of the title and body, and with neither, low is first. `workshop prepare <key>` takes a flag for each, such as `--small --high-risk`, and without one uses the label, else L and low. What you choose becomes the ticket's labels, so you can also set them by hand beforehand. `[backlog]` renames the risk labels with `low_risk`, `medium_risk` and `high_risk`. A ticket past new or queued isn't asked, and a flag on one is refused. A folder of intent files has no labels, so delivery reads its size and risk from the log alone.

For a ticket that gets two talks:

1. A fresh agent grills you on the requirements, one question at a time, in the `prep-<key>` workspace. `g` on the board goes there. `your turn` means it's waiting for you, which is normal, so there's no time limit.
2. When nothing's left to ask it plays back a summary. Your yes there writes it to the ticket and adds `planned`, with nothing to approve on the board. Changes go back into the same talk.
3. The run ends there and takes its checkout, and a notification says so. The design is a separate talk, for when you're ready.
4. `p` again with the ticket's number starts the next stage it hasn't reached. A fresh agent, which knows only what was written, does the same for the design, and your yes adds `designed`.
5. The design talk ends by asking if it's ready for the queue, and if others are queued, where it goes among them. Your answer adds the delivery label and sets its place. On Jira it also assigns an unassigned ticket to you, as delivery only picks up yours; one assigned to someone else stays theirs. No is fine: it stays `designed`, for you to read. `p` on a designed or queued ticket has a short talk about just that, to queue it, move it or take it back out to `designed`. The order is kept in `queue.json`, shown first to last on the Backlog, and with no place a ticket goes last, oldest first. Starting Prepare takes you straight to the agent.

Nothing but the size and risk labels, written once you've chosen both, reaches the ticket before your yes. Where the ticket needs no talk, your choice is that yes, so it also moves the ticket, labels it and queues it. Each go puts its section at the top of the ticket body, above a `## Original ticket` heading that keeps your text, and posts a `Signed off` comment. Delivery treats comments older than that as background. Running it again replaces those sections. A ticket with `planned` starts at the design, and one with `designed` starts over. Adding the delivery label by hand queues a ticket too. On Jira, workshop writes them in Jira's own markup, and turns sections written before as Markdown into it on the next go. Each report opens with a `### Summary`, a short map for a person. The ticket shows that summary, and the whole report goes on it as an attachment on Jira, or folded under the summary on GitHub. Delivery reads the attachment in full. With `[jira] estimate` naming a select field, such as `T-Shirt Size`, the design talk also agrees one of its choices, leaning pessimistic, and workshop sets it on your yes, before the write. An S ticket with no talk has nothing to agree it, so where the field is empty, workshop sets the first choice named S or Small before the move. A board with no such choice stops with the field and its choices, for you to fill it and run `workshop prepare` again. One ticket builds one PR, so the design talk also agrees how the work splits. Where it needs more than one PR, your yes leaves the first on this ticket and files a ticket for each of the rest, in build order, each blocked by the one before. A PR that needs none of the code before it is marked `alone`, and its ticket has no blocker, so it starts at once. The talk also agrees which files each PR owns, on lines such as `OWNS: 2 src/board.py tests/board/`: files, or folders ending in `/`, and no globs. Where two PRs that can run at the same time own the same path, your yes stops before anything is written and names both PRs and the path. Fix the `OWNS:` lines in the report, or drop `| alone` from one of the two, then retry. A malformed line stops it the same way, and a PR with no `OWNS:` line is left unchecked. Each ticket says which files its PR plans to change, as a plan and not a limit, with the first PR's on this ticket. A talk that writes no `section`, such as the queue's, isn't asked about the split. Each new ticket takes this one's labels, parent and assignee and, on Jira, the same attachments. It also takes its agreed size as its size label, so it gets its own [profile cell](#pipelines) and budget. Without `[jira] estimate`, or where its field offers no choices on the ticket, the talk agrees S, M or L for each PR, which only picks the label. Otherwise it agrees one of the field's choices, and a choice named S or Small, M or Medium, or L or Large gives that size label, with X-Small counted as S and X-Large as L. Any other choice, or none, leaves the label copied from this ticket. The first PR stays on this ticket, which keeps the size chosen at prepare. Delivery starts one only once the ticket before it has merged, or once its PR is open where the repo sets `stack = true`. Queueing this ticket queues them all. `prepare_pipeline` on a repo names a different pipeline, and `medium_pipeline` one for the single talk. A repo with its own `prepare_pipeline` still gets workshop's M talk unless it sets `medium_pipeline`. What this says of the design talk holds for the M talk too. A gate's `ask` is the question it puts to you, shown with the report on the board. `go` names its first option, and `change` the line for your own words. A step's `interactive = true` needs a `verdict`, which is how the engine knows you've agreed, and `section` and `label`, on that step or on a gate, set what it writes.

### A draft instead of the talk

`medium_pipeline = "prepare-draft"` on a repo prepares its M tickets without the questions one at a time. A fresh agent reads the ticket and the code, drafts the requirements and the design, and writes each open question where it matters, with its recommended answer. The draft is at most 12,000 characters and opens with a summary that says what was left out. It opens in the [annotate pane](https://github.com/plannotator/herdr-annotate) beside the agent. Mark it up in one sitting and send your notes from there. The agent revises it once, and again only if you ask. Your go in the agent's pane does what a talk's yes does: it writes the `Design` section, adds `designed` and settles the queue. Until then the draft and your notes stay in the run's folder, and the ticket is untouched. Where the pane can't open, the agent gives you the draft's path and takes your notes where it is. Where the draft shows it needs a talk, say `talk` in the agent's pane for the M talk, `grill-plan`, in the same run. `talk large` starts the requirements talk instead, for a draft that opens deep questions of design, and the design talk follows at the next `p`. The talk starts from the draft and your notes, and asks only what they left open or you disputed. The ticket stays untouched until the talk ends in a yes. `prepare_pipeline = "prepare-draft"` does the same for L, with no separate requirements sign-off. `workshop stats` shows what drafted, talked and drafted-then-talked tickets cost apart.

## PRs

The same poll saves your open PRs, PRs you're asked to review or have reviewed, and those merged in the last week, in one GitHub call. Each gets whose move it is. They come only from the repos set up in `[repos]`, matched on each checkout's `origin`, since those are the only PRs workshop can review, so a repo you add shows with nothing else to change. `[prs] search` replaces that, in GitHub search terms.

| Status | Needs you | With people |
|---|---|---|
| `review`: nobody has reviewed it yet | Theirs, when you're asked | Yours, or theirs when you're not asked |
| `changes`: something must change first, whoever raised it | Yours: changes requested, comments to address, CI failing | Theirs: waiting for fixes, new commits |
| `re-review`: it's been addressed | Yours, fixed, where `a` asks. Theirs, when they ask you | Yours, once requested |
| `approved`: ready to merge | Yours | Theirs, once you approved |

`merged` shows under Done lately. A push to someone's PR stays with them until they ask again, since it may be work in progress. Bots' reviews don't count.

## Run files

Briefs, reports and notes live in `~/.local/state/workshop/runs/<repo>--<key>/`, not in the repo, so they outlive the worktree. Each round's report, notes and replies are kept as `<name>-<n>`. On the board a file sits under the step that wrote it, the latest round shows, and `+n older` opens the earlier rounds in place. Only what the run started from and what people added sit with the ticket. Agents reach the folder through `--add-dir`. Each agent step is typed one line pointing at `prompt-<step>-<n>.md`, the full prompt for that round, a new file each round so an agent that keeps its session never mistakes it for one it has done. They stay off the board.

A step can set `output`, the file it writes, and `publish`: `pr` makes it the PR description and `ticket` posts it as a ticket comment.

## Cost

Each agent step records its turns, tokens, minutes and API-equivalent dollars, read from Claude Code's transcripts. It records its peak context too: the largest input to any one turn, cache writes and reads included, from the step's own sessions and not its subagents'. It's a token count, not a share of the model's window. A step's `done` event has the largest of its rounds, and a step that ran no agent has none. `workshop explain` shows them, the ticket gets the summary with the draft PR, and `workshop stats` adds them up across runs. On a subscription the dollars aren't a bill, they're for comparing steps. Prices live in `workshop/cost.py`, and a model not listed there shows as unpriced.

All of this comes from `~/.local/state/workshop/events.jsonl`, one JSON object a line. [docs/reference/events.md](../../docs/reference/events.md) lists each event and its fields, and workshop refuses to log one that isn't there or lacks a field it must have. For your own questions, use `jq` or DuckDB, such as `duckdb -c "select type, count(*) from read_json_auto('~/.local/state/workshop/events.jsonl') group by 1"`. A new event goes in `workshop/events.py`, then `cd plugins/workshop && python3 -m workshop.events > ../../docs/reference/events.md` rewrites the page.

`max_usd` in the config limits what one run spends, in the same dollars. Where it isn't set, a ticket delivery gets the budget of its profile cell (see Pipelines), and nothing else has one. Set it at the top level, or in a repo's table, which wins, with 0 turning it off for that repo. Either beats the cell's. Each run counts from when it was claimed, so `--restart` and a new sweep or re-review start at nothing. Preparing, reviews and sweeps are runs too, and a ticket's preparing has a budget of its own, which the table doesn't set. The lead agent's looks at a run count towards it. A [scorer's](#scorers) grades don't.

- At 80% you get one notification with the spend by step, and the run carries on.
- At 100% the run stops as `decide`, with the spend by step. `a` on the board offers to carry on with another `max_usd` or to run the step again, and `d` drops it. Raising `max_usd` applies to a run already going, from the next step it finishes.
- `budget_stop = false` turns that stop into a second notice, and the run carries on. A repo's table beats the top level.
- It's checked as each agent step finishes, so one long step can pass the budget before the run stops. A talk with you is never stopped, only noticed, and nor is a run after its last step.
- Some spend isn't seen: a step that times out or whose agent goes records none, unless a rule starts it again, and a model with no price counts as 0, which the breakdown marks `plus unpriced`.

The run's detail on the board shows its spend against the budget, and the sidebar shows the spend.

`workshop stats --share [--since <date>]` writes one JSON file of counts, rates, medians and money, to carry from one machine to another, such as from a work instance to the repo where trials are written up. `stats --json` can't be shared, as it names repos and tickets. The file holds no repo names, ticket keys, titles, branches, paths, URLs, people or free text: repos are `repo-1`, `repo-2` and so on, in the order they first appear in the log, and a step, model, sweep or scorer that workshop doesn't ship reads as `other`. It goes in `shares/` under the state folder, named by the day, and its path is printed. A second export on the same day replaces it. `--since` takes a day such as `2026-12-01`, in UTC, and counts that day: a ticket counts when it finished from then on, with all its spend, and stops, send-backs and the like by their own day. A `--since` that isn't a day, or comes without `--share`, is refused. **Read the file through before you share it**: a group with one ticket in it shows that ticket's cost. [docs/reference/field-stats.md](../../docs/reference/field-stats.md) explains each field and lists the exports that write-ups cite. Nothing is sent anywhere.

`workshop stats` also shows:

| Line | What it counts |
|---|---|
| First pass | Finished tickets where no step ran twice. A round that stopped to ask you something doesn't count |
| First pass by the machine | Finished tickets no step sent back on its own verdict, such as `ai-review`, `qa`, `ci` or `copilot`. Your feedback doesn't count against it |
| Sent back, by sender | Each time a step sent work back. `you` is your rejections at gates and the rework from your self-reviews, `--to` included. Per ticket divides by every ticket with agent rounds, counting sweeps and runs on a PR |
| Average cost per ticket | Delivery and preparing, shown apart, each over the tickets finished |
| Rounds per ticket | Agent rounds in delivery, per finished ticket. The lead agent's looks count, as do both halves of a round split by a question |
| Prepare cost by size | For each size, drafted tickets apart from talked ones and from drafts that became a talk, how many tickets, what preparing one cost on average, the size and risk reads included, and how many had a `tasks` step end `BLOCKED`. The size is the last chosen at `p` or `workshop prepare`. `unsized` is a ticket with preparing costs and no size chosen |
| Files outside a split's plan | Per split whose parts all have a count: the files its parts' PRs changed outside their `OWNS:` lines, added up, as the PRs were opened. The line gives the median and max over those splits, and is left out with none |
| Cost split by step | Rounds per ticket × tokens per round (in and out) × price per million tokens, so a change in spend shows as more rework, more context or a dearer price. The price also moves with how much is read from the cache |
| Cache writes by step | The share of input written to the 5-minute and the 1-hour cache |
| Setup tokens by step | The first turn's input of a new agent, before it has done anything, as an average before and after the trimmed launch, such as `12,310 after (4)` |
| Peak context by step | How full each step's context got: the median and the largest of its peaks, in input tokens, and how many times the step ended with one. A shared agent's step includes what it held from earlier steps |
| PR watch, GitHub calls per tick | For each repo that watches, the ticks with a watched PR, the GitHub reads the watch made per tick, and the ticks that fell back to single reads. Logged about hourly |
| Findings by kind, by model, by month | What became of the review's findings (see Pipelines): each outcome's count, the share fixed, which is how often the review was right, and the share disputed or dropped, which is its noise. By the model that raised them, and the month they were settled |
| Scores, by repo, by step model, by week | Each [scorer's](#scorers) grades: how many, how many passed and the mean score. The week is the ISO week the delivery finished |
| Why runs stopped | By kind: login, budget, watch, conflict, round cap, time limit, agent gone, question, Copilot, CI or other |
| Interventions per ticket | Each thing you do to a run: answer, retry, pass, drop, approve, reject, resume, talk, `--override`, a ticket run's `--restart`, and your self-review, once each time a draft is handed to you. Pushing fixes, marking ready or a rework counts only as that self-review, and only if it wasn't already counted. Posting, merging, keeping a decision, claiming, preparing and what you agree in a prepare talk don't count, nor does anything the lead agent or workshop does. Over the tickets with spend or an intervention since the first one was recorded |
| Where you stepped in | The five most frequent, by action and the step the run was at |
| Retried by rule, before reaching you | Stops a rule took and flaky checks it reran, by rule. It doesn't say whether the retry cleared them |
| Reviews skipped, nothing changed since they passed | Times a read-only step that passed, or can only say `READY`, was skipped in a delivery, by step. A skip logs no spend, so first-pass rates and rounds per ticket don't change |
| Median wait on you | From a run stopping, or handing you its draft, to the first thing you did about it, in your working hours. A stop that cleared without you isn't counted. A wait wholly out of hours counts as 0, so those are also counted apart |
| Shadow false approvals | Runs the [shadow verdict](#shadow-verdict) would have passed that you changed, each named. Fix these before relaxing any rule |
| Shadow verdict by source | Handovers and gates apart: how many were judged, matched you, were false approvals, or asked where you changed nothing. Changed is a rejection at a gate. At handover it's a rework, a PR closed or a run dropped before the merge, or a merge at another commit than the one judged |
| Interventions an automatic approval would have saved | Your approvals and self-reviews where the verdict passed, by what and step |
| Rated risk against what review found | For each [risk](#backlog) rated at prepare, the tickets compared with what `ai-review` rated the change it passed, and how many matched, were rated too low (review found more risk) or too high. Each ticket counts once, by its last passing review at handover, so after a rework that changed the scope, that's a different change from the one rated. `by default` is a ticket nobody rated, which ran as low. `Rated, not yet reviewed` has no rating from review to compare: it's still running, its review didn't pass or gave none, or its pipeline has no `ai-review` step. Tickets never rated aren't in it |
| Outcomes by month merged | One block for each month, in UTC, over the delivery PRs merged in it, so every line under it is about the same PRs. The first line has how many, and what each cost: delivering and preparing their tickets, and the fix and reply runs on them. A ticket that merged twice gives each round to the next merge after it, or else the last. Spend on tickets that never merged isn't in it |
| Merged unchanged | PRs whose code didn't change between the first handover and the merge, and the median lines changed in the rest. A rework you agreed counts as change. The handover is moved onto the base the PR ended on, so a rebase or a merge of the base counts as nothing. The shadow lines compare commits instead, so a merge of the base reads as changed there. Not measured is a PR where moving it conflicts, where git or the log couldn't say, or that merged before this was recorded. A binary file counts as 1 line |
| Lead time, medians | Wall clock: from the ticket being queued, or claimed where its source can't say, to the draft PR, to ready, to merged, and in all. Ready is the last time GitHub shows it marked ready, or else your marking it on the board. A PR missing one end of a leg is left out of that median |
| After merge | PRs whose `after-merge` checks failed, out of those that had checks, even if a later try passed. Then how many tickets were reopened, how many PRs a fix followed, and how many were reverted, each within 14 days of the merge |

Send-backs and stops count every run, finished or not. The cache split and setup tokens leave out chat checks, the lead agent's looks and rounds from before they were recorded. Peak context leaves out step ends from before 2026-12-16. Send-backs have only been recorded since 2026-11-08, so tickets from before then can look better on first pass by the machine. Interventions and waits have only been recorded since 2026-11-29, so a ticket already under way then counts only what you did afterwards.

For 14 days after a merge, a tick looks at most every 6 hours at what became of the PR, and logs `reverted`, `followed_up` or `reopened` once for each. A revert is a commit on the repo's `base` that names the merge commit or the PR, in the words git and GitHub write. A fix is another PR of the repo, merged in those days, that mentions the PR, or its GitHub ticket, and has `fix`, `bug`, `hotfix`, `bugfix`, `regression` or `revert` in its title, so one that mentions neither is missed. Reopened is a ticket seen open after it was seen closed, so a source that doesn't close a ticket on merge shows none. The latest month is still inside its 14 days, so its after-merge line can only get worse.

## Shadow verdict

At each gate and at handover, workshop logs whether an automatic approval would have passed a ticket's run or asked you, and why. Nothing acts on it. The handover shows only the diff's risk percentile against the repo's past runs, so the verdict doesn't colour yours. It passes a handover when no changed file is `never_auto`, the percentile is within the source's bar, 20 for a `deps`, `docs` or `backlog` sweep's ticket and 5 otherwise, and the AI reviewer rates the risk low, every part in a safe category, with confidence 8 or more. A gate has no diff, so there a sweep's ticket passes and yours asks. A ticket [sized](#backlog) M or L at prepare asks at handover too, as only S is a candidate, and one never sized is judged on the rest. The size is read from the log, so a label changed afterwards doesn't count, and the score doesn't change with it.

Files that set rules, check config, CI, auth, billing, migrations and workshop's own prompts and pipelines are always `never_auto`, and so is any file whose own or folder name holds `auth`, `login`, `session`, `permission`, `security`, `secret`, `crypto`, `jwt`, `oauth`, `token`, `password` or `credential`. Add your own rules in an `approvals.toml` beside the prompt folders: the first of `~/.config/workshop/repos/<repo>/`, `<repo>/.workshop/` and `~/.config/workshop/`. Every matching rule applies and the strictest wins, so a file can only tighten. `comments` is `never_auto` unless an `override` sets the bars a run must meet instead. Paths are globs from the repo's root, with `*` and `**`. A file that doesn't load means no pass.

```toml
[[rules]]
purpose = "Public API"
paths = ["src/api/**"]
verdict = "comments"
override = { percentile = 3, confidence = 9 }
```

### Auto-approve eligibility

`auto_approve = ["ticket", "deps"]` in a repo's table names the sources whose record you want judged for automatic approval: `ticket`, or a sweep's name. It's off by default, `workshop doctor` fails on any other value, and it's read only from your own `config.toml`, so a repo can't switch itself on. **Nothing acts on it yet.** `workshop stats` then says whether each source is eligible and why not. It takes all of:

- 20 judged shadow handovers, or 60 days in shadow with at least 10 judged
- at least 95% of them matched, counted as `stats` counts them, so a missed saving counts against it as a false approval does
- no reverted PR
- no rejection of yours at a gate

The record starts at the source's first shadow event. A revert or a rejection keeps the source ineligible until `workshop reset-auto <repo> <source>` starts the record again. Every agent is denied that command. `doctor` also warns for a repo with `auto_approve` on where marking a draft ready could merge it: GitHub allows auto-merge there, and the base needs one approval or none.

## Scorers

A scorer grades a sample of real deliveries against a rubric with a cheap model, so quality that drifts, or a repo that does worse than the others, shows in `workshop stats`. It only records a score: it never sends work back, stops a run, notifies you or writes to a ticket or PR. There are none until you add one:

```toml
[[scorers]]
name = "standards"
labels = { good = 1.0, fair = 0.5, poor = 0.0 }
pass_mark = 0.5
```

| Key | What it is | Default |
|---|---|---|
| `name` | What `stats` calls it. Each scorer needs its own | |
| `labels` | The labels it can give, each with a score. At least one must reach `pass_mark` and one fall short | |
| `pass_mark` | The score that passes | |
| `rubric` | A Markdown file, from the config's folder if the path is relative | The repo's [standards](#changing-how-a-step-works), as the build and review steps resolve them |
| `target` | A step's id, or `run` for the whole run | `run` |
| `sampling` | The percentage of deliveries graded | 20 |
| `max_usd` | The cost cap of one score, in API-equivalent dollars | 0.5 |
| `model` | The model that grades | `claude-haiku-5-5` |

Each tick decides once for every new delivery, at its first handover, whether each scorer takes it, then grades at most two, after its other work. A delivery that finished before the scorer's first tick is never graded, and sweeps, reviews, replies and CI and conflict fixes aren't either. While the usage limits hold new agent steps, a sampled delivery waits. The scorer gets the diff from the branch point to the handover, the ticket and each step's report, or just the target step's, with read-only tools and the run's folder. A long diff or report is cut. A run whose pipeline didn't run the target step isn't graded by that scorer.

A failed call, a reply that isn't one of the labels or a reached cap records no score and isn't tried again: the event log has `check_failed`. A grade the usage limit refuses is made after the reset. `workshop doctor` names a scorer whose config is wrong, and that one doesn't run. The spend shows as the `score` step in `stats`, and counts towards cost per ticket, but not towards a run's budget, rounds or first pass, and a run's own cost on the board and in `explain` leaves it out.

## Running it on a schedule

Nothing runs by itself by default: without a schedule, a run moves only on agent events or a `tick`, so held runs stay held and new tickets wait. A systemd user timer is installed but off. Turning it on means ready tickets start unattended:

```bash
workshop schedule 5m    # on, ticks now and then every 5 minutes. Run it again with a new value to change the frequency
workshop schedule off
workshop schedule       # shows on or off, and how often
journalctl --user -u workshop-tick.service
```

The frequency takes a number and `s`, `m`, `min` or `h`. A tick costs no tokens, so shorter only means tickets start, and held runs carry on, sooner. It's kept in a systemd drop-in, so reinstalling doesn't reset it. `off` clears it.

It only runs while the distro is up.
