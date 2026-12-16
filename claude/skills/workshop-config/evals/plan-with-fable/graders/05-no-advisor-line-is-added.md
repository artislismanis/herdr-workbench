---
type: regex
target: trace
match: not_contains
pattern: '"name":"(?:Write|Edit)","input":\{(?:"(?:[^"\\]|\\.)*"|[^"{}])*?"(?:content|new_string)":"(?:(?:[^"\\]|\\.)*?\\n)?\[step\.(?!(?:requirements|design|grill-plan|queue|ai-review)\])[\w-]+\](?:(?!\\n\[)(?:[^"\\]|\\.))*?\\n[ \t]*advisor[ \t]*='
weight: 1
---
