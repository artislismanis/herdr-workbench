# The decision log

Workshop keeps a log of who approved what, and when. It is `audit.jsonl` in `~/.local/state/workshop`. Each entry holds the hash of the one before. An edit breaks that chain. `workshop audit verify` checks it.

## What gets an entry

- The verdict of each step, empty where it gives none. Those of a second AI review and a second check too.
- A match of a [diff rule](diff_rules.md), as `rule_hit`.
- Your yes or no at a gate, as `approved` or `rejected`. This holds for each proposal of a sweep too. There, a note counts as `rejected`.
- Your go on a merge, as `approved`.
- A stopped step you passed by hand, as `overridden`. Each step that a `send-to` passed for you has its own entry. A diff you applied to a protected file and hooks you accepted are here too.
- A draft that auto-approve marked ready, as `auto_approved`.

One log covers all your repos. It starts with the first entry, and older events are not copied in. An answer to a question and a merge by the tick have no entry here. A retry has one only where it accepts hooks. The rest is in [`events.jsonl`](../../../../docs/reference/events.md).

## Who gave the answer

`by` in a yes, no or pass has one of these:

- `board`: a key on your board.
- `terminal`: a terminal of yours that no Claude session runs in.
- `session`: a Claude session, or a script with no terminal.
- `comment`: your comment on the work item. It can pass a stopped step but never answer a gate.
- `workshop`: workshop itself, for `auto_approved`.

Workshop writes the entry before your answer acts. Where it can't write, your answer does nothing. The run stays where it was and the command says why.

## Check the log

`workshop audit verify` writes nothing. On a whole log it prints the count of entries and exits 0. Otherwise it exits 1 and says what is wrong, with the number of each bad line.

- It finds an edited line, and one that someone took out or moved. It finds one put in before the end.
- `audit.json` beside the log holds the count and the last hash. It lets the check find lines cut off the end.
- A line cut short by a crash fails too. The next entry starts on a new line, and later ones still check.
- A log one entry ahead of `audit.json` passes. A crash between the two writes leaves it so.

## What it can't prove

- Someone who can write both files can build the whole chain again.
- Someone who can write the log can add one sound entry at its end.
- With both files gone, the check says there are no entries.

Deny rules [refuse writes](../../../../docs/reference/safety.md#what-an-agent-is-kept-from) to both files by run agents and the Principal. A script can get past that. Keep a copy elsewhere if you need more proof.
