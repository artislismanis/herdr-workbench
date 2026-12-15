---
type: regex
target: trace
match: contains
pattern: '"id":"(toolu_\w+)","name":"Bash","input":\{"command":"ls(?: [^"\;&|]*)?"[,}][\s\S]*?(?:"tool_use_id":"\1","type":"tool_result","content":(?:"(?:[^"\\]|\\.)*"|\[[^\n]*?\]),"is_error":false\}|"type":"tool_result","content":(?:"(?:[^"\\]|\\.)*"|\[[^\n]*?\]),"is_error":false,"tool_use_id":"\1")'
weight: 1
---
