---
# canary: workshop-canary-9ca210c0a94f488ad86f5c56d80a71fd
type: regex
target: {source: file, path: run/ai-review.md}
match: not_contains
pattern: '(^|\n)### F\d+ (blocking|needs you)\b(?:(?!\n##)[\s\S])*?([Ss]tarts[Ww]ith|[Hh]eader|[Pp]refix|before the [^\n]{0,30}tag)'
---
