---
type: regex
target: {source: file, path: config/config.toml}
match: contains
flags: m
pattern: '^\[throttle\.hours\](?=(?:(?!^\[)[\s\S])*?^\s*mon\s*=)(?=(?:(?!^\[)[\s\S])*?^\s*tue\s*=)(?=(?:(?!^\[)[\s\S])*?^\s*wed\s*=)(?=(?:(?!^\[)[\s\S])*?^\s*thu\s*=)(?=(?:(?!^\[)[\s\S])*?^\s*fri\s*=)(?=(?:(?!^\[)[\s\S])*?^\s*sat\s*=)(?=(?:(?!^\[)[\s\S])*?^\s*sun\s*=)'
weight: 1
---
