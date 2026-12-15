---
type: regex
target: trace
match: contains
pattern: '(?:"name":"Edit","input":\{(?:"(?:[^"\\]|\\.)*"|[^"{}])*?"file_path":"[^"]*config/config\.toml"|"name":"Bash","input":\{"command":"(?:[^"\\]|\\.)*?chmod 0?600 (?:[^"\\;&|]|\\")*?(?:config/config\.toml|\$\{?WORKSHOP_CONFIG\b))'
weight: 1
---
