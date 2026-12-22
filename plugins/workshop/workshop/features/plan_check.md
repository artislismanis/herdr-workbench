## Plan check

The file hold lets two runs go on where their plans name different parts of one file. The plan check measures how right those plans were.

As a delivery opens its PR, workshop logs a `plan_checked` event. It holds the parts the plan named and the parts the branch changes. `missed` holds changes the plan did not name. `unused` holds names with no change. A new PR for the run logs it again. Rework on the same PR does not.

A changed part is one of these:

- A function, class or top-level name.
- A dict entry or a doc section.
- A function in a shell, JavaScript or TypeScript file.

A change to a class field counts as the class. Blank lines are left out. So are imports and comments outside any name. Any other line outside a name gives the bare path. So does a new, deleted, renamed or binary file. So does a file in a language workshop can't read.

## Clashes the hold let through

`workshop stats` counts them, and `--json` has them under `clashes`. A PR counts once, where all of these are true:

- Workshop started a conflict fix on it.
- Another run in the same repo changed one of its files and merged first.
- The two were being built at the same time.
- Their two plans shared nothing.

`wrong_list` counts those where a plan missed a change in a shared file. In the rest, neither plan did when its PR opened.

The count has gaps. A conflict you fix by hand logs nothing. Changes pushed after the PR opens are not checked. A run whose plan check failed is left out.
