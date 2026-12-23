## What workshop focus says

`workshop focus` prints only what needs action, worst first, and `Nothing neglected` otherwise. The Lead runs it first at every look. It reads runs, logs, the last poll and GitHub, and changes nothing.

`workshop focus --top <repo>/<key>` sets the top item. A run agent and a workstream lead are refused it. `--json` prints `top` (`item`, `step` and `minutes`) and `lines` (`check`, `text` and `unread`).

A line that starts `Can't tell` means a read failed, so treat it as unchecked, never as a pass.

### The lines, worst first

| Check | It prints when | What to do |
| --- | --- | --- |
| `top` | The top item is stuck, has no live run or has landed. With none set, work is live or queued | Unblock it, start it or set the next |
| `red_base` | A base branch has a failed check | Fix it before any merge |
| `stopped` | A run is stopped past `stopped`, and isn't snoozed, settled or waiting on data | `workshop retry` with a note |
| `quiet` | An agent and its helpers have logged nothing past `quiet` | Read its pane |
| `double` | Two running runs are on one pull request | Stop one |
| `clash` | A pull request clashes with its base, and nothing is clearing it | `workshop fix-conflict` |
| `held` | A run is held for a file past `held` | `workshop pass`, if they share little |
| `not_asked` | A plan is held before its gate, so `workshop needs-you` lacks it | Lift the hold or tell the person |
| `small_diff` | The other run has changed `small_diff` lines or fewer of the shared file | `workshop pass` |
| `send_backs` | A running run was sent back `send_backs` times or more | Ship it, change the design or drop it |
| `growing` | A review sent a run back with `growing` blocking faults or more, and nobody has steered it | Change the design |
| `rework` | More than `rework` send-backs in the last hour | Find what they share |
| `slow_step` | A step that writes code has run past `slow_step` | Read its pane |
| `cap` | More runs are going than `max_active` | Start nothing |
| `load_high` | Load is over the number of cores | Start nothing |
| `early` | A pull request has a pass while another review or fix of it runs | Wait |
| `ready` | An independent review passed the commit at its head, and checks have been green past `ready` | `workshop merge` |
| `not_installed` | Merged commits of workshop aren't installed | `workshop update` |
| `old_plugins` | A plugin from a repo in your config has a newer version | `claude plugin update` |
| `unlabelled` | A queued ticket lacks a size or risk label | Add them |
| `queue` | Queued tickets would take the runs past `max_active` | Check you want them all |
| `free_slot` | A slot is free, the load is low and nothing is queued | Start the next ticket |

`ready` and `early` count only the independent reviews workshop ran. A check by another agent is not seen.

### Limits

Set any of them in a `[focus]` table. Each is in minutes, but for the counts `send_backs`, `rework` and `growing`, and `small_diff` in changed lines.

| Setting | Default |
| --- | --- |
| `send_backs` | 2 |
| `quiet` | 15 |
| `held` | 10 |
| `stopped` | 10 |
| `top_item` | 10 |
| `slow_step` | 30 |
| `ready` | 5 |
| `rework` | 6 |
| `growing` | 6 |
| `small_diff` | 20 |
