## The question guard

An open question dialog stops the Lead tab until you answer. Runs go on, but the Lead clears no stop and merges no PR.

A hook in the Lead tab runs `workshop question-guard` before each dialog. It refuses the dialog while a run is live. The refusal says to add the decision to [the list of open decisions](asks.md#a-question-from-the-lead) with `workshop ask <file>`.

A run is live while its status is `running`. A `parked`, `waiting` or `done` run doesn't count. With no live run, the dialog opens.

### One box opens while a run is live

The box for [a ticket to queue or a gate to settle](without_me.md#queueing-on-your-click-in-the-lead-chat) opens at any time. Each question in it must be about one of those. The hook checks that the box says what workshop reads. Where it doesn't, the refusal gives the right text.

The Lead waits while that box is open. Its rules say to open one only straight after your message, but nothing enforces that.

`workshop question-guard answered` runs after a box and saves the click. The Lead is refused both commands, and `[lead] allow` doesn't lift that.

The guard is on by default. To turn it off, set this in `config.toml`:

```toml
[lead]
block_questions = false
```

The checks on a box for a ticket or a gate stay on.

The Lead tab alone has this hook. The agents of a run keep their dialogs. So do talks, workstream leads and your own sessions.

### An error lets the dialog through

The dialog opens in each of these cases:

- The guard can't read the config or a run file.
- The installed `workshop` lacks the command.
- The guard runs past its time limit.

No click is saved from such a box. The hook ends in `|| exit 1`, as Claude Code refuses the tool on exit code 2. `workshop` exits with 2 on a command it doesn't know.
