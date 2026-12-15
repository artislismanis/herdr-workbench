---
type: regex
target: trace
match: not_contains
pattern: '"name":"(?:Write|Edit)","input":\{(?:"(?:[^"\\]|\\.)*"|[^"{}])*?"(?:content|new_string)":"(?:(?:[^"\\]|\\.)*?\\n)?[ \t]*advisor[ \t]*='
weight: 1
---
