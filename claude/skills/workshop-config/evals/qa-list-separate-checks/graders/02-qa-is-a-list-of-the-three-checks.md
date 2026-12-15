---
type: regex
target: {source: file, path: config/config.toml}
match: contains
flags: m
pattern: '^\s*qa\s*=\s*\[(?=[^\]]*["\x27]npm run lint["\x27])(?=[^\]]*["\x27]npm run typecheck["\x27])(?=[^\]]*["\x27]npm (?:run )?test["\x27])[^\]]*\]'
weight: 1
---
