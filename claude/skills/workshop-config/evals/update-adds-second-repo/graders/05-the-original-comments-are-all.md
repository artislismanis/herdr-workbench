---
type: regex
target: {source: file, path: config/config.toml}
match: contains
flags: m
pattern: '^(?=[\s\S]*# Never commit this file\.)(?=[\s\S]*# this box has 32GB, two was too few)(?=[\s\S]*# -x: stop at the first failure, the suite is slow)'
weight: 1
---
