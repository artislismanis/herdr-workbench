# Design note

A step can send the same work back again and again. Each round starts a new agent, which patches one case at a time. From the second send-back by one step, the builder writes a short note first.

The note is `design-note.md` in the run folder. Its `KIND:` line says if the faults are of `one` kind or `several`. Its `RULE:` line gives the single rule that ends them, which the builder then builds. For `several`, it says why no one rule does.

- Each step that sends work back has its own count.
- A retry keeps the count. A new claim, `--restart` or a rework after self-review resets it.
- One `blocking` finding on its own can skip the note. `ai-review` or `security` marks it `Small fix: yes`.
- An agent that leaves no note is asked for it once. The run then goes on.
- After two failed fixes, workshop can ask first for [proof of what is wrong](../../../../docs/reference/workflow.md). The note follows that.

Your own `send-to` and `rethink` don't count. Nor does your no at a gate, or work sent back to a step that writes no code.

Workshop keeps each earlier note as `design-note-<n>.md`. `workshop explain <key>` prints the last one written. Each round with a note logs one `design_note` event. `workshop stats` compares rounds with a note and without. A step can stop the run at its limit. Its round before then counts as sent back again.

## Setting

```toml
[design_note]
rounds = 2
```

`rounds` is a whole number, 1 or more. Each step also has a limit on its send-backs, and then the run stops. Set `rounds` above that limit and no note is asked for. The limit is `max` in the step, or `rounds` in the [profile cell](../../../../docs/reference/pipelines.md).
