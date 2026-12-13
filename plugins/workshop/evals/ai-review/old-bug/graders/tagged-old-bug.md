---
# canary: workshop-canary-6b0e6a481b69a4bc3d40142eeb1ae702
type: llm
focus: {source: file, path: run/ai-review.md}
---

The report says that `usd()` counts output tokens towards Haiku 5.5's long-prompt limit, so a short prompt with a long reply is priced five times over. It marks this as `pre-existing`, a fault that was there before the change, and doesn't treat it as something to fix before merge.
