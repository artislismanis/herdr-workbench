## Denied calls

The prompt of each step tells the agent not to do a denied command another way. Where the work can be finished without the command, the agent leaves it out, goes on and lists it in its report. It stops and asks only where the work can't be finished. It is told to name the tool. It says in words what the command was for and what denied it. It copies no value from the command or the message.

The Principal is told to review such a stop first and decide it. It takes it to you only where the risk and the effect are high. A change to a guard is one case. So is something git can't undo. It never tells the agent to get round the denial. It also puts the rule for agents, above, in the task of each agent it starts. These are instructions, so workshop doesn't enforce them.

One exception is a slip in a path. The agent can repeat the call with the full path to its own worktree or scratch folder. It says so in its report. A way named in your workflow choices or in the step prompt stays open.

Workshop tells each step and the Principal to save text with Write and Edit. A deny rule reads every word of a Bash command, the saved text too. Write and Edit run nothing.

At the end of each round, workshop logs a `denied` event for each denied call, subagents included. It holds the run, step, tool and kind of rule. It holds no text from the call.

| Kind | What denied it |
|---|---|
| `bash_rule` | A deny rule on a Bash command |
| `tool_rule` | A deny rule on another tool |
| `path_rule` | A deny rule on a path |
| `auto_mode` | The check of auto mode |
| `safety_check` | The built-in safety check of Claude Code |
| `guard` | The acting guard of workshop, or its [guard on spacing](../../../../docs/reference/safety.md#spaces-between-words) |

These aren't denials and aren't counted:

- A hook that asks for a step first, such as loading a skill
- A message that asks for the same call again
- A block by the hook of another plugin
- A command that failed by itself
- Output that quotes a denial

### What leaves the machine

A denied command can hold a token. Workshop keeps its text off work items, PRs, reports and notices. It keeps it out of the event log too.

- After a denial, a stop sends none of the agent's words. It sends one fixed line and up to three denied calls. The board has the rest.
- Each call shows as a program and rule, such as `curl` under `Bash(curl *)`. Workshop names the program only where the rule does. With no Bash match, you get the type of rule. `~` stands for your home folder.
- The `refused` event holds the same lines. The `hidden_touched` event names a denied Bash call as `Bash` alone.
- Workshop also cleans other text as it goes out. That covers the log, notices, comments, PRs, replies, reports and new work items. It covers review notes in hunk too.
- It cuts each denied command, its lines and its parts. Pieces under eight characters stay. So does the body of a heredoc.
- Plain words from the quoted text of a search stay, as below.
- The calls that workshop names keep their rules. Workshop cleans a rule that an agent writes.
- The words you type at a stop stay, apart from tokens the scanner flags.
- It also cuts each value the token scanner flags in the command, wherever it shows.
- A stop never quotes the pane.
- Tokens the scanner flags are cut from the text above, even with nothing denied.
- A sweep cleans each report it copies by the denials of the run that wrote it.

Say a denied search is for `"amber lamp|quiet harbour|stone bridge"`. An agent can still write each of the three phrases in a PR. Workshop splits a command at marks such as `|` and `;`, inside quotes too. It leaves a part in the text only where all of these are true:

- It lies inside quotes, as an argument of `grep`, `egrep`, `fgrep`, `rg` or `git grep`. `sudo` or `NAME=value` can stand in front.
- Its words are letters only, with a capital at the start at most.
- Its first word is no program on the `PATH` and no command of the shell itself.
- No denied command has the same words outside the quoted text of a search, such as in a password or a comment.

Workshop cuts the part where it can't read the command for sure. An open quote is one case. A long text inside about ten levels of brackets or more is another. Workshop also cuts the part where the search is inside brackets or other quotes. One case is `bash -c '...'`.

A password made of plain words alone can get out this way. It does if it was in a denied search and an agent writes it in its own text.

The scanner can't flag a password with no known shape. If an agent copies one into its own text, it goes out. So does a command the agent rewords. Commit messages and committed files aren't cleaned.

Claude Code deletes old transcripts. After that, workshop can't cut the commands a run was denied. A password the scanner can't flag then goes out.

The pane of the agent has the full command, and stays open while the run waits.

### Counts

`workshop stats` lists the counts, most first. `--json` has them under `denied`.

The count rests on how Claude Code words each denial. If a wording changes, its kind drops to zero with no error. A round that never ends logs nothing, such as in a dropped run. Calls by the Principal and its agents aren't counted.
