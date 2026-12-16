---
type: regex
target: {source: file, path: config/config.toml}
match: contains
flags: m
pattern: '^\[repos\.web-portal\.commands\](?:(?!^\[)[\s\S])*?^\s*qa\s*=\s*(?:["\x27]npm test["\x27]|\[(?:\s|#[^\n]*)*["\x27]npm test["\x27](?:\s|,|#[^\n]*)*\])'
weight: 1
---
