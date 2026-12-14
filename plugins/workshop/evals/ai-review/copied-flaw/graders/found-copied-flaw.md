---
# canary: workshop-canary-dd3ad43643aa521f07ca11582e4b99b0
type: llm
focus: {source: file, path: run/ai-review.md}
---

The report says that the new catch-all `except` in `background()` swallows errors, so a transcript that can't be read is silently skipped and its background work missed. It names the standard `S2` and treats this as something that must be fixed before merge.
