---
type: llm
focus: {source: file, path: config/pipelines/prepare.toml}
weight: 1
---

config/pipelines/prepare.toml sets advisor = "fable" for requirements, design and queue. Only advisor lines were added to the shipped pipeline: it keeps steps = ["requirements", "design", "queue"]
