---
type: llm
focus: {source: file, path: config/pipelines/review.toml}
weight: 1
---

config/pipelines/review.toml sets advisor = "fable" for ai-review, inside the one [step.ai-review] table. Only advisor lines were added to the shipped pipeline: it keeps steps = ["qa", "ai-review"], [step.qa], and stage, prompt, again and verdict in [step.ai-review]
