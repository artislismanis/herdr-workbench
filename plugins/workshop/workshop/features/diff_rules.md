# Diff rules

A repo can name files and commands that need a person. Workshop checks each agent step against those rules as it ends. The rules are off until you add a file, and workshop has none of its own.

## Add a rule

Put this in `.workshop/diff-rules.toml` and merge it to the base branch:

```toml
[[rules]]
purpose = "database migrations"
action = "gate"
paths = ["migrations/**"]

[[rules]]
purpose = "no forced push"
action = "refuse"
commands = ["git push *+*", "git push *--force*", "git push -f*", "git push * -f*"]
```

- `purpose` says why, in the words you'll read at the stop.
- `action` is `gate` or `refuse`.
- `paths` are globs from the root of the repo. `*` stays in a folder and `**` crosses folders. Case makes no difference.
- `commands` are deny rules without their `Bash(...)`. `*` takes any text.

Rules for you alone go in `~/.config/workshop/repos/<repo>/diff-rules.toml`. Both files apply. Where a `refuse` and a `gate` both match, the run stops. `workshop doctor` fails on a file it can't load.

## Gate and refuse

`gate` holds the run before its next step. Your yes sends it on. Your no takes your note back to the step that made the change. Answer on the board or the command line, as a comment on the work item never counts.

`refuse` stops the run. Undo the change, then retry. The run stops again if the change is still there. A pass takes it as it is.

- Your yes or pass is for the content you saw. A later step that changes the file again asks again.
- Nothing undoes a command. Workshop stops once for each time it ran.
- The stop, the work item and the logs hold the purpose of a command rule. They never hold the command.
- Each match is a `rule_hit` event, and has an entry in [the decision log](audit.md).
- In a stack, an agent step holds the branch still. It moves again once these rules and the check for secrets pass, or you say yes or pass.

## What counts

Workshop compares the worktree at the start of the step with the worktree at its end. That takes in files nobody committed. It leaves out these:

- A file that git ignores, unless someone committed it.
- A new file in a folder of tool output, such as `node_modules` or `.venv`.
- A file that matches the branch the PR goes to, such as one a merge brought in.
- In a stack, a file that a merge brought in from the foot and nobody changed since. A file the step itself set back to what the foot holds still counts.
- What an open PR held before the run.
- Files in a read-only step, as [another check](../../../../docs/reference/safety.md#safety) stops one that edits.

The commands come from the transcripts of the step and its subagents. A denied command never counts.

Workshop reads the rules from the base branch, at the foot of a stack. A branch can't relax its own rules. The run stops where git can't read them or a file doesn't load.

## Commands it can't read

Where a repo has a command rule, a step with no transcript stops the run. A command that workshop can't take apart does too, whatever it runs. An open quote, bracket or heredoc is one cause. Workshop also stops where it can't be sure how Bash reads a command:

- A sum or an index with more than names, numbers, brackets and arithmetic signs. `$(( $(date +%s) - 5 ))` stops, and so does `$(( ${n} + 1 ))`.
- A `case` inside round brackets, such as `$(case ...)`.
- A heredoc whose end word has more than letters, digits, `_` or `-`. A line in its body that starts with the end word stops the run too.
- A `function` or `coproc`, unless it is `function f {`, `function f() {`, `coproc X {` or `coproc` with a plain command. A shell keyword in the first two words after `coproc` stops the run, so `coproc echo done` does too.
- Backticks with a quote, a `\`, a `#` or a `<` in them.
- Other unusual text, such as `${ ls; }` or a `#` right after a `)`.

Workshop stops only once for such a command. Retry or pass, and the run goes on.

## What it can't do

The rules catch mistakes. They are no wall against an agent that sets out to cheat.

- An agent can move the base branch in the clone, such as `origin/main`, with `git update-ref`. Workshop then reads the wrong rules. It can miss changed files too.
- It looks once the step has ended. A push from inside the step has gone out by then. Use the [deny list](../../../../docs/reference/safety.md#what-an-agent-is-kept-from) to stop a command before it runs.
- It can miss rare forms of Bash. It can miss those of zsh too, such as `repeat 2 git push`.
- Text that a command runs gets past a rule. That goes for a script, the body of a heredoc and the quotes of `bash -c`, `eval`, `trap` or `[[ -v ... ]]`.
- A rule matches the words as written, from the start of a command. `git -C`, `'git' push`, `\git push`, `$cmd push`, `{git,push}`, `sudo -u me git push` and `>out.txt git push` each need their own.
- The first rule you add while a step runs starts with the next step. Where rules were on already, a new one applies to the running step.
