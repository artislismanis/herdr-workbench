## The question guard

An open question dialog stops the Lead tab until you answer. Runs go on, but the Lead clears no stop and merges no PR.

A hook in the Lead tab runs `workshop question-guard` before each dialog. It refuses the dialog while a run is live. The refusal says to add the decision to [the list of open decisions](asks.md#a-question-from-the-lead) with `workshop ask <file>`.

A run is live while its status is `running`. A `parked`, `waiting` or `done` run doesn't count. With no live run, the dialog opens.

The guard is on by default. To turn it off, set this in `config.toml`:

```toml
[lead]
block_questions = false
```

The Lead tab alone has this hook. The agents of a run keep their dialogs. So do talks, workstream leads and your own sessions.

### An error lets the dialog through

The dialog opens in each of these cases:

- The guard can't read the config or a run file.
- The installed `workshop` lacks the command.
- The guard runs past its time limit.

The hook ends in `|| exit 1`, as Claude Code refuses the tool on exit code 2. `workshop` exits with 2 on a command it doesn't know.
