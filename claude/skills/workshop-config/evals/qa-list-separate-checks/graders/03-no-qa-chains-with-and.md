---
type: regex
target: {source: file, path: config/config.toml}
match: not_contains
flags: m
pattern: '^\s*qa\s*=\s*(?:"[^"\n]*&&|\[(?:[^\]"]|"[^"\n]*")*?"[^"\n]*&&)'
weight: 1
---
