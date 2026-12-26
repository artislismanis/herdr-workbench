# How-to guides

* [Change a pipeline](change-a-pipeline.md) - Add your own pipelines and step files, change a pipeline, and change how a step works.
* [Connect chat](connect-chat.md) - `[chat]` connects Slack, or any chat with an MCP server, through a `claude -p` call that may use only the tools you name.
* [Deploy](deploy.md) - A branch is an environment: a merge to `main` or `master` is prod, and to `dev` or `preprod` is preprod.
* [Review a PR](review-a-pr.md) - Review a PR with the reviewer's notes in hunk, answer comments on your PR, and fix its CI.
* [Run an experiment](run-an-experiment.md) - Say what a change to workshop should improve, then test it.
* [Run on a schedule](run-on-a-schedule.md) - Run workshop on a timer, and what its maintenance sweeps do.
* [See delivery over time](see-delivery-over-time.md) - Import the Delivery over time dashboard in Grafana, to see speed, waits, review quality and spend by day.
* [See what to fix next](see-what-to-fix-next.md) - Import the Six questions dashboard in Grafana, to see what got worse this week and what to do about it.
* [Send work back](send-work-back.md) - Send a run back to an earlier step, conclude a stopped run, and deal with a work item that keeps failing.
* [Track Claude Code spend](track-claude-code-spend.md) - Run a telemetry collector and Grafana in Docker, and point Claude Code on each machine at it, to see spend by model, repo, work item and step.
* [Set up Windows for herdr](windows-and-wsl.md) - Open links and show toasts on Windows, keep the distro running, and fix the active tab in Windows Terminal.
* [Write a qa command](write-a-qa-command.md) - Write the command a repo's qa step runs.
