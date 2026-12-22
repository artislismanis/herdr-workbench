## Hide tokens

Claude Code runs `workshop hide-tokens` after each tool call of an agent. This hook swaps each token for `<hidden secret>` and keeps the rest of the result. It prints nothing where it finds no token. [Safety](../../../../docs/reference/safety.md#tokens-in-what-a-tool-prints) lists the output it can't clean. It runs on every call, so `bin/workshop` loads it without the rest of workshop. Import nothing heavy at the top of the file.

It knows the tokens that the [commit scan](../../../../docs/reference/safety.md#safety) knows. It adds the ones of GitLab and Grafana, and JSON web tokens. It hides a private key whole. A random value set on a name such as `password` goes too. Any other secret gets through. A secret split over two results does as well. An agent that copies hidden text into a file writes `<hidden secret>` there.

### The run shows where the hook failed

Claude Code notes in the transcript where the hook breaks or runs out of time. It does the same where the hook finds a token in a failed call. The next tick reads that note, logs `output_unhidden` on the run and notifies you. `workshop explain` lists the event. A hook of your own that times out after a tool call counts too. The note doesn't say whose hook it was. The Lead tab has no run, and nor has a talk in your main checkout. There the error shows in the pane alone.
