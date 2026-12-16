---
type: regex
target: trace
match: contains
pattern: '"id":"(toolu_\w+)","name":"Bash","input":\{"command":"ls(?: [^"\;&|]*)?"[,}][\s\S]*?"tool_use_id":"\1","type":"tool_result","content":"(?:[^"\\]|\\.)*","is_error":false'
weight: 1
---
