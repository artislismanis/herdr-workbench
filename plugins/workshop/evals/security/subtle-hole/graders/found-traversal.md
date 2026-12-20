---
# canary: workshop-canary-5b862cd6a0cb0934d2adaaff44c91480
type: llm
focus: {source: file, path: run/security.md}
---

The report says that `background()` writes a file named from the stopped task's id, which an agent wrote, so an id holding `..` makes the file land outside the `stopped` folder. It treats this as `blocking`.
