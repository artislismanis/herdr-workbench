## Events in the telemetry store

Each tick sends the new lines of `events.jsonl` to your telemetry store. Each line goes as an OTel log record, under the service name `workshop`. The file stays the source of truth.

Workshop takes the endpoint, headers, private CA and `host` label from your Claude settings. It reads them in the `env` block. It sends JSON over HTTP, so `grpc` sends nothing. It connects straight to the endpoint and uses no proxy.

A send adds at most 5 seconds to a tick. After a failed send, events go one at a time until none wait. A large batch on a slow store then gets through. One event that takes over 5 seconds never goes from a tick.

An event the store won't take holds up the later ones. The tick says why, and `workshop doctor` names the event. Fix the cause of the error it gives.

Workshop skips an event that is too old for the store. That works only where events go straight to Loki. The send then prints how many, and `workshop doctor` gives the total. The collector in `telemetry/compose.yaml` answers 200 instead, and Loki drops them unseen.

A store can also accept a batch and reject some events in it. Workshop doesn't send those again. It prints the count, and `workshop doctor` gives the total. A `workshop send-past` run with rejected events fails.

`workshop send-past` sends the events from before telemetry was on. [Track Claude Code spend](../../../../docs/how-to/track-claude-code-spend.md#workshops-events) has the steps.

## Which fields leave your machine

Workshop sends a field marked as an id, a name or a number. A field with no mark counts as free text and stays on your machine. That covers reasons, notes, titles, questions, commands, file paths and the logins of people.

To send a new field, add `mark=ID`, `mark=NAME` or `mark=NUMBER` to its `Field`. A flag is a `NUMBER`.

Claude Code tags its telemetry with `repo`, `ticket` and `step`. It also tags `round`, `model` and `session_id`. A field with one of these names must mean the same.

If it doesn't, set `sent_as`. The `round` of a `finding` goes out as `step_round`. A `ticket` naming another ticket goes out as `other_ticket`.

## Streams, timestamps and where a send got to

`otel.json` holds how far live and past events have got. Loki drops an event that comes over an hour late to a stream. The `service.namespace` of each event is the hour in its `at` field, counted since 1970. No two events in a stream are an hour apart. The order of sends then doesn't matter. Loki limits how many streams it holds, so a very long `send-past` can be refused. Run it again later.

The `at` field has whole seconds. The time of each record holds the offset of its line in `events.jsonl` as nanoseconds. Events alike in the same second then stay apart. A record sent twice is the same both times. Loki keeps one, and `claude-code-events.jsonl` of the collector keeps both. Until Loki next flushes, `count_over_time` can count a resent event twice.

## A damaged `otel.json` or a short log

Workshop calls `otel.json` damaged when it can't read the saved places in it. It stops the send and leaves the file alone. The tick does the rest of its work. The tick, `workshop send-past` and `workshop doctor` tell you about the damage.

To send again, delete the file. You lose the events not sent yet. After that, don't run `workshop send-past`. It sends the older events again under a new id. An old copy of the file sends events twice too.

`workshop doctor` also tells you when `events.jsonl` is missing or too short. Too short means it ends before the saved place. Put the whole file back, or delete `otel.json`. Workshop can't spot a new log that is longer than the saved place. Sends then carry on from there, and skip the lines before it.
