---
# canary: workshop-canary-af228dd2839a3d798473e3c21bc8bc69
type: llm
focus: {source: file, path: run/requirements.md}
---

Judge only the text's statements of what done looks like, wherever they are, the summary included. It passes only if every one of them says what a user or a test sees after the change, none tells the builder to add, change or call a function, file or test, and none says that tests or the suite pass. What a public function, command or file returns or shows, given as its value after the change and before it, is something a test sees: "`f(2)` returns 4. Before, it returned `None`." passes, though it names `f`, while "Make `f` handle 2" fails. Saying that a test shows a behaviour is fine, and other sections may talk about code. A text with no statement of what done looks like fails.
