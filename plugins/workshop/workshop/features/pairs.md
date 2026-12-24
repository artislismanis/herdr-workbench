# Pairs of hand-copied values

People copy some values by hand from one file to another. Common ones are a route, a header name and an API version. `workshop pairs` fails when a branch changes one copy and leaves the other.

## The map

List each pair in `.workshop/pairs.toml`, in the repo that holds the files. To leave no file in the repo, use [a map in your config folder](#a-map-in-your-config-folder). Both take the same form:

```toml
[[pair]]
name = "users route"
sides = [
  { file = "api.py", pattern = '@app\.get\("([^"]+)"\)' },
  { file = "client.ts", pattern = 'fetch\("([^"]+)"\)' },
]
```

A pair has two sides. Use two pairs for three copies. Each path starts at the root of the repo.

The pattern is a Python regular expression. Its first group is the value, or the whole match where it has no group. `^` and `$` match at each line.

Anchor the pattern on the text around the value. A wide one also matches other text, so it fails good work. Don't match a secret. The command prints the values, and a report keeps them.

## A map in your config folder

This map is `~/.config/workshop/repos/<repo>/pairs.toml`. It can be a link to a file elsewhere. `WORKSHOP_REPOS` moves the `repos` folder.

`<repo>` is the folder name of the main checkout, also from a worktree. The rest of your files for a repo go by its name in `config.toml`. Where the two names differ, the map needs a folder of its own. For a worktree of a bare repo, `<repo>` is the name of the git folder. With no map in either place, the command prints both paths it tried.

With both maps, the command checks the pairs in both. Where a pair has the same name in both, yours wins. The command then skips the one in the repo, even a broken one.

## What passes and what fails

The command compares your files with the point where the branch left its base. Edits with no commit count too. A pattern can match more than once, so the command compares sets of values.

A pair fails if one side changed and the two sides differ. The output has both files. A pair passes in these cases:

- Neither side changed, even where the two differ.
- Both sides changed, even to different values.
- A change to one side made the two equal.
- A side had no value at the base, such as a new file.

A pair also fails if the command can't check it. Examples are a missing file, an ignored file and a path out of the repo. A pattern that finds no value fails too. A map that the command can't read fails as well, in either place. Each failure starts with the path of its map. With no pairs in either place, the command passes.

Git must also find a plain file at the base, or nothing. For a link git can't follow, put the real path in the map. Was the path a folder? Leave the pair out until the base has the file.

## The base

In the worktree of a run, the command uses the base of that run. For a stacked run, that is the layer below. Elsewhere it uses the default branch of `origin`. Name another with `workshop pairs --base <ref>`.

## Run it in qa

Add it to the `qa` of the repo in your config. A failed `qa` goes back to `implement`:

```toml
[repos.my-app.commands]
qa = ["npm run lint", "workshop pairs"]
```

It can also be a step of its own. Set `pairs = "workshop pairs"` in the same table. Then add the step to [a pipeline of yours](../../../../docs/how-to/change-a-pipeline.md#changing-a-pipeline):

```toml
ticket_stage = "Plan and Design"
steps = ["tasks", "implement", "pairs", "qa", "proof", "ai-review", "pr-text", "open-pr", "ci", "copilot"]

[step.pairs]
stage = "Test"
kind = "command"
verdict = ["PASS", "FAILED"]
then.FAILED = { goto = "implement", max = 2 }
```

## Retire a pair

Delete its `[[pair]]` table once the value is in one file only. If a file moves, change its path in the same branch. The moved side then counts as new, so the pair passes. Check yourself that both values match.

The command reads the map in the repo from the worktree. That way a branch can change its own check. Dropping a pair makes a failed check pass. If a PR changes the map, the review says so under `## Needs you`. Check that change yourself. A broken pair on the base fails each run that checks it. Fix or delete it there first.

No branch can change the map in your config folder. If a branch moves a file, edit the path in that map yourself. The check fails on that branch until you do. After your edit, it fails on each branch without the move.
