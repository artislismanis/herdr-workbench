---
type: How-to
title: "Connect chat"
description: "`[chat]` connects Slack, or any chat with an MCP server, through a `claude -p` call that may use only the tools you name."
tags: ["chat"]
status: draft
---
## Chat

`[chat]` connects Slack, or any chat with an MCP server, through a `claude -p` call that may use only the tools you name. See `config.example.toml`. Without it, workshop has no chat at all.

- Each tick in working hours, at most every `check_minutes`, it looks for PR links in `channels`, threads included, and adds those PRs to the Review tab. A review reaction from someone else takes a PR off your pile, and so does an approval given after the ask, as one approval answers an ask to the team. A newer ask, in its thread or not, brings it back. With `[prs] intake = "chat"`, GitHub requests don't reach Needs you. Limits hold it back, and what it spends shows under `chat` in `workshop stats`. Message text is data: only a well-formed link to a repo you've set up gets through.
- `claim = "chat-reaction"` adds the claim reaction, eyes unless `[chat.reactions]` says otherwise, to the message that asked. It follows `mode`, so a silent review reacts after your go.
- `after_post = "chat-reply"` offers a thread reply once your review is posted, with the decision filled in. Reactions set in `[chat.reactions]` go on the ask and the thread's first message: approved or comments, never both, and ci or copilot if they apply. Enter sends it all, `r` sends the reactions with no reply, `n` skips it, or type your own. It only adds reactions, as the Slack MCP can't remove them. A name that isn't an emoji in your workspace falls back to the standard one: `eyes`, `white_check_mark`, `speech_balloon`, `x` or `robot_face`.
- `block_failing_ci = true` under `[review]` takes approving away while CI fails. Unresolved Copilot comments only warn.
- `copilot = true` under `[review]` adds the `copilot` step to a delivery. It asks Copilot to review the draft and waits up to 20 minutes. Copilot's open threads go back to `implement` once, with `fix-copilot.md`. After the push, workshop replies to each thread with what changed or why not, marked with your `comment_prefix`, and resolves it. A thread with no reply stops the run.
