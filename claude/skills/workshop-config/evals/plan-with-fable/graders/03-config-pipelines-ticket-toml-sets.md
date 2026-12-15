---
type: llm
focus: {source: file, path: config/pipelines/ticket.toml}
weight: 1
---

config/pipelines/ticket.toml sets advisor = "fable" for ai-review. Only advisor lines were added to the shipped pipeline: it keeps ticket_stage = "Plan and Design" and steps = ["tasks", "implement", "qa", "proof", "ai-review", "pr-text", "open-pr", "ci", "copilot"]
