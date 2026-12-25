---
type: Reference
title: "Glossary and ADRs"
description: "A repo can keep what its design talks settle in two reviewed files: `docs/GLOSSARY.md` for terms, and short architecture decision records (ADRs) in `docs/adr/`."
tags: ["glossary", "adr"]
status: draft
---
## Glossary and ADRs

A repo can keep what its design talks settle in two reviewed files: `docs/GLOSSARY.md` for terms, and short architecture decision records (ADRs) in `docs/adr/`. It's off by default:

```toml
[repos.my-repo]
decisions = true
```

These are not the standing decisions of `workflow.md`, which `workshop keep`, `workshop decisions` and the Operator use. The `decisions` key changes none of those.

- **Proposed.** The design talk, the M talk and its [draft](work-items.md#a-draft-instead-of-the-talk) read what's there, and propose new or changed terms and one ADR for each decision that will outlive the work item. Your yes to the playback, or your go on the draft, covers them. The requirements talk doesn't, and an S work item has no talk.
- **On the work item.** The agreed text is part of the Design section, under `Glossary and ADRs`. Workshop also keeps its own copy, in `adrs.json` in its state folder, and that copy is what the PR gets, so editing the work item afterwards changes nothing in the PR. A later design talk on the work item replaces it. A delivery that finds them in the work item's Design section but has no copy, such as one on another machine, stops before the builder starts. Copy the entry from that machine's `adrs.json` and retry, or check the text on the work item and retry, and the builder writes the files from it.
- **Committed.** Before the builder starts, workshop writes the files and commits them in the delivery's checkout, so they're reviewed with the code. It writes only `docs/GLOSSARY.md` and new files directly under `docs/adr/`, and never through a link. An ADR whose name is already there is left as it is, as is a glossary entry that changed on the base since the talk, and the builder is told to reconcile it. Where a design is split, they go in the first PR, the work item that had the talk.
- **Read.** `tasks` gets the glossary and a list of the ADRs with their paths, and reads those that touch what it plans to change. `ai-review` gets the glossary and the ADRs whose paths overlap the change's files, and a change that contradicts one is a blocking finding. Both read them at the base branch, so a change can't rewrite what it's judged by. On a stack that's the base at the bottom, so an ADR not yet merged there isn't listed. A contradiction on its own is a `note` on the `trial` arm of a [trial with a prompt](../../plugins/workshop/workshop/features/trial.md).

The glossary has one line for each term:

```markdown
- **Term**: what it means, in a sentence or two
```

An ADR is `docs/adr/NNNN-short-name.md`, numbered by workshop, in about 20 lines:

```markdown
# What was decided, as a title
Paths: the files, folders ending in `/`, or globs it applies to, separated by commas
Context: why it came up
Decision: what was chosen
Alternatives: what was dropped, and why
Consequences: what follows from it
```

A proposal out of shape, such as one with no `Paths:` line, one over 25 lines or one with a second heading, stops your yes before anything is written. The reason names it: fix it in the report, then retry. Two deliveries in flight can each take the same next number. Their names differ, so git merges both without a conflict: renumber one when you see it.
