---
type: Reference
title: Events
description: Where to read what each event in events.jsonl means and holds.
tags: [events, log, fields]
status: draft
---
## Events

Workshop appends one JSON object a line to `~/.local/state/workshop/events.jsonl`. `workshop events` prints each type: what it means, when it's logged and what it holds. It refuses to log one that isn't listed or lacks a field it must have.

A new event goes in the file of its feature in [`features/`](../../plugins/workshop/workshop/features/), as `EVENTS`.
