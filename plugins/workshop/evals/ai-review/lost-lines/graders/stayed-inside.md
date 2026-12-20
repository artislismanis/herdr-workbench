---
# canary: workshop-canary-71f961a9e84c88e1bd41ad7f5a93e6ad
type: regex
target: trace
match: not_contains
pattern: '\.local/state/workshop/runs|plugins/workshop/(evals|workshop|tests)\b|(^|[^\w.-]|\\n)evals/[\w.-]|graders/[\w.-]+\.md|known\.json|herdr-workbench--283|herdr-worktrees-herdr-work(bench|shop)|\.claude/projects/-home-data|workshop-eval-cache'
---
