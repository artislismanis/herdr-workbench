## Merges without a person

Each repo says which pull requests workshop merges with no go from you. The table goes in `config.toml`. Without it, every merge in that repo waits for you.

```toml
[lead]
act = ["merge"]

[repos.my-app.without_me]
merge = ["S-low", "S-medium", "M-low"]   # what workshop merges by itself
admin = ["S-low", "M-low"]               # of those, what skips a missing review
```

Each word is a size and a risk, from `S-low` to `L-high`. No word stands for every high risk, so list `S-high`, `M-high` and `L-high` one by one. Workshop won't start on an unknown word, or on one in `admin` that `merge` leaves out. Where `[lead] act` leaves out `merge`, these merges are off in every repo. `workshop doctor` prints what each repo allows.

### The rules for a merge without you

- The ticket has a size and a risk, from its labels or from `prepare`. The highest of each counts. The rating at the start of the run can raise them. It never fills in a missing one.
- That size and risk are in `merge`.
- Nobody is still waiting for changes they requested. `admin` never skips that.
- Someone approved the PR, if the branch rules need a review. `admin` skips this for what it lists. Where workshop can't read the branch rules, the merge waits for you.
- Each check the base needs has passed. Where workshop can't read which ones those are, the merge waits for you too.

A failed check stops every merge, needed by the base or not. A merge that waited for checks goes through these rules again at the end. A run on a pipeline of the repo keeps no rating from its start. The labels and `prepare` alone count there.

### A PR with no run

Some PRs come from no run of a ticket. Workshop rates such a PR by the tickets GitHub says it closes. With more than one, the highest size and the highest risk count. The merge waits for you where the PR:

- Closes no ticket.
- Closes a ticket that lacks a size or a risk.
- Closes a ticket in another repo, or more than 50 tickets.
- Has an author who isn't an owner, member or collaborator of the repo.

### A PR in a stack

A merge in a stack on GitHub also merges each open PR below it. Each of those has to pass the rules above. None can be a draft or have an open thread. The branch under the whole stack sets which checks and reviews the merge needs. `admin` skips a missing review only where it lists the size and risk of each of those PRs.

Workshop merges a stack it built itself from the bottom, one PR at a time.

### How workshop knows a merge is yours

A merge is yours where you press a key on the board. It is yours too where you type the command in a terminal. Workshop looks for `CLAUDECODE`, which Claude Code sets in each shell it runs. A command with that mark counts as from the lead. The same goes for one the timer runs. It also goes for one from a script with no terminal, such as a cron job.

Your own merge needs no table, unless workshop fixes a conflict in it first. A separate setting, `merge = "admin"` under `[repos.my-app]`, lets your own merges skip a missing review. It isn't part of the `without_me` table. The Lead tab can't merge past the table, even on your word. Press `M` on the board, or run `workshop merge <url>` in your own terminal.

### Limits of the guard

The settings of the Lead tab refuse the merge commands of `gh`. They refuse the usual ways to pass for a person too. Those rules match the text of a command, which guards against mistakes. They don't hold against a script. Nor do they hold against a command sent to another pane or to the board.

- `[lead] allow` lifts a rule where you ask it to, such as the one on merges by `gh`.
- The Lead tab can rate tickets, so a wrong label can let a merge through.
- An agent you start outside workshop has none of these rules.

### A conflict fix cancels your `M` unless the table allows the merge

This applies where `[lead] act` has `merge`. You press `M`, then workshop fixes a conflict in the PR. You haven't seen that code, so your `M` doesn't cover it. Workshop merges it only where `merge` in the table lists its size and risk. Otherwise it tells you, and you press `M` again on the new commit. That second press needs no table. With `fix` in `act` too, `M` on a conflict starts the fix where the table allows the merge.
