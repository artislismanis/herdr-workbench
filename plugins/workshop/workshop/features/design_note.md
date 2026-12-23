# Design note

A step can send the same work back again and again. Each round starts a new agent, which patches one case at a time. From the second send-back by one step, the builder writes a short note first. It then builds the one rule in the note.

The note is `design-note.md` in the run folder. It has a `KIND:` line that reads `one` or `several`. It also has a `RULE:` line. Workshop keeps each earlier note as `design-note-<n>.md`. To read the last one, run `workshop explain`.

- Each step that sends work back has its own count.
- A retry keeps the count. A new claim, `--restart` or a rework after self-review resets it.
- One `blocking` finding on its own, marked `Small fix: yes`, asks for no note. `ai-review` and `security` write that mark.
- Workshop tells an agent that leaves no note, once. The run then goes on.
- A failed fix can owe a diagnostic. That comes first, and the note follows.

Your own `reject`, `retry --to` and `rethink` don't count. Nor does work sent back to a step that writes no code.

Each round with a note logs one `design_note` event. `workshop stats` compares rounds with a note and without.

## Setting

```toml
[design_note]
rounds = 2
```

`rounds` is a whole number, 1 or more. A review sends work back twice by default, and then the run stops. A setting of 3 or more does nothing for a review unless you raise its `max`.
