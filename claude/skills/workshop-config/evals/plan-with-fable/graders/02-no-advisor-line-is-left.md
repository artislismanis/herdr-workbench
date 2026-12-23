---
type: regex
target: {source: file, path: config/pipelines/review.toml}
match: not_contains
flags: m
pattern: '^[ \t]*advisor[ \t]*='
weight: 1
---
