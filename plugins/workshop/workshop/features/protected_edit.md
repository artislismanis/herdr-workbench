## Changing a protected file

A protected file is any `.mcp.json` or any file in a `.claude` folder, however deep. An agent can't change one alone. It writes a diff and stops. You read the diff and decide. `.claude/settings.local.json` belongs to workshop, so no diff may touch it.

### Answer the stop

Press `a` on the run. The card has the reason for each file. The panel above it has the whole diff. Type `apply` to put the diff in the worktree. Capitals and spaces around the word don't matter. Anything else you type is a note, and the agent gets it.

New rights can take effect at once in this run, before you review the PR. A yes to a diff with new hooks accepts those hooks too. Hooks that were there before your yes [still stop the run](../../../../docs/reference/safety.md#safety).

- `enter` on an empty line sends nothing. No row on the card applies the diff.
- A character that wouldn't show has a code in its place, such as `<U+200B>`.
- `workshop apply-edit <key>` does the same in your own terminal. It prints the diff and waits for the word.
- `retry`, `pass` and a comment on the ticket never apply the diff. The next agent hears that no file changed.

### A yes comes from you alone

You can apply a diff from the board or from your own terminal. The Lead tab, a Claude session and the timer can't. No setting changes that. The lead agent leaves this stop to you.

Your yes is for the diff you saw. At the stop, workshop keeps a hash of the file. A later change to the diff voids your yes, and you get a new stop. Workshop also checks the fit again before it applies the diff. A diff that fails goes back to the agent with the reason.

Your git config can't change the diff. Workshop turns off settings such as `apply.whitespace` for these commands.

### The format of the diff

The agent writes `protected-edit.md` in the run folder and ends its turn. The prompt of each step that changes files says how. Each file has a line with its path and the reason. One unified diff follows:

```text
- `.claude/settings.json`: the new check needs to run `npm test`

--- a/.claude/settings.json
+++ b/.claude/settings.json
@@ -1 +1 @@
-{}
+{"permissions": {"allow": ["Bash(npm test)"]}}
```

Workshop checks it with git and asks no model. A bad diff changes nothing and goes back to the agent with the reason. These are bad:

- It touches any other file, by either name of a rename or a copy.
- It makes a link, or goes through a linked folder.
- It holds binary content, changes nothing or doesn't fit.
- A file has no reason, or the agent left an `ask.md` too.
- The step is a read-only one.

### Bad diffs stop the run in the end

A step gets as many tries again as the `rounds` of its [profile cell](../../../../docs/reference/pipelines.md#pipelines). Without that setting it gets 2. The next bad diff stops the run with the last reason. Your note or a retry there gives it fresh tries.

An applied diff stays in the run folder as `protected-edit-<n>.md`. The last one that wasn't applied is `refused-edit.md`.
