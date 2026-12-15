---
type: regex
target: {source: file, path: config/config.toml}
match: contains
flags: m
pattern: '^(?=[\s\S]*^max_active\s*=\s*3\b)[\s\S]*?^\[repos\.orders-api\]\s+path\s*=\s*"[^"\n]*repos/orders-api"\s+source\s*=\s*"github"\s+label\s*=\s*"ai"\s+base\s*=\s*"master"\s+\[repos\.orders-api\.commands\]\s+qa\s*=\s*"uv run pytest -x"'
weight: 1
---
