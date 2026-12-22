## Denied calls

The prompt of each step tells the agent to stop and ask when a command is denied. It must not reach the same end another way. The Lead tab puts the same rule in the task of each agent it starts.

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
