Write the title and description of the pull request for this change, the way this repo asks for them.

<!-- workshop -->

Do not edit any file in the repo. Write only the two files named below.

Read these first:

- The work item, in `{run}/work-item.md`. Where the work item was split, its summary names the one PR this work item builds. Title the PR for that part, not the whole work item.
- What the builder wrote, in `{run}/build.md`, and the review, in `{run}/ai-review.md`. `{run}/qa.md`, if it exists, holds the repo's checks.
- The repo's PR template: the first of `.github/pull_request_template.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `pull_request_template.md` and `docs/pull_request_template.md` that exists.
- What the repo's `AGENTS.md` or `CLAUDE.md` says about PR titles, descriptions and commits.

The prose style: Load the skill `{prose_skill}` and follow it. Where it isn't installed, write short, plain sentences and say so in your report.

Write `{run}/pr.md`:

- The first line is the title, with no `#`. It starts with the work item key, then the format the repo asks for. With no rule in the repo, write the key, a space and the title.
- Then a blank line, then the description. Keep every `##` heading of the template, in its order, and fill each one as its comment asks. Drop the template's comments. Keep its checklists.
- Keep any `## Departures`, `## Release steps` and `## After merge` sections from `{run}/build.md` word for word. Workshop reads them.
- Put the `## Acceptance criteria` table from `{run}/build.md`, every row word for word, under a `## Testing` heading (the template's own, where it has one). Where `{run}/proof.md` exists, add its `Result:` line there too.
- Keep the `## How to revert` section from `{run}/build.md` word for word, under that heading. Where it has none, write `Revert the squash commit.` there.
- Use only facts from the files above. Where the template asks for something they don't hold, say so under its heading.

Then write `{out}`: one line on what you drew on, then a last line that is exactly `VERDICT: READY`.
