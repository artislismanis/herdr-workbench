# Workshop

Turns a work item from GitHub, Jira or a Markdown intent into a self-reviewed draft PR. It runs as a herdr plugin, with one agent per work item in its own worktree. Standard library Python, no daemon: each run is a state file, and `tick` or an agent event moves it on. For how to work with it day to day, see [the workflow](../../docs/reference/workflow.md).

## Set up

Ask Claude to set up workshop's config: the `workshop-config` skill asks the critical questions one at a time and writes the file. Run it again to remove old `advisor` settings from `config.toml` and your pipeline files. Or copy `config.example.toml` to `~/.config/workshop/config.toml`, `chmod 600` it, and add your repos. Then:

```bash
cd <repo> && claude     # accept folder trust once per clone; its worktrees inherit it
workshop doctor         # checks tools, logins and repos, launches a real agent, and probes each model
workshop doctor --no-launch --probe   # starts one agent as a builder's step does, for one small haiku turn
```

Each run gives its agent a folder of its own under `~/.local/state/workshop/runs`. Claude Code asks before it trusts a folder added that way, and the question stops a run nobody is watching. The install trusts that parent folder once, and `workshop doctor` checks it. It also checks that each repo's checkout, or a folder above it, is trusted, as an untrusted one stops the run's first agent at the same question. Where it isn't, `cd` there, run `claude`, accept, then `/exit`. A run stopped at that prompt says so, with the checkout's path, and a retry after you accept closes the blocked agent's pane and starts a new one. Doctor only reads Claude Code's config, and never trusts a folder for you.

## Where the rest is

| Page | Sections |
|---|---|
| [Review a PR](../../docs/how-to/review-a-pr.md) | Reviewing a PR · Answering comments on your PR · Fixing CI on your PR · Keeping a PR green |
| [Send work back](../../docs/how-to/send-work-back.md) | Sending work back · Concluding a stopped run · A work item that keeps failing |
| [Write a qa command](../../docs/how-to/write-a-qa-command.md) | Writing a qa command |
| [Change a pipeline](../../docs/how-to/change-a-pipeline.md) | Your own pipelines and step files · Changing a pipeline · Changing how a step works |
| [Deploy](../../docs/how-to/deploy.md) | Deploy |
| [Run an experiment](../../docs/how-to/run-an-experiment.md) | Write it down first · Test agent output offline · Test in the field · Stop when more stops helping · Record the result |
| [Run on a schedule](../../docs/how-to/run-on-a-schedule.md) | Running it on a schedule · Maintain |
| [Connect chat](../../docs/how-to/connect-chat.md) | Chat |
| [Commands](../../docs/reference/commands.md) | Commands · JSON output |
| [Pipelines](../../docs/reference/pipelines.md) | Pipelines · Analysis work items · A floor for one work item · Tests for blocking findings |
| [Safety](../../docs/reference/safety.md) | Safety · What an agent is kept from · A token that can't act as you · Limits |
| [Work items](../../docs/reference/work-items.md) | Work items · Several sources · Backlog · A draft instead of the talk · PRs |
| [Board](../../docs/reference/board.md) | Board |
| [The Operator](../../docs/reference/lead-agent.md) | The Operator · What it keeps, and what it proposes · Reconcile on merge · Talk to the Principal |
| [The lines that make a finding block](workshop/features/blocking_lines.md) | The three lines and the four faults that always block · What workshop turns into a note |
| [The check of pre-existing findings](workshop/features/pre_existing.md) | The first rule that fits decides · The `Breaks:` line · The two runs of a test · The work item for an old fault · Which lines `git blame` checks · Three answers: old, touched or unchecked |
| [Odd cases and causes](workshop/features/odd_cases.md) | The list the planner reads · What caused a finding · Compare before and after |
| [When two plans clash](workshop/features/plan_clash.md) | The plans it compares · Who picks the rule · A new pair of rules is a new clash · What counts as high · The log |
| [Overlap log](workshop/features/overlap_log.md) | What counts as shared · Figures in `workshop stats` · What it misses |
| [The reviewer panel](workshop/features/panel.md) | `reviewers` and `reviewer_models` |
| [What focus says](workshop/features/focus.md) | `workshop focus` and the `[focus]` settings |
| [The wait of a lead](workshop/features/lead_wait.md) | `workshop wait` · What wakes a lead · A fresh chat |
| [Rework that starts with no yes](workshop/features/own_rework.md) | Stops that need your yes · The rounds · Your pick on the card |
| [A pick at a gate](workshop/features/gate_pick.md) | The line on the card · The build starts, or the plan goes back · Your pick goes to the next agents · A work item that is being planned · Gates that take no pick as a yes |
| [A page the Principal publishes](workshop/features/published.md) | `lead = true` on a publisher · `workshop published` |
| [Diff rules](workshop/features/diff_rules.md) | Add a rule · Gate and refuse · What counts |
| [The decision log](workshop/features/audit.md) | What gets an entry · Who gave the answer · `workshop audit verify` |
| [Lead cost](workshop/features/lead_cost.md) | Lead cost per merged work item |
| [Pairs of hand-copied values](workshop/features/pairs.md) | `workshop pairs` and its map, `.workshop/pairs.toml` or `pairs.toml` in your config folder |
| [What happened since you last spoke](workshop/features/catch_up.md) | `workshop catch-up` and its JSON |
| [The `Shipped` tab](workshop/features/shipped.md) | What gets a line · Fields on a line · The digest |
| [The question first](workshop/features/question_first.md) | What the right side of the board opens with · Its keys · A stop a guard made · Clicks that count |
| [Effort ladder](workshop/features/ladder.md) | The model and effort a build or CI fix climbs to |
| [The check of a hidden test that fails twice](workshop/features/hidden_check.md) | A rewrite costs the builder nothing · One rewrite for each done line · Reasons that quote a test · What gets counted |
| [Cost and trust](../../docs/reference/cost-and-trust.md) | Cost · Shadow verdict · Auto-approve eligibility · Scorers |
| [Run files](../../docs/reference/run-files.md) | Run files · Temp files |
| [Glossary and ADRs](../../docs/reference/glossary-and-adrs.md) | Glossary and ADRs |
| [Terms](../../docs/reference/terms.md) | Terms |
