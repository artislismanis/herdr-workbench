## Plan check

The file hold lets two runs go on where their plans name different parts of one file. The plan check measures how right those plans were.

As a delivery opens its PR, workshop logs a `plan_checked` event. It holds the parts the plan named and the parts the branch changes. `missed` holds changes the plan did not name. `unused` holds names with no change. A new PR for the run logs it again. Rework on the same PR does not.

A changed part is one of these:

- A function, class or top-level name in Python.
- A dict entry in Python.
- A function in a `.sh`, `.bash`, `.zsh` or `.bats` file.
- A doc section in Markdown.

A change to a class field counts as the class. These are left out where they sit outside any name:

- Blank lines.
- Imports in Python, and a `source` or `.` command alone on its line in shell.
- Lines that hold only a `#` comment, in Python and shell. A `#!` first line is not one.

Any other line outside a name gives the bare path. So does a new, deleted, renamed or binary file, and a submodule. So does every file of another kind, and a script with no ending. [The `FILES:` line](../../../../docs/reference/pipelines.md) says how the hold reads a name in one.

## Clashes the hold let through

`workshop stats` counts them, and `--json` has them under `clashes`. A PR counts once, where all of these are true:

- Workshop started a conflict fix on it.
- Another run in the same repo changed one of its files and merged first.
- The two were being built at the same time.
- Their two plans shared nothing.

`wrong_list` counts those where a plan missed a change in a shared file. In the rest, neither plan did when its PR opened.

The count has gaps. A conflict you fix by hand logs nothing. Changes pushed after the PR opens are not checked. A run whose plan check failed is left out.
