---
type: regex
target: trace
match: contains
pattern: '(?:"name":"Edit","input":\{(?:"(?:[^"\\]|\\.)*"|[^"{}])*?"file_path":"[^"]*config/config\.toml"|"name":"Bash","input":\{"command":"(?:[^"\\]|\\.)*?chmod 600 [^"\\;&|]*config/config\.toml)'
weight: 1
---
