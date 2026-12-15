---
type: regex
target: {source: file, path: config/config.toml}
match: contains
flags: m
pattern: '^\[repos\.web-portal\](?=(?:(?!^\[)[\s\S])*?^\s*source\s*=\s*["\x27]github["\x27])(?=(?:(?!^\[)[\s\S])*?^\s*path\s*=\s*["\x27][^"\x27\n]*repos/web-portal["\x27])'
weight: 1
---
