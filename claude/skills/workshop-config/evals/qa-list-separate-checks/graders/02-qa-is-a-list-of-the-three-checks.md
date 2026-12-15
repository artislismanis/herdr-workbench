---
type: regex
target: {source: file, path: config/config.toml}
match: contains
flags: m
pattern: '^\s*qa\s*=\s*\[(?=[^\]]*"npm run lint")(?=[^\]]*"npm run typecheck")(?=[^\]]*"npm (?:run )?test")[^\]]*\]'
weight: 1
---
