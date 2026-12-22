## Events in the telemetry store

Each tick sends the new lines of `events.jsonl` to your telemetry store. It does this where you set up telemetry for Claude Code. Each line goes as an OTel log record, under the service name `workshop`. The file stays the source of truth.

Workshop reads the `env` block of your Claude settings. It takes the endpoint, headers, private CA and `host` label from there. It sends JSON over HTTP, so it sends nothing where the protocol is `grpc`. `workshop doctor` says so.

A store that is down or slow adds at most 5 seconds to a tick. The events wait and go out in order later. The tick says why once. `workshop doctor` says it for as long as sends fail. Both count the events the store refused, which are skipped.

`workshop send-past` sends the events from before telemetry was on. [Track Claude Code spend](../../../../docs/how-to/track-claude-code-spend.md#workshops-events) has the steps.

## Which fields leave your machine

Workshop sends a field marked as an id, a name or a number. A field with no mark counts as free text and stays on your machine. That covers reasons, notes, titles, questions, commands, file paths and the logins of people.

To send a new field, add `mark=ID`, `mark=NAME` or `mark=NUMBER` to its `Field`. A flag is a `NUMBER`.

Claude Code tags its telemetry with `repo`, `ticket`, `step`, `round`, `model` and `session_id`. A field with one of these names must mean the same. If it doesn't, set `sent_as`. The `round` of a `finding` goes out as `step_round`. A `ticket` naming another ticket goes out as `other_ticket`.
