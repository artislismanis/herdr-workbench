## Plan check

The file hold lets two runs go on where their plans name different parts of one file. The plan check measures how right those plans were.

As a delivery opens its PR, workshop logs a `plan_checked` event. It holds the parts the plan named and the parts the branch changes. `missed` holds changes the plan did not name. `unused` holds names with no change. A new PR for the run logs it again. Rework on the same PR does not.

A changed part is one of these:

- A function, class or top-level name in Python.
- A dict entry in Python.
- A function in a plain `.sh`, `.bash`, `.zsh` or `.bats` file.
- A doc section in Markdown.

Workshop names functions in a shell file only where it is plain, both before and after the change. If not, the file gives its bare path. It is not plain where it has one of these:

- `<<` or `$'` anywhere, or a backtick outside a comment.
- A line that ends in a backslash or inside a quote.
- A quote or a second `(` inside `$( )`, or a `$( )` left open.
- A `#` straight after `;`, `&`, `|`, `(`, `)`, `<` or `>`.
- Text after a `}` that starts a line or follows a space, `;`, `&` or `)`.
- Nested functions.
- A function whose first line does not end in `{`, `()` or `}`.
- A function whose last line does not end in `}`.

A change to a class field counts as the class. A new field gives its own name, such as `Run.added`. A new row of a top-level dict gives its own name too. [Neither holds a run](../../../../docs/reference/pipelines.md#pipelines) that names the class or dict. A comment line inside a class counts as the class, even above a new field or method. In a dict it counts as the dict.

A method whose name is new to its class gives its own name where both of these are true. It then holds no run that names the class. A function inside it counts as the method.

- The class is at the top level of the file.
- The decorators and old members of the class are the same, in the same order. New fields and other new methods are fine.

If not, the new method counts as its class. Then a run that names any part of the class waits. Where an old member nests too deep for Python to compare, it counts as changed.

Workshop always skips blank lines. Outside any name, it also skips these:

- Imports in Python, and a `source` or `.` command alone on its line in shell.
- Lines that hold only a `#` comment, in Python and shell. A `#!` first line is not one.

Any other line outside a name gives the bare path. These give the bare path too:

- A new, deleted, renamed or binary file.
- A submodule.
- A file of any other kind, such as a script with no ending.

[The `FILES:` line](../../../../docs/reference/pipelines.md) says how the hold reads a part name.

## Clashes the hold let through

`workshop stats` counts them, and `--json` has them under `clashes`. A PR counts once, where all of these are true:

- Workshop started a conflict fix on it.
- Another run in the same repo changed one of its files and merged first.
- The two were being built at the same time.
- Their two plans shared nothing.

`wrong_list` counts those where a plan missed a change in a shared file. In the rest, neither plan did when its PR opened.

The count has gaps. A conflict you fix by hand logs nothing. Changes pushed after the PR opens are not checked. Where one plan adds to a class or dict the other names, no clash is counted. A run whose plan check failed is left out.
