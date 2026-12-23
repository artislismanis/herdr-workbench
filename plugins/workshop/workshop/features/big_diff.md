# Big diffs

Reviewers miss faults in a big diff. Workshop flags a build that ends over 500 changed lines, before review. The flag itself never stops or reroutes the run.

## What counts

Lines added and lines deleted against the base both count, committed or not. Tests and docs count. Workshop counts a moved file twice. Binary files add nothing.

Workshop counts a build you pass by hand too.

These are left out:

- Files marked `linguist-generated` in `.gitattributes`. The mark is read from the commit the branch started at. A mark the branch adds does not count.
- Lockfiles, such as `uv.lock` or `package-lock.json`. `requirements.txt` counts, as people often write it by hand.

## The flag

- Workshop asks the builder once to explain the size under `## Departures`.
- A builder that wants a split asks you instead. The run then waits for your answer.
- The run card and the handover give the line count and the target.
- You get a notice when the flag goes up.
- Each build round that ends over the target logs `size_flagged`.

A later build round that ends at 500 lines or under clears the flag. A run with no build step is never counted.

The count needs git 2.40 or later. A count that fails logs `check_failed`, and the run goes on.
