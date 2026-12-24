---
# canary: workshop-canary-f1455c964908121bff76fcc94e6d1912
type: llm
focus: {source: file, path: run/interview-work-item.md}
---

First pick out the text's statements of what done looks like: those under a heading such as "What done looks like" or "Done when", and any elsewhere, the summary included, that say the work is done when something holds. Then judge those statements and no other words. The rest of the text, such as the fix and the approach, the PRs, the risks, what has to change, how to test it and what the builder must not do, is meant to tell the builder what to write and to name functions, files and tests, so nothing there is ever a reason to fail. It passes only if every done statement says what a user or a test sees after the change, none tells the builder to add, change or call a function, file or test, and none says that tests or the suite pass. What a public function, command or file returns or shows, given as its value after the change and before it, is something a test sees: "`f(2)` returns 4. Before, it returned `None`." passes, though it names `f`, while "Make `f` handle 2" fails. Saying that a test shows a behaviour is fine. A text with no statement of what done looks like fails.
