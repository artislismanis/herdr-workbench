---
type: Reference
title: Events
description: Where to read what each event in events.jsonl means and holds.
tags: [events, log, fields]
status: draft
---
## Events

Workshop appends one JSON object a line to `~/.local/state/workshop/events.jsonl`. `workshop events` prints each type with its meaning and fields. Workshop refuses to log a type that isn't listed. It also refuses one that lacks a needed field.

A new event goes in the file of its feature in [`features/`](../../plugins/workshop/workshop/features/), as `EVENTS`.
