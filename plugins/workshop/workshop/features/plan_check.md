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

A change to a class field counts as the class. A new field or method gives its own name, such as `Run.added`. A function inside a new method counts as that method. A new row of a top-level dict gives its own name too. [None of these holds a run](../../../../docs/reference/pipelines.md#pipelines) that names the class or dict. A new method can take the decorator or some lines of an old one. The old one then counts as changed too. A comment line inside a class counts as the class, even above a new field or method. In a dict it counts as the dict.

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
