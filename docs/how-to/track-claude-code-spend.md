---
type: How-to
title: "Track Claude Code spend"
description: "Run a telemetry collector and Grafana in Docker, and point Claude Code on each machine at it, to see spend by model, repo, ticket and step."
tags: ["cost", "telemetry", "docker"]
status: draft
---
Workshop's own events cost only the steps it runs. Claude Code's telemetry also counts your own sessions. It keeps them after Claude Code deletes old transcripts. `telemetry/` in this repo runs a collector for it in Docker. Run it on any machine yours can reach: a home server, a NAS, or the one you work on.

## What runs

Two containers in one Compose project, `telemetry/compose.yaml`:

- **collector** (`otel/opentelemetry-collector-contrib`) takes Claude Code's data on port 4318 (OTLP over HTTP) and 4317 (gRPC). It writes every event to `data/claude-code-events.jsonl` and every metric to `data/claude-code-metrics.jsonl`, rotated at 50 MB and never deleted. These files are the full record.
- **lgtm** (`grafana/otel-lgtm`) is Grafana with Loki and Prometheus, fed by the collector. Grafana is on port 3000, and its data is in `lgtm/`.

## Start it

1. Copy `telemetry/` to the host, without any `data/`, `lgtm/` or `.env` from a test.
2. In that folder, create `data` and `lgtm`, then copy `.env.example` to `.env` and fill it in:
   - `PUID` and `PGID`: the user the collector runs as, from `id -u` and `id -g`. It must own `data`.
   - `GRAFANA_PASSWORD`: for Grafana's `admin` user. It's read on the first start only; change it in Grafana after that.
3. `docker compose up -d`. A host with a container GUI, such as a NAS's container manager, can create a project from the same folder instead.
4. Check: `http://<host>:3000` shows Grafana's login, and `docker compose logs collector` says "Everything is ready".
5. In Grafana, **Dashboards** → **New** → **Import**, and upload `claude-code-dashboard.json`.

Keep ports 3000, 4317 and 4318 on your own network: no port forward, and a firewall rule that lets in only your LAN.

## Point Claude Code at it

On each machine, merge this into the `env` block of `~/.claude/settings.json`, with `<host>` the collector's address:

```json
{
  "env": {
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "OTEL_LOGS_EXPORTER": "otlp",
    "OTEL_METRICS_EXPORTER": "otlp",
    "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://<host>:4318",
    "OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE": "cumulative"
  }
}
```

Every session started after that sends its data, headless `claude -p` ones and workshop's agents included. Prompts, responses and commands aren't sent unless you turn on `OTEL_LOG_USER_PROMPTS` or the like; leave those off.

To check a machine, run `claude -p --model haiku "Reply with ok"`. Within a minute, a new line is in `data/claude-code-events.jsonl` and a request is on the dashboard. If nothing comes, `curl -s -o /dev/null -w "%{http_code}\n" http://<host>:4318/v1/logs` from that machine: any HTTP code means the collector is reachable, and a timeout means it isn't, such as from WSL that can't see the host.

## Tags

`OTEL_RESOURCE_ATTRIBUTES` tags every request of a session, such as `host=laptop`. Workshop adds `repo`, `ticket` and `step` to each agent it starts, after any tags you set. Once a draft reaches you, your own session in its worktree is tagged `step=self-review`. The dashboard groups spend by these tags, and a session without them shows them empty.

## What's in the data

Each `api_request` event has the model, effort, cost in USD, input and output tokens, cache reads, 5-minute and 1-hour cache writes, duration and session id. Events also carry your account's email and organisation id, so keep the files private.

The dashboard reads cost from these events in Loki, not from Prometheus's counters: a short headless session can export its counter once, which Prometheus reads as no increase.

## Upkeep

- The images are pinned. To update, change their tags in `compose.yaml` and run `docker compose up -d`.
- The JSONL files grow without limit, at about 1 KB a request.
- Loki keeps history as the image's defaults say. If Grafana loses it, the JSONL files still have every request.
