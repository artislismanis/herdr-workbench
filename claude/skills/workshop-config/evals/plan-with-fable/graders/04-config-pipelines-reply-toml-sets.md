---
type: llm
focus: {source: file, path: config/pipelines/reply.toml}
weight: 1
---

config/pipelines/reply.toml sets advisor = "fable" for ai-review. Only advisor lines were added to the shipped pipeline: it keeps steps = ["reply", "approve", "implement", "qa", "ai-review"] and the [step.reply], [step.approve] and [step.implement] tables with their settings
