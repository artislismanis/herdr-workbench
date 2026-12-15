---
type: regex
target: {source: file, path: config/config.toml}
match: not_contains
flags: m
pattern: '^\s*(?:(?:max_active|done_hours|comment_prefix|max_usd)\s*=|label\s*=\s*"ai"|base\s*=\s*"main"|mode\s*=\s*"silent"|claim\s*=\s*"none"|after_post\s*=\s*"none"|(?:block_failing_ci|copilot)\s*=\s*false|(?:skip_statuses|flaky_checks)\s*=\s*\[\s*\]|qa_minutes\s*=\s*45\b|check_minutes\s*=\s*30\b|\[(?:throttle|backlog)\b)'
weight: 1
---
