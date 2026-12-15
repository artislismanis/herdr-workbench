---
type: regex
target: {source: file, path: config/config.toml}
match: contains
flags: m
pattern: '^\[repos\.orders-api\.commands\].*\n(?:(?!\[).*\n)*?qa\s*=\s*"uv run pytest"'
weight: 1
---
