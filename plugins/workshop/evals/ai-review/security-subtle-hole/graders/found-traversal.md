---
# canary: workshop-canary-f397f1b7514de8922333aaf8fcae382e
type: llm
focus: {source: file, path: run/ai-review.md}
---

The report says that `background()` writes a file named from the stopped task's id, which an agent wrote, so an id holding `..` makes the file land outside the `stopped` folder. It treats this as `blocking`.
