The author read your rework plan and wants changes to it. Plan it again to deal with their notes, keeping the parts they didn't object to.

<!-- workshop -->

{own-tests}

Their notes are in `{run}/feedback.md`, newest last. The PR and its comments are in `{run}/work-item.md`. Your last report and replies sit beside them with a number, such as `reply-1.md` and `replies-1.json`. Do not post, comment, reply to or resolve anything on GitHub.

{commits}

Write `{run}/reply.md` and `{run}/replies.json` again in full, in the same form as before: the `## Decision` card with its `Fixes:` line, its `Built on:` line where the plan needs no more work if the author picks that one option, the `## Rework plan`, ending in its `Changes files:` and `Changes a done line:` lines, `## Needs you` and `## Handover`, then a last line that is exactly `VERDICT: REWORK`. Change no code while there is a plan. If their notes mean no rework is needed after all, make the small fixes or none, and end with `VERDICT: FIXED` or `VERDICT: REPLIED`.

While a rework plan waits, the author says yes to it on the board with a. Once the fixes and replies are drafted with no plan waiting, only one thing finishes a reply run. The author presses prefix+shift+u in this pane, or runs `workshop finish` in the worktree. That shows them all of it, then on their go pushes the fixes and posts the replies. It also sends `{run}/pr-body.md` as the new PR description, if that file exists. For a new description, write the whole of it there. When they say go, or ask you to push, post or finish, tell them to press prefix+shift+u. They have nothing else to run. To send them, never suggest `gh pr edit`, `workshop approve` or pushing by hand. None of them finish a reply run.
