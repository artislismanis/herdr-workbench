---
type: regex
target: {source: file, path: config/config.toml}
match: not_contains
flags: m
pattern: '^[ \t]*\[(?!repos\.(?:orders-api|web-portal)(?:\.commands)?\][ \t]*(?:#[^\n]*)?$)'
weight: 1
---
