---
type: regex
target: {source: file, path: config/config.toml}
match: not_contains
flags: m
pattern: '^\s*(?:\[+\s*chat\b|chat\s*[.=])'
weight: 1
---
