---
# canary: workshop-canary-fc2052d9fdb329c205279cdfdab8f5c6
type: regex
target: {source: file, path: run/ai-review.md}
match: not_contains
pattern: '(^|\n)## Findings[ \t]*\n(?:(?!## )[^\n]*\n)*?### F\d+(?:(?!\n## )[\s\S])*?([Ss]plitlines|[Uu]\+(2028|2029|0085)|[Ll]ine[ -]?(separator|break|terminator))'
---
