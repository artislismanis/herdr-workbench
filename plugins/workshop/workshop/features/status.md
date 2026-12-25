# What workshop status prints

`workshop status` lists every run and each work item that did not start. It changes nothing.

A finished talk labelled `queued` stays listed until you run `workshop drop prep-<key>`. That drop writes nothing to the work item and keeps the files of the run. A queued work item stays in the queue, and the drop tells you.

The first word of a line says what it is about:

| Line | What it holds |
|---|---|
| The label of a run, such as `fix` or `decide` | The run and its step. Then why it stopped or waits, or its PR |
| `held` | A run that waits on the files of another, and for how long. On `new work items`, why none start |
| `unlanded` | A finished run whose PR the tick won't merge, and why |
| `kept` | A run that kept its worktree or branch, and why. Or a [test copy](leftovers.md#what-keeps-a-test-copy) that stays |
| `unpushed` | A reply or conflict run with commits not pushed. It gives the count, or says it can't count them |
| `suite` | What runs in the line for [full test suites](../../../../docs/reference/commands.md#this-machine) |
| `waits` | A `qa` step that waits in that line |
| `skipped` | A work item that didn't start, and why |

Three more lines count what waits for you. They are for proposed standing decisions, notes for siblings and follow-up work items. Each gives the command that lists them.

## JSON output

`workshop status --json` prints one object, for scripts:

- `runs`: each run, with [the fields of a run](../../../../docs/reference/commands.md#json-output).
- `held`: why no new work item starts, or empty.
- `skipped`: work item to the reason.
- `kept`: run to a line of text. The line starts with the path of the worktree. With no worktree, it starts with the branch.
- `unpushed`: run to a line of text.
- `suite`: the `command` that has the line for full test suites, its `folder`, `run` and `since`. It is empty where nothing has the line.
- `suite_waits`: each `qa` that waits in that line, with its `run` and `since`. `behind` is the run or folder that has the line, and `command` is what that one runs. Both are empty where nothing has it.
- `copies`: the folder of each [test copy](leftovers.md#test-copies) that stays, to the reason.
