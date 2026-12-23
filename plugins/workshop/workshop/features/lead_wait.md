## The wait of a lead

`workshop wait` waits until something needs the Lead. It then prints that and ends with exit code 0. A lead reads its whole chat again at each call, and most looks find nothing new. The wait makes those looks with no model.

The Lead runs it as a background command and starts it again after each wake. `workshop wait <repo>/<key>` is for the lead of the workstream that holds the ticket. Workshop refuses it to run agents, as the lead then misses what their wait printed.

`workshop wait --running` says whether a wait runs. A second wait for the same lead takes over, and the first one ends.

### What wakes a lead

Every 5 minutes the wait runs the checks of [`workshop focus`](focus.md). Any line wakes the Lead. In between, the wait reads new events from the log. These wake the Lead:

| Event | When |
| --- | --- |
| `waiting` | A run waits for the person, and still does |
| `lead_left` | The lead agent left a stop to the person, and the run is still stopped |
| `base_red` | A merge left its base red |
| `write_gave_up` | Workshop gave up on a ticket write |
| `decided` | The person answered on the board or in a terminal, not through a chat |

No other event does. A merge, a finish, a send-back and a retry are such events. A plain stop wakes the Lead through the `stopped` check, once that is due.

A workstream lead wakes for its own tickets alone. A line has to name one of them or its PR. An event has to come from a run of one. `base_red` comes from no ticket, so it never wakes this lead.

A failed read is the exception. It wakes the lead where that check can name any ticket.

### The same thing once in 30 minutes

The wait tells the same thing once in 30 minutes, also after a restart. Two lines that differ in a count alone are the same thing. Another run is a new thing. Each lead has its own record, in `wait-lead.json` or `wait-<workstream>.json` in the state folder.

The record also holds how far the wait has read and when it last looked. The next wait then prints events from the time when none ran. It looks again 5 minutes after the last look.

A failed read gives a line that starts `Can't tell`, under the same rule. The wait reads the config again at each look. After an install of workshop it starts again on the new code, which wakes nobody.

### A fresh chat past 150,000 tokens

Past that size, the wait adds a line on it to what it prints. The size is the input of the last turn. The lead then writes a handover file and starts a fresh chat from it.

- The Lead writes `~/.local/state/lead-handover/lead.md` and runs `workshop lead --fresh`. That opens a new Lead tab and tells the new chat to read the file. It then closes the old tab. Nobody has to be there.
- A workstream lead writes `<workstream>.md` in the same folder. It asks the person to close its tab and open it again. Each open is a fresh session.

A handover is unused until a chat starts from it. `workshop lead --fresh` stops where there is no unused one. With the tab closed, `L` on the board starts from an unused one too. Without one, it picks up the last talk.

The leads alone can write in that folder. A workstream lead can't write the handover of the Lead.
