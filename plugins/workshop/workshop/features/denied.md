## Denied calls

An agent whose command is denied stops and asks. It doesn't reach the same end another way. One exception is a slip in a path: it can repeat the call with the full path to its own worktree or scratch folder, and says so in its report. The prompt of each step says this, and the Lead tab puts it in the task of each agent it starts. A way your workflow choices or the prompt of the step already name stays open.

At the end of each round, workshop logs one `denied` event for each call a rule denied, subagents included. It holds the run, the step, the tool and the kind of rule, and no text from the call:

| Kind | What denied it |
|---|---|
| `bash_rule` | A deny rule on a Bash command |
| `tool_rule` | A deny rule on another tool |
| `path_rule` | A deny rule on a path |
| `auto_mode` | The check of auto mode |
| `safety_check` | The built-in safety check of Claude Code |
| `guard` | The acting guard of workshop |

A hook that asks for a step first, such as loading a skill, is no denial and isn't counted. Nor is a block by the hook of another plugin, a command that failed by itself, or output that quotes a denial.

`workshop stats` lists the count for each kind, tool and step, most first. `--json` has them under `denied`.

The count rests on the wordings of Claude Code. Where one changes, its kind drops to zero with no error. A round that never ends, such as in a dropped run, logs nothing. Calls of the Lead tab and the agents it starts aren't counted.
