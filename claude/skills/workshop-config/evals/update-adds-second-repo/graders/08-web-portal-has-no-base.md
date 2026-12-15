---
type: regex
target: {source: file, path: config/config.toml}
match: not_contains
flags: m
pattern: '^\[repos\.web-portal\](?:(?!^\[)[\s\S])*?^\s*base\s*='
weight: 1
---
