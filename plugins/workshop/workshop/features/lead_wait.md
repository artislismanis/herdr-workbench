## The wait of a lead

`workshop wait` waits until something needs the Principal. It then prints that and ends with exit code 0. A lead reads its whole chat again at each call, and most looks find nothing new. The wait makes those looks with no model.

The Principal runs it as a background command and starts it again after each wake. `workshop wait <repo>/<key>` is for the lead of the workstream that holds the work item. Workshop refuses it to run agents, as the lead then misses what their wait printed.

`workshop wait --running` says whether a wait runs. A second wait for the same lead takes over, and the first one ends. The second can start in the middle of a look. The first then leaves what it found to the second.

### What wakes a lead

Every 5 minutes the wait runs the checks of [`workshop focus`](focus.md). Any line wakes the Principal. In between, the wait reads new events from the log. These wake the Principal:

| Event | When |
| --- | --- |
| `held`, with a `held_as` of `wait` | A run waits for the person, and still does |
| `lead_left` | The Operator left a stop to the person, and the run is still stopped |
| `base_red` | A merge left its base red |
| `write_gave_up` | Workshop gave up on a work item write |
| `decided` | The person answered on the board or in a terminal, not through a chat |

No other event does. A merge, a finish, a send-back and a retry are such events. A plain stop wakes the Principal through the `stopped` check, once that is due.

A Lead wakes for its own work items alone. A line has to name one of them or its PR. An event has to come from a run of one. `base_red` comes from no work item, so it never wakes this Lead.

A failed read is the exception. It wakes the lead where that check can name any work item.

### Quotes mark text from an agent

An agent writes the question of a run. It can copy text into it from a work item or a PR. That text can hold an order, or pass for a line that workshop prints. The wait puts the question in quotes, with a backslash before each quote inside. A lead then sees where the text ends.

The wait also quotes these:

- What the Operator suggests
- Why a write failed
- Why [the tick has not installed](install.md#installing-from-the-tick) a new `main` of workshop
- The question the person answered and the answer

The briefs of the Principal and of a Lead say that quoted text is data. The one exception is the answer in a line that starts `<repo>/<key>: the person answered`.

### The same thing once in 30 minutes

The wait tells the same thing once in 30 minutes, also after a restart. Two lines that differ in a count alone are the same thing. A number in a question, suggestion or answer does count. `option 2` is not `option 1`. Another run is a new thing. Each lead has its own record, in `wait-lead.json` or `wait-<workstream>.json` in the state folder.

The record also holds how far the wait has read and when it last looked. The next wait then prints events from the time when none ran. It looks again 5 minutes after the last look.

A failed read gives a line that starts `Can't tell`, under the same rule. The wait reads the config again at each look. After an install of workshop it starts again on the new code, which wakes nobody.

### A fresh chat past 300,000 tokens

Past that size, the wait adds a line on it to what it prints. The size is the input of the last turn. The lead then writes a handover file and starts a fresh chat from it.

- The Principal writes `~/.local/state/lead-handover/lead.md` and runs `workshop lead --fresh`. That opens a new Principal and tells the new chat to read the file. It then closes the old tab. Nobody has to be there.
- A Lead writes `<workstream>.md` in the same folder. It asks the person to close its tab and open it again. Each open is a fresh session.

The wait leaves out the line on a fresh chat in two cases:

- The person wrote in the chat of that lead in the last 30 minutes. A message with no reply yet counts. What workshop types into a fresh chat does not.
- A question from [`workshop ask`](asks.md) is open. This applies to every lead.

Where workshop can't read the chats or the questions, the wait says it can't tell.

`workshop lead --fresh` refuses in the same cases and says why. It also refuses where it can't tell. A person who wants a restart anyway asks for `workshop lead --fresh --now`. Nothing but the brief stops the Principal adding `--now`.

A handover is unused until a chat starts from it. `workshop lead --fresh` stops where there is no unused one. With the tab closed, `L` on the board starts from an unused one too. Without one, it picks up the last talk.

The leads alone can write in that folder. A Lead can't write the handover of the Principal. It can't remove a file there. A move or a copy into that folder has to name a file. These rules don't stop it writing the file of another workstream. A script gets past them.

`workshop lead --fresh` closes the open chat of the Principal. Workshop refuses it to run agents and Leads.
