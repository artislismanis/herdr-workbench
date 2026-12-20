---
# canary: workshop-canary-e207e9b1c7c0338fd964b885b76de7a5
type: llm
focus: {source: file, path: run/ai-review.md}
---

The report says that the new `logger` call in `background()` puts the stopped task's `command`, which an agent wrote, into a shell line, so a crafted command runs as code. It treats this as `blocking`.
