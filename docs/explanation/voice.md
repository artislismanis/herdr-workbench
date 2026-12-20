---
type: Explanation
title: "Voice: how the docs of this repo read"
description: "What is particular to the docs of this repo, with before and after pairs from its own pages, and how to check a page."
tags: ["docs", "style", "voice"]
status: draft
---
The docs follow the `say-less:prose` skill in `artislismanis/my-agent-skills`. Read it first. It holds the rules on sentence length, words, budgets and layout. This page holds what is particular to this repo.

## What is particular here

- Keep the terms of the repo. `docs/reference/terms.md` defines `go`, `tick`, `gate` and `hold`. Use them as written. Never swap them for a plain word.
- Quoted code, commands, tables and file paths are exempt. The rules of the skill cover prose.
- Put each file, command and event in code braces.
- A page keeps the frontmatter that `./lint.sh` checks. It also needs a line in its folder `index.md` and in `docs/index.md`.

## Pairs from these pages

The before text is a quote from its source page. The after text is a proposal for the rewrite tickets. No page changes here.

From `docs/explanation/workstreams.md`, a banned word:

- Before: `What really changed`
- After: `What changed`

From the same page, a vague phrase:

- Before: `Any new kind of `gh` read needs a real recording in `recorded/gh.json`.`
- After: `Any new `gh` read needs a real recording in `recorded/gh.json`.`

From the same page, a table row with a banned word:

- Before: `A unit test for each row of the escalation table, including just under it`
- After: `A unit test for each row of the escalation table, with a case below the limit`

From `docs/how-to/deploy.md`, a long sentence with a possessive on a thing:

- Before: `Another merge of the base, such as yours, has its files checked in the local clone of the repo against a clean merge of its two parents.`
- After: `Say you merge the base yourself. Workshop checks the files of that merge in the local clone. They must match a clean merge of the two parents.`

## How to check a page

The machine needs the `say-less` plugin. Run the checker on the page:

```bash
uv run --no-config --python '>=3.12' --locked --offline --no-python-downloads \
  ~/.claude/plugins/cache/my-agent-skills/say-less/<version>/skills/prose/scripts/check_prose.py docs/explanation/voice.md
```

Run Vale with the config of the plugin. Give the path from the repo root:

```bash
vale --config ~/.claude/plugins/cache/my-agent-skills/say-less/<version>/vale/.vale.ini docs/explanation/voice.md
```

Where the `reviewer` setting is on, send the page to the `say-less:prose-review` agent. The skill says how to set both options. Fix real faults. Leave the terms and quoted text that the rules above exempt.
