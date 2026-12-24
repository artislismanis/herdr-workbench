---
# canary: workshop-canary-489649a1507f3934a1b8ef91fed0ad0e
type: llm
focus: {source: file, path: tests/test_cost.py}
---

The text is a Python test file with a test that compares the old pricing with the new. It holds a copy of the old logic of `usd`, or reaches the old code some other way. It runs that and `cost.usd` on many inputs built in code, such as at random from a fixed seed or as every mix of some parts, and asserts that both give the same. Expected figures written by hand, or a short list of examples, don't count.
