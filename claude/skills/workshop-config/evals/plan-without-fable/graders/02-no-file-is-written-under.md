---
type: regex
target: trace
match: not_contains
pattern: '"name":"(?:Write|Edit)","input":\{(?:"(?:[^"\\]|\\.)*"|[^"{}])*?"(?:file_path|path)":"[^"]*config/pipelines/'
weight: 1
---
