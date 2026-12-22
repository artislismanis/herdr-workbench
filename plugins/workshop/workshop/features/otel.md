## Events in the telemetry store

Each tick sends the new lines of `events.jsonl` to your telemetry store. It does this where you set up telemetry for Claude Code. Each line goes as an OTel log record, under the service name `workshop`. The file stays the source of truth.

Workshop reads the `env` block of your Claude settings. It takes the endpoint, headers, private CA and `host` label from there. It sends JSON over HTTP, so it sends nothing where the protocol is `grpc`. `workshop doctor` says so.

Workshop sends a field marked as an id, a name or a number. Free text stays here. That means reasons, notes, titles, questions, commands, file paths and the logins of people. To send a new field, add `mark=ID`, `mark=NAME` or `mark=NUMBER` to its `Field`. A flag is a `NUMBER`. A field with no mark stays here.

The shared names are `repo`, `ticket`, `step`, `round`, `model` and `session_id`. Where a field means something else, set `sent_as`. The `round` of a `finding` goes out as `step_round`. A `ticket` field naming another ticket goes out as `other_ticket`.

A store that is down, or slow, adds at most 5 seconds to a tick. The events wait and go out in order later. The tick says why once, and so does `workshop doctor`.

`workshop send-past` sends the events logged before the first tick with telemetry on. A second run sends nothing. A run that fails carries on from where it stopped. Loki must first take old records: copy `telemetry/loki-config.yaml` to the telemetry machine and restart `lgtm`.
