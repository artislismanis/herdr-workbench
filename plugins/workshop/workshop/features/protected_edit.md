## Changing a protected file

A protected file is any `.mcp.json` or any file in a `.claude` folder, however deep. An agent can't change one alone. It writes a diff and stops.

You read the diff and decide. `.claude/settings.local.json` belongs to workshop, so no diff may touch it.

### Answer the stop

Press `a` on the run. The card has the reason for each file. The panel above it has the whole diff.

Type `apply` to put the diff in the worktree. Capitals and spaces around the word don't matter. Anything else you type is a note, and the agent gets it.

New rights can take effect at once in this run, before you review the PR. A yes also accepts the new hooks in the diff. It accepts none where the checkout already holds hooks you haven't accepted. Those [stop the run](../../../../docs/reference/safety.md#safety).

- `enter` on an empty line sends nothing. No row on the card applies the diff.
- A character that wouldn't show has a code in its place, such as `<U+200B>`.
- `workshop apply-edit <key>` does the same in your own terminal. It prints the diff and waits for the word.
- `retry`, `pass` and a comment on the ticket never apply the diff. The next agent hears that no file changed.

### A yes comes from you alone

The Lead tab, a Claude session and the timer can't apply a diff. No setting changes that. The lead agent leaves this stop to you.

Your yes is for the diff you saw. At the stop, workshop keeps a hash of `protected-edit.md`. A later change to the diff voids your yes, and you get a new stop.

Workshop also checks the fit again before it applies the diff. A diff that fails goes back to the agent with the reason.

### Workshop finishes a yes after a stop

Before a file changes, workshop saves what it needs in its record of the run. That is each file, before and after, and the hooks in the diff. It then works from that record alone.

- If workshop stops partway, the next tick finishes the job. Type `apply` again to finish it at once.
- Until then the run takes no note, `retry`, `pass` or restart. A drop finishes the job first.
- Where a write fails, workshop puts the old files back. The agent gets the reason.
- Where the old files can't go back, this run waits. Your other runs go on. The reason has the path. Clear the cause, and the next tick finishes the job.
- You can drop a run that waits like this. Its files stay partly changed, and the log has the reason.

### Your git setup can't change the diff

A git filter or attribute can change a file as git reads or writes it. An agent can set one. Workshop works out the new bytes in an index of its own, with no filter. It writes those bytes itself, then checks that each file holds them.

Workshop also turns off settings such as `apply.whitespace`.

Workshop asks git for the names of the files twice. The second time, it reverses the diff. That gives the old name of a rename or a copy.

### The format of the diff

The agent writes `protected-edit.md` in the run folder and ends its turn. The prompt of each step that changes files says how.

Each file has a line with its path and the reason. One unified diff follows:

```text
- `.claude/settings.json`: the new check needs to run `npm test`

--- a/.claude/settings.json
+++ b/.claude/settings.json
@@ -1 +1 @@
-{}
+{"permissions": {"allow": ["Bash(npm test)"]}}
```

Workshop checks it with git and asks no model. A bad diff changes nothing and goes back to the agent with the reason. These are bad:

- It touches a file that isn't protected. Both names of a rename or a copy count.
- It makes a link, or goes through a linked folder.
- It holds binary content, changes nothing or doesn't fit.
- Another file is in the way of a new one.
- A file has no reason, or the agent left an `ask.md` too.
- The step is a read-only one.

### Bad diffs stop the run in the end

The `rounds` of the [profile cell](../../../../docs/reference/pipelines.md#pipelines) sets how often a step can try again. The default is 2.

The next bad diff stops the run with the last reason. Your note or a retry there gives it fresh tries.

The run folder [keeps the diffs](../../../../docs/reference/run-files.md#run-files).
