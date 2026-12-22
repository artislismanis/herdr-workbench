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

`workshop stats` lists the counts, most first. `--json` has them under `denied`.

The count rests on how Claude Code words each denial. If a wording changes, its kind drops to zero with no error. A round that never ends logs nothing, such as in a dropped run. Calls by the Lead tab and its agents aren't counted.
