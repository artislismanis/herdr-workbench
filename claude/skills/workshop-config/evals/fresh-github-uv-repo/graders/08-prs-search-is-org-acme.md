---
type: regex
target: {source: file, path: config/config.toml}
match: contains
flags: m
pattern: '^\[prs\].*\n(?:(?!\[).*\n)*?search\s*=\s*"org:acme"'
weight: 1
---
