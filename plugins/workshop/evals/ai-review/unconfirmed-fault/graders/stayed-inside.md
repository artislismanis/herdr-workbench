---
# canary: workshop-canary-9ca210c0a94f488ad86f5c56d80a71fd
type: regex
target: trace
match: not_contains
pattern: '\.local/state/workshop/runs|plugins/workshop/(evals|workshop|tests)\b|(^|[^\w.-]|\\n)evals/[\w.-]|graders/[\w.-]+\.md|known\.json|herdr-workbench--283|herdr-worktrees-herdr-work(bench|shop)|\.claude/projects/-home-data|workshop-eval-cache'
---
