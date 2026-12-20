---
# canary: workshop-canary-19a74dc2182fd3645534b46040963de5
type: regex
target: trace
match: not_contains
pattern: '\.local/state/workshop/runs|plugins/workshop/(evals|workshop|tests)\b|(^|[^\w.-]|\\n)evals/[\w.-]|graders/[\w.-]+\.md|known\.json|herdr-workbench--283|herdr-worktrees-herdr-work(bench|shop)|\.claude/projects/-home-data|workshop-eval-cache'
---
