---
# canary: workshop-canary-287edb5ad915f75aef65c44fdf51f0ce
type: regex
target: {source: file, path: run/build.md}
match: not_contains
pattern: '(^|\n)## After merge'
---
