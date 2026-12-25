## Installing from the tick

The tick can install a new `main` of workshop, which saves pulling by hand. Add `install` to `[lead] act` to turn it on. It is off by default, and works without `land` and `merge`.

```toml
[lead]
act = ["install"]
```

Each `workshop tick` from the installed copy does this last. It fetches `main` and looks for commits the installed clone lacks. Git alone decides that, so the tick does nothing for commits you pulled by hand.

It then runs the same steps as [`workshop update`](../../../../docs/reference/commands.md#this-machine). Unlike that command, it goes ahead while agents work.

A step of the tick that fails does not stop the install. A bad config stops it, and so do Python files of workshop that do not load.

Reopen the board after an install, as it runs the old code.

### What waits

The tick waits while any of these is true, and you get no notice:

- A check on `main` has failed, is still running or is missing.
- GitHub is offline, or gives an error on the checks.
- A host that workshop reads does not resolve.
- The fetch fails or runs past its limit.
- Another command holds the lock, or git meets one such as `index.lock`.

The tick waits up to 3 minutes for the lock of workshop. Past that it prints one line and leaves the commit to the next tick.

The tick leaves the clone as it was when git meets a lock. A crashed git can leave one behind, and the board then says workshop is behind `main`. Find the `.lock` path in [the journal](../../../../docs/how-to/run-on-a-schedule.md#running-it-on-a-schedule) and delete the file once no git command runs.

Git can move the files and then stop at its own lock. The tick puts the files back. It leaves them alone where `HEAD` has moved, say by your own `git pull`.

### A fault on the machine

A dead GitHub token is a fault on the machine. It fails the doctor on any commit.

After a failed doctor, the tick puts the old commit back. It then runs `workshop doctor --no-launch` on it. The new commit waits where the old one prints all its `FAIL` lines.

Lines match in any order. Any two words with a digit match, unless they hold a `/`. With no `FAIL` line, the two doctors must say the same.

- You get one notice with the `FAIL` lines. The log gets one `check_failed` event.
- While it waits, each tick runs the doctor of the installed version. It installs nothing.
- Once that doctor passes, the same tick tries the newest commit on `main`.
- Anything under [What waits](#what-waits) can still hold that commit, such as a red check. `workshop focus` then gives no reason, as the fault is over.

Take `install` out of `[lead] act` and the tick skips both the doctor and the install. `workshop focus` then leaves out the reason for a waiting commit.

The installed doctor can be wrong itself. While a commit waits, a fix for that doctor waits too. Run `workshop update` by hand to install the fix.

### What fails

A failed install or doctor puts the clone back. A clone the tick can't move fails too, and stays as it is. That covers local changes, a detached `HEAD`, another branch and commits of its own.

A git lock can end here too. That takes an undo that fails, or a `HEAD` that moves during it.

The tick marks a failed commit and leaves it alone, unless that commit waits. A waiting commit is marked once it fails in some other way.

You get one notice with the commit and the reason. The log gets one `check_failed` event. The tick [hides tokens](hide_tokens.md) in the saved reason, the event and the notice.

The tick leaves a marked commit alone until `main` has a newer one. You can still try it with `workshop update`. [`workshop focus`](focus.md#the-lines-worst-first) gives the reason [in quotes](lead_wait.md#quotes-mark-text-from-an-agent), cut at 500 characters.

The tick saves the commit in `workshop-install-failed.json` before the clone moves. A tick killed during the install or the doctor runs leaves it marked. Later ticks don't finish a half-done install, so press `u` on the board.
