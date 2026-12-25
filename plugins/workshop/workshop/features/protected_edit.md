## Changing a protected file

A protected file is any `.mcp.json` or any file in a `.claude` folder, however deep. An agent can't change one alone. It writes a diff and stops.

You read the diff and decide. `.claude/settings.local.json` belongs to workshop. No diff can touch it or make a folder of that name.

### Answer the stop

Press `a` on the run. The card counts [the rights that change](#the-terminal-lists-the-rights-it-can-find), by label. It has each file and its reason. It gives the number of lines that go in and out. It holds no diff, and no key on it applies one.

Press `enter` on the first row to open a terminal beside the board. You can also run `workshop apply-edit <repo>/<key>` in a terminal of your own. It prints the work item, the rights, the files, the reasons and the whole diff.

Type `yes` to put that diff in the worktree. `apply` does the same, and capitals don't matter. Any other word leaves the run as it was, and so does closing the pane.

- To turn the diff down, type a note on the card. The agent gets it.
- A `yes` or `apply` typed on the card does nothing.
- `retry`, `override` and a comment on the work item never apply the diff. The next agent hears that it wasn't applied. `workshop answer` is refused here.
- `workshop events` lists your yes as a `decided` event.

### The terminal lists the rights it can find

The list is above the diff, one line for each change. Workshop reads it from the bytes a yes writes, by plain code. No model takes part. A line starts with one of these:

| Label | What changed |
|---|---|
| `Adds a right:` | An allow rule or an extra folder is new |
| `Changes the permission mode:` | `defaultMode` has a new value |
| `Takes away a limit:` | A deny rule or an ask rule has gone |
| `Adds a hook:`, `Changes a hook:`, `Takes away a hook:` | A hook in settings, or `disableAllHooks`, which turns off every hook |
| `Adds an MCP server:`, `Changes an MCP server:`, `Turns on an MCP server:` | A server in `.mcp.json` that is new, changed or gone, or a setting that turns one on |
| `Sets a command that Claude Code runs:` | A command in settings, such as `statusLine`, or a `!` command in a skill or command file. The line has the whole setting where it holds more than a command |
| `Turns on a plugin:` | A plugin in `enabledPlugins` |
| `Changes the top of a file:` | A field for tools, hooks, servers, memory, shell or permission mode, in a skill, command or agent file |
| `Adds a script:`, `Changes a script:` | A file in a `.claude` folder that an agent may run. It is new, changed or gone |
| `Changes another setting:` | Any other key in a settings file, and a rule that makes the rights smaller |
| `Can't read:` | A file workshop can't read for rights |

An agent file with no `tools` field gives its agent every tool that isn't in `disallowedTools`. `Changes the top of a file:` says so for a new file or where the field goes.

### The list can miss a right

Read the diff too, even where the list is empty.

- The words of a skill, a rule or an agent file can steer an agent. The list has none of them.
- The list has the name of a script, and not what it does.
- A script is a file you can execute or one that starts with `#!`. A file whose name lacks a data ending, such as `.md` or `.json`, is one too. A hook can run a data file, and the list doesn't call that a script.
- At the top of a skill, command or agent file, workshop reads simple `key: value` lines. A key in quotes or a key given twice gives `Can't read:`.
- Workshop counts each `` !` `` and `` ```! `` in a changed Markdown file under `.claude`. Where they outnumber the new commands in the list, it prints `Can't read:`. Plain text counts, and so does a mark from before the diff.
- A changed `plugin.json`, `marketplace.json`, `hooks.json`, `monitors.json` or `.lsp.json` gives `Can't read:`.

### The PR text names each file a yes changed

The `## Protected files` section has a line for each file, with the reason the agent gave. A reviewer of the PR never saw the stop. A script can change such a file again after your yes. Read the line as a pointer and not as an approval of the file.

- Where the text lacks a line, workshop adds it. Where the words differ, workshop puts its own back. It takes the line out once the branch leaves that file as it was.
- Two diffs to one file give one line with both reasons.
- A push to an open PR by any run adds the files of that run. That holds for a fix and a reply too. The rest of the text stays.
- Where GitHub refuses the edit, the push stands. The log has the reason, and each tick tries again.
- A line you take out comes back with the next push.

### A yes covers rights and hooks too

New rights can take effect at once in this run, before you review the PR. A yes also accepts the new hooks in the diff. The terminal lists each one above the diff.

Where the checkout already holds hooks you haven't accepted, a yes accepts none. The terminal says so, and the old hooks [stop the run](../../../../docs/reference/safety.md#safety).

### No text in a diff can pass for another line

Workshop makes the diff from the bytes a yes writes. The new text of a copy or a rename is there in full.

- Each line of the diff has its number in front. Workshop asks the terminal for its width and cuts a long line into rows. The first row alone has the number. So spaces can't push the end of a line into what looks like a new one.
- Above the diff, each further row of a long line has a `>` in the left margin. The margin of a first row is blank.
- A tab, a control code or a mark that turns text around prints as a code such as `<U+202E>`. That holds for all the text above the diff too.
- A character such as `漢` takes two columns. Characters such as `☰`, `§` and `é` take two in some terminals and one in others. Workshop leaves two columns for each character from `U+00A1` up.
- The question gives the number of lines. Scroll up to line 1 before you answer.

### Workshop takes no yes to a diff it can't show

A full disk can stop workshop from making the diff. `workshop apply-edit` then prints the reason and stops. The run still waits. Clear the cause, then run the command again.

Type your yes in a terminal. Workshop refuses one that a script pipes in. It also stops where the terminal has under 40 columns. If the width changes after the diff prints, workshop applies nothing. Run the command again.

The diff can also change before you run the command. Workshop then says so in place of the diff. Type `yes` there to have workshop check the new diff. That applies nothing.

A bad diff goes back to the agent. For a good one, run the command again to read it.

### A yes comes from you alone

Workshop refuses a yes from the Principal, a Claude session or the timer. No setting changes that. A script an agent writes [can get past it](#what-a-yes-cant-promise).

The Operator leaves this stop to you.

`workshop decide` can't apply one either. It refuses `apply`, `yes` and the like, and sends nothing. Anything else goes to the agent as a note.

Your yes is for the diff you saw. The yes carries one hash over every path, with the bytes before and after. A later change to the diff or to one of those files voids your yes. The terminal says so, and you get a new stop.

Workshop also checks the fit again before it applies the diff. A diff that fails goes back to the agent with the reason.

### After a stop partway, workshop asks for your yes again

If workshop stops partway through the write, the run still waits. The card says the edit may be half in place. Run the command and say yes again to finish it. No tick does that for you.

- The second yes works from the bytes you saw. The terminal prints the diff of those bytes, even if `protected-edit.md` has gone. Each file must hold its old or its new bytes.
- A note, `retry`, `override` or a drop writes nothing. The log says which files may hold part of the change. Unless you drop the run, the agent hears it too.
- Workshop refuses a restart at this point. Finish the edit, send a note or drop the run first.
- Workshop writes each file as `.<name>.workshop` first, then swaps it in. It removes any such copy that a stop left. The log has the name of any copy it can't remove.
- Where a write fails, workshop puts the old files back. The agent gets the reason.
- Where the old files can't go back, the run waits with the reason. Clear the cause and say yes again.

### What a yes can't promise

The checks above stop a bad diff. They also cope with a kill during the write. They can't stop an agent that runs its own code. That code runs as you, so it can:

- Write a protected file by script. The run doesn't stop to ask you.
- Fake your yes. A script can pose as the board and call `workshop apply-edit` with the hash of the diff. That form asks no question, and the board never sends it.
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
