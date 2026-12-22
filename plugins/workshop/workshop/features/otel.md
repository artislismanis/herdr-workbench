## Events in the telemetry store

Each tick sends the new lines of `events.jsonl` to your telemetry store. Each line goes as an OTel log record, under the service name `workshop`. The file stays the source of truth.

Workshop takes the endpoint, headers, private CA and `host` label from your Claude settings. It reads them in the `env` block. It sends JSON over HTTP, so `grpc` sends nothing. It connects straight to the endpoint and uses no proxy.

A send adds at most 5 seconds to a tick. After a failed send, the events wait and go out in order. The tick and `workshop doctor` say why.

After a failed send, events go one at a time until none wait. A slow store then gets them through. An event the store won't take holds up the later ones. `workshop doctor` names it and gives the error, so fix that cause. `events.jsonl` keeps every event.

A store can also accept a batch and reject some events in it. Workshop doesn't send those again. It prints the count, and `workshop doctor` keeps the total. `workshop send-past` then fails.

`workshop send-past` sends the events from before telemetry was on. [Track Claude Code spend](../../../../docs/how-to/track-claude-code-spend.md#workshops-events) has the steps.

## Which fields leave your machine

Workshop sends a field marked as an id, a name or a number. A field with no mark counts as free text and stays on your machine. That covers reasons, notes, titles, questions, commands, file paths and the logins of people.

To send a new field, add `mark=ID`, `mark=NAME` or `mark=NUMBER` to its `Field`. A flag is a `NUMBER`.

Claude Code tags its telemetry with `repo`, `ticket` and `step`. It also tags `round`, `model` and `session_id`. A field with one of these names must mean the same.

If it doesn't, set `sent_as`. The `round` of a `finding` goes out as `step_round`. A `ticket` naming another ticket goes out as `other_ticket`.
