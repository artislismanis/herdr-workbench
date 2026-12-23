## The question guard

An open question dialog stops the Lead tab until you answer. Runs go on, but nobody clears a stop or merges a PR. A hook in the Lead tab runs `workshop question-guard` before each dialog, and refuses it while a run is live. The refusal says to add the decision to [the list](asks.md#a-question-from-the-lead) with `workshop ask <file>`.

A run is live while its status is `running`, so one that is `parked`, `waiting` or `done` doesn't count. With no live run, the dialog opens.

The guard is on by default. To turn it off, set this in `config.toml`:

```toml
[lead]
block_questions = false
```

The Lead tab alone has this hook. Run agents, talks, workstream leads and your own sessions keep their dialogs.

### An error lets the dialog through

The dialog opens in each of these cases:

- The guard can't read the config or a run file.
- The installed `workshop` lacks the command.
- The guard runs past its time limit.

The hook ends in `|| exit 1`, as Claude Code refuses the tool on exit code 2. `workshop` exits with 2 on a command it doesn't know.
