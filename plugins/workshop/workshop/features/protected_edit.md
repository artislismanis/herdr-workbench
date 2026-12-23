## Changing a protected file

A protected file is any `.mcp.json` or any file in a `.claude` folder, however deep. An agent can't change one alone. It writes a diff and stops.

You read the diff and decide. `.claude/settings.local.json` belongs to workshop. No diff can touch it or make a folder of that name.

### Answer the stop

Press `a` on the run. The card has the reason for each file. The panel above it has the whole diff. Workshop makes that diff from the bytes a yes writes. The new text of a copy or a rename is there in full.

Type `apply` to put the diff in the worktree. Capitals and spaces around the word don't matter. Anything else you type is a note, and the agent gets it.

New rights can take effect at once in this run, before you review the PR. A yes also accepts the new hooks in the diff. The card lists each one. Where the checkout already holds hooks you haven't accepted, a yes accepts none. The card says so, and the old hooks [stop the run](../../../../docs/reference/safety.md#safety).

The card holds each hook whole. In a short window the reasons from the agent go first. If a hook or warning goes too, a yellow row says so. `apply` still works then, so read the whole diff with `ctrl+r` first.

- `enter` on an empty line sends nothing. No row on the card applies the diff.
- A character that wouldn't show has a code in its place, such as `<U+200B>`.
- A character such as `漢` takes two columns. Terminals disagree on others, such as `☰`. Workshop leaves two columns for every character from `U+1100` up, so a row of them fits the window.
- `workshop apply-edit <key>` does the same in your own terminal. It prints the diff and waits for the word.
- `retry`, `pass` and a comment on the ticket never apply the diff. The next agent hears that it wasn't applied.

### Workshop takes no yes to a diff it can't show

A full disk can stop workshop from making the diff. The card then gives the reason, and `apply` there changes nothing. `workshop apply-edit` prints the reason and stops.

The run still waits. Clear the cause, then open the card or run the command again. A note and `Drop it` still work on the card.

The diff can also change while the card is open. Workshop then says so in place of the diff. Typing `apply` there checks the new diff and applies nothing.

You then see a good diff, and a bad one goes back to the agent. No file changes, even if the old diff is back by then.

### A yes comes from you alone

The Lead tab, a Claude session and the timer can't apply a diff. No setting changes that. The lead agent leaves this stop to you.

`workshop decide` can't apply one either. It refuses `apply`, `yes` or other words that agree, and sends nothing. It sends other words to the agent as a note.

Your yes is for the diff you saw. The yes carries one hash over every path, with the bytes before and after. A later change to the diff or to one of those files voids your yes. You then get a new stop.

Workshop also checks the fit again before it applies the diff. A diff that fails goes back to the agent with the reason.

### After a stop partway, workshop asks for your yes again

If workshop stops partway through the write, the run still waits. The card says the edit may be half in place. Type `apply` again to finish it. No tick does that for you.

- The second yes works from the bytes you saw. The board has the diff of those bytes, even if `protected-edit.md` has gone. Each file must hold its old or its new bytes.
- A note, `retry`, `pass` or a drop writes nothing. The log says which files may hold part of the change. Unless you drop the run, the agent hears it too.
- Workshop refuses a restart at this point. Finish the edit, send a note or drop the run first.
- Workshop writes each file as `.<name>.workshop` first, then swaps it in. It removes any such copy that a stop left. The log has the name of any copy it can't remove.
- Where a write fails, workshop puts the old files back. The agent gets the reason.
- Where the old files can't go back, the run waits with the reason. Clear the cause and type `apply` again.

### What a yes can't promise

The rest of this page holds against a bad diff. It also holds where workshop is killed partway through the write. It can't hold against an agent that runs its own code. That code runs as you, so it can:

- Write a protected file by script. The run doesn't stop to ask you.
- Fake your yes. A script can call `workshop apply-edit` the way the board does.
- Edit the state workshop keeps for the run, such as its record of the diff.
- Swap a folder for a link during the write. The new files then land outside the worktree.

The [deny list](../../../../docs/reference/safety.md#safety) refuses agents `workshop apply-edit`. It matches the text of a command, so a script gets past it. Check the PR for changes you gave no yes to. The PR won't have files that landed outside the worktree.

### Your git setup can't change the diff

An agent can set git filters and attributes, or swap the objects git keeps. Workshop works out the new bytes in a fresh git folder. It deletes the folder afterwards. That folder shares no objects, hooks or config with the repo or with you.

Workshop writes those bytes itself, then checks that each file holds them.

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
- The name `.<name>.workshop` is taken beside a file in the diff, by a file or a folder. Workshop needs that name for its own copy.
- A file has no reason, or the agent left an `ask.md` too.
- The step is a read-only one.

### Bad diffs stop the run in the end

The `rounds` of the [profile cell](../../../../docs/reference/pipelines.md#pipelines) sets how often a step can try again. The default is 2.

The next bad diff stops the run with the last reason. Your note or a retry there gives it fresh tries.

The run folder [keeps the diffs](../../../../docs/reference/run-files.md#run-files).
