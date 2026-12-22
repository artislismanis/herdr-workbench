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

Where you set up telemetry, the events also go to the telemetry store. [What is sent and what stays](../../plugins/workshop/workshop/features/otel.md) says how to mark a new field for that.
