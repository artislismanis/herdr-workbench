## Denied calls

The prompt of each step tells the agent not to do a denied command another way. Where the work can be finished without the command, the agent leaves it out, goes on and lists it in its report. It stops and asks only where the work can't be finished. It is told to name the tool. It says in words what the command was for and what denied it. It copies no value from the command or the message.

The Lead tab is told to review such a stop first and decide it. It takes it to you only where the risk and the effect are high. A change to a guard is one case. So is something git can't undo. It never tells the agent to get round the denial. It also puts the rule for agents, above, in the task of each agent it starts. These are instructions, so workshop doesn't enforce them.

One exception is a slip in a path. The agent can repeat the call with the full path to its own worktree or scratch folder. It says so in its report. A way named in your workflow choices or in the step prompt stays open.

At the end of each round, workshop logs a `denied` event for each denied call, subagents included. It holds the run, step, tool and kind of rule. It holds no text from the call.

| Kind | What denied it |
|---|---|
| `bash_rule` | A deny rule on a Bash command |
| `tool_rule` | A deny rule on another tool |
| `path_rule` | A deny rule on a path |
| `auto_mode` | The check of auto mode |
| `safety_check` | The built-in safety check of Claude Code |
| `guard` | The acting guard of workshop |

These aren't denials and aren't counted:

- A hook that asks for a step first, such as loading a skill
- A message that asks for the same call again
- A block by the hook of another plugin
- A command that failed by itself
- Output that quotes a denial

### What leaves the machine

A denied command can hold a token. Workshop keeps its text off tickets, PRs, published reports, notices and the event log.

- A question after a denial names the program and the rule, as in `curl`, denied by `Bash(curl *)`. The program is named only where the rule names it too. If no Bash rule matches, the line gives the kind of rule. Your home folder shows as `~`.
- The `refused` event holds the same lines. The `hidden_touched` event names a denied Bash call as `Bash` alone.
- After a denial, a question with no `Ask:` line isn't quoted. The ticket and the notice say that it's on the board.
- After a denial, workshop cleans text an agent wrote. It cuts each denied command, each line of it and anything like a token. Only commands of eight characters or more are matched. The body of a heredoc loses only what looks like a token.
- A stop never quotes the pane.

A short password on its own in a sentence isn't caught. Neither is a command the agent rewords. Commit messages and committed files aren't cleaned.

The pane of the agent has the full command, and stays open while the run waits.

### Counts

`workshop stats` lists the counts, most first. `--json` has them under `denied`.

The count rests on how Claude Code words each denial. If a wording changes, its kind drops to zero with no error. A round that never ends logs nothing, such as in a dropped run. Calls by the Lead tab and its agents aren't counted.
