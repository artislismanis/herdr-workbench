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

### What fails

A failed install or doctor puts the clone back. A clone the tick can't move fails too, and stays as it is. That covers local changes, a detached `HEAD`, another branch and commits of its own.

A git lock can end here too. That takes an undo that keeps failing, or a `HEAD` that moves during it.

You get one notice with the commit and the reason. The log gets one `check_failed` event. The tick leaves that commit alone until `main` has a newer one, but `workshop update` can try it.

The tick saves the commit in `workshop-install-failed.json` before the clone moves. Where something kills a tick during the install, later ticks leave that commit alone. They don't finish a half-done install, so press `u` on the board.
