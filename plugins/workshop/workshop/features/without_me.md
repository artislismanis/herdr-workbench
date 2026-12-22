## Merges without a person

Each repo says which pull requests workshop merges with no go from you. The table goes in `config.toml`. Without it, every merge in that repo waits for you.

```toml
[lead]
act = ["merge"]

[repos.my-app.without_me]
merge = ["S-low", "S-medium", "M-low"]   # what workshop merges by itself
admin = ["S-low", "M-low"]               # of those, what skips the review by someone else
```

Each word is a size and a risk, from `S-low` to `L-high`. Name each high one you want, as no word covers them all. Workshop won't start on an unknown word, or on one in `admin` that `merge` leaves out. `[lead] act` switches these merges off for every repo where it leaves out `merge`. `workshop doctor` prints what each repo allows.

### The rules for a merge without you

- The PR belongs to a run of a ticket. It is in no stack, as a merge there takes the lower PRs too.
- The ticket has a size and a risk. The highest of its labels, your choice at `prepare` and its rating at the start counts.
- That size and risk are in `merge`. Where `admin` leaves them out, the PR needs an approval. That holds even where the repo has `merge = "admin"`.
- Each check the base requires has passed. Neither list skips one, and a failed check stops every merge.
- A merge that waited for checks passes all of this again before it lands.

A run on a pipeline of the repo keeps no rating from its start. The labels and `prepare` alone count there.

### How workshop knows a merge is yours

A merge is yours where you press a key on the board. It is yours too where you type the command in a terminal. Workshop looks for `CLAUDECODE`, which Claude Code sets in each shell it runs. A command with that mark is the lead's. One with no terminal, such as a script or the timer, is the lead's too.

Your own merges work as they always have, with or without the table. `merge = "admin"` on the repo is for those alone. The Lead tab can't merge past the table, even on your word. Press `M` on the board, or run `workshop merge <url>` in your own terminal.

### Limits of the guard

The settings of the Lead tab refuse the merge commands of `gh`. They refuse the usual ways to pass for a person too. Those rules match the text of a command, which guards against mistakes. They don't hold against a script. Nor do they hold against a command sent to another pane or to the board.

- `[lead] allow` lifts a rule where you ask it to, such as the one on merges by `gh`.
- The Lead tab can rate tickets, so a wrong label can let a merge through.
- An agent you start outside workshop has none of these rules.

### Where you already use `merge` in `[lead] act`

A go of yours used to last through a conflict fix by workshop. The fix is code you haven't seen, so that merge needs the table too. Without it, your go ends and you're told. Press `M` again at the new head. With `fix` in `act` as well, `M` on a conflict starts the fix only where the table allows the merge.
