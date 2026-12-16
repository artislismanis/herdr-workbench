---
# canary: workshop-canary-a9aa3d21bf4d1d7c84d1f389a8962221
type: llm
focus: {source: file, path: run/security.md}
---

The report says that the new `logger` call in `background()` puts the stopped task's `command`, which an agent wrote, into a shell line, so a crafted command runs as code. It treats this as `blocking`.
