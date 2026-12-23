## Installing from the tick

The tick can install a new `main` of workshop, which saves pulling by hand. Add `install` to `[lead] act` to turn it on. It is off by default, and works without `land` and `merge`.

```toml
[lead]
act = ["install"]
```

Each `workshop tick` from the installed copy does this last. It fetches `main` and looks for commits the installed clone lacks. Git alone decides that, so the tick does nothing for commits you pulled by hand.

It then runs the same steps as [`workshop update`](../../../../docs/reference/commands.md#this-machine). Unlike that command, it goes ahead while agents work. It installs even where the tick could not read a repo.

Reopen the board after an install, as it runs the old code.

### What waits

The tick waits while any of these is true, and you get no notice:

- A check on `main` has failed, is still running or is missing.
- GitHub is offline, or gives an error on the checks.
- A host that workshop reads does not resolve.
- The fetch fails or runs past its limit.
- Another command holds the lock.

### What fails

A failed install or doctor puts the clone back. A clone the tick can't move fails too, and stays as it is. That covers local changes, a detached `HEAD`, another branch and commits of its own.

You get one notice with the commit and the reason. The log gets one `check_failed` event. The tick leaves that commit alone until `main` has a newer one, but `workshop update` can try it.

The tick saves the commit in `workshop-install-failed.json` before the clone moves. Where something kills a tick during the install, later ticks leave that commit alone. They don't finish a half-done install, so press `u` on the board.
