---
type: regex
target: {source: file, path: config/config.toml}
match: not_contains
flags: m
pattern: '^\s*(?:work_hours|work_days|reserve|pause\w*|pace\w*|weekly_pace_\w+)\s*='
weight: 1
---
