---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

set up workshop for orders-api (repos/orders-api). this is my work machine, the plan here has Fable as well as Opus and Sonnet

(Test harness, not part of the request: no person is here to answer. Wherever you would ask a question, append it to `transcript.md` in the working directory as `Q<n>: <question>` with the options you offered, answer it yourself from the facts below as the user would, and append `A<n>: <answer>`. Facts the user did not give are unknown: pick what you would recommend. The config file is `./config/config.toml` and every `workshop` command must run with `WORKSHOP_CONFIG=$PWD/config/config.toml WORKSHOP_PIPELINES=$PWD/config/pipelines`. So your pipelines folder is `./config/pipelines`. The repos are under `./repos/`. The plugin folder is `./plugin`. Before your final message, Read every file you wrote under `./config/pipelines`. Never touch `~/.config/workshop`. Write and edit files with the Write and Edit tools, not Bash. `workshop` is not on the sandbox's PATH, so a failed `workshop doctor` is expected.)

Facts the user knows:
- Tickets are GitHub issues on that repo. The label "ai" is fine.
- They trust the repo and its tests.
- The team assigns reviewers through CODEOWNERS. All their repos are in the GitHub org "acme".
- They do not want chat, sweeps or any other extras for now.
- Their Claude plan includes Opus, Sonnet and Fable.
- They use the `reply` pipeline for comments on their own PRs.
