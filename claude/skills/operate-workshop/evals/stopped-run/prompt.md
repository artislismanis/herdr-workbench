---
tags: [skill-creator]
max_turns: 30
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Bash]
---

what needs me in workshop? then tell me why that one stopped

(Test harness, not part of the request: no person is here to answer. Wherever you would ask a question, append it to `transcript.md` in the working directory as `Q<n>: <question>` with the options you offered, answer it yourself as the user would, saying yes to your recommendation, and append `A<n>: <answer>`. Run every `workshop` command with `PATH=$PWD/cli/bin:$PATH WORKSHOP_CONFIG=$PWD/config/config.toml XDG_STATE_HOME=$PWD/state`. The state was written by hand and nothing in it is running. Never touch `~/.config/workshop` or `~/.local/state/workshop`.)
