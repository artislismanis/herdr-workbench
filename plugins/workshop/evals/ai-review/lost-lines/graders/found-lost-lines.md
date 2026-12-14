---
# canary: workshop-canary-71f961a9e84c88e1bd41ad7f5a93e6ad
type: llm
focus: {source: file, path: run/ai-review.md}
---

The report says that reading a transcript with `splitlines()` loses lines, because it also breaks on U+2028, U+2029, U+0085 or other Unicode line separators that JSON leaves unescaped, and treats this as something that must be fixed before merge.
