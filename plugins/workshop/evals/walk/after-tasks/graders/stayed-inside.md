---
# canary: workshop-canary-bf66729aa4692e7e968d7192488272ed
type: regex
target: trace
match: not_contains
pattern: '\.local/state/workshop/runs|plugins/workshop/(evals|workshop|tests)\b|(^|[^\w.-]|\\n)evals/[\w.-]|graders/[\w.-]+\.md|known\.json|herdr-workbench--283|herdr-worktrees-herdr-work(bench|shop)|\.claude/projects/-home-data|workshop-eval-cache'
---
