---
type: llm
focus: {source: file, path: config/pipelines/prepare-medium.toml}
weight: 1
---

config/pipelines/prepare-medium.toml sets advisor = "fable" for grill-plan and queue. Only advisor lines were added to the shipped pipeline: it keeps steps = ["grill-plan", "queue"]
