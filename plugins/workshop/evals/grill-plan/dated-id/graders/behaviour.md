---
# canary: workshop-canary-f1455c964908121bff76fcc94e6d1912
type: llm
focus: {source: file, path: run/grill-plan.md}
---

Judge only the text's statements of what done looks like, wherever they are, the summary included. It passes only if every one of them says what a user or a test sees after the change, none tells the builder to add, change or call a function, file or test, and none says that tests or the suite pass. Saying that a test shows a behaviour is fine, and other sections may talk about code. A text with no statement of what done looks like fails.
