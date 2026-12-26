# Reference

* [Board](board.md) - `prefix+shift+b` opens the board in a `workshop` workspace at the top of the list, and opening it costs no tokens or API calls.
* [Commands](commands.md) - Notes on the `workshop` commands, and the JSON the status commands print.
* [Cost and trust](cost-and-trust.md) - What a run costs, the shadow verdict, auto-approve eligibility and the scorers.
* [Events](events.md) - Where to read what each event in events.jsonl means and holds.
* [Feature pages](../../plugins/workshop/workshop/features/) - One page beside each feature's file.
* [Field stats](field-stats.md) - `workshop stats --share` writes the file this page explains, so numbers from a work instance can come here, where the trials cite them.
* [Glossary and ADRs](glossary-and-adrs.md) - A repo can keep what its design talks settle in two reviewed files: `docs/GLOSSARY.md` for terms, and short architecture decision records (ADRs) in `docs/adr/`.
* [Install](install.md) - The tools workshop needs, help with a failed step, and the flags, files and keys of `./install.sh`.
* [The Operator](lead-agent.md) - The Operator, what it keeps and proposes, reconcile on merge, follow-up work items, and talking to it.
* [Pipelines](pipelines.md) - The pipelines, their steps and what each step hands on.
* [Run files](run-files.md) - The `work-item.md`, reports and notes of each run live in `~/.local/state/workshop/runs/<repo>--<key>/`, not in the repo, so they outlive the worktree.
* [Safety](safety.md) - What workshop checks, what an agent is kept from, the token that can't act as you, and the limits.
* [Skill evals](skill-evals.md) - `.github/workflows/skill-evals.yml` runs the cases of `claude/skills/operate-workshop` and `claude/skills/workshop-config`, three times each.
* [Terms](terms.md) - The terms workshop uses, and what each means.
* [Work items](work-items.md) - Where work items come from, the backlog, drafts and PRs.
* [Workflow](workflow.md) - How work is meant to move through workshop, from an idea to production and back to the next idea, and what you do at each point.
