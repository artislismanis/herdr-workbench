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

If it doesn't, set `sent_as`. The `round` of a `finding` goes out as `step_round`. A `ticket` naming another work item goes out as `other_ticket`. Two events can clash as well. A `finding` has its own `outcome`. The one of a run goes out as `run_outcome`.

## Streams, timestamps and where a send got to

`otel.json` holds how far live and past events have got. Loki drops an event that comes over an hour late to a stream. The `service.namespace` of each event is the hour in its `at` field, counted since 1970. No two events in a stream are an hour apart. The order of sends then doesn't matter. Loki limits how many streams it holds, so a very long `send-past` can be refused. Run it again later.

The `at` field has whole seconds. The time of each record holds the offset of its line in `events.jsonl` as nanoseconds. Events alike in the same second then stay apart. A record sent twice is the same both times. Loki keeps one, and `claude-code-events.jsonl` of the collector keeps both. Until Loki next flushes, `count_over_time` can count a resent event twice.

## A damaged `otel.json` or a short log

Workshop calls `otel.json` damaged when it can't read what a send needs. The send stops and the file stays as it is. The tick, `workshop send-past` and `workshop doctor` tell you.

To start sending again, delete the file. You lose the events not sent yet. Don't run `workshop send-past` afterwards or put back an old copy. Both send events twice.

`workshop doctor` also tells you when `events.jsonl` is missing or too short. Put its old lines back ahead of the new ones, as copying the old file over loses the new lines. Or delete `otel.json`, and lose the events not sent yet. Don't run `workshop send-past` after that delete either.

A new log can grow longer than the old one had got. Workshop can't spot that, so it skips the first lines of the new log.
