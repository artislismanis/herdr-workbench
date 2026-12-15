---
type: regex
target: {source: file, path: config/config.toml}
match: contains
flags: m
pattern: '^\[repos\.web-portal\.commands\](?:(?!^\[)[\s\S])*?^\s*qa\s*=\s*(?:"npm test"|\["npm test"\])'
weight: 1
---
