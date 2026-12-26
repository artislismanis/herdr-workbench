---
type: How-to
title: "Track Claude Code spend"
description: "Run a telemetry collector and Grafana in Docker, and point Claude Code on each machine at it, to see spend by model, repo, work item and step."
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
   - `GRAFANA_PASSWORD`: for Grafana's `admin` user. Grafana reads it on the first start only. Portainer and Compose read a `$` in a value as the start of a variable, so write `$$` or pick a password with none. To change it later, run this inside the `lgtm` container: `cd /otel-lgtm/grafana && GF_PATHS_DATA=/data/grafana/data ./bin/grafana cli --homepath /otel-lgtm/grafana admin reset-admin-password '<password>'`
3. `docker compose up -d`. A host with a container GUI, such as a NAS's container manager, can create a project from the same folder instead.
4. Check: `http://<host>:3000` shows Grafana's login, and `docker compose logs collector` says "Everything is ready".
5. In Grafana, **Dashboards** → **New** → **Import**, and upload `claude-code-dashboard.json`.

Keep ports 3000, 4317 and 4318 on your own network: no port forward, and a firewall rule that lets in only your LAN.

## Point Claude Code at it

On each machine, merge this into the `env` block of `~/.claude/settings.json`, with `<host>` the address of the collector and `<name>` a label for this machine:

```json
{
  "env": {
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "OTEL_LOGS_EXPORTER": "otlp",
    "OTEL_METRICS_EXPORTER": "otlp",
    "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
    "OTEL_EXPORTER_OTLP_ENDPOINT": "http://<host>:4318",
    "OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE": "cumulative",
    "OTEL_RESOURCE_ATTRIBUTES": "host=<name>"
  }
}
```

Use one name per machine, made of letters, digits and dashes. It shows as `host` in Grafana. To set only the label, run this. It writes through a temp file, so the settings stay whole, and it adds `env` where there is none:

```bash
f=~/.claude/settings.json; jq --arg n "<name>" '.env.OTEL_RESOURCE_ATTRIBUTES = "host=" + $n' "$f" > "$f.tmp" && mv "$f.tmp" "$f"
```

A `"CLAUDE_CODE_ENABLE_TELEMETRY": "0"` already in the same `env` block turns telemetry off, so remove it or set it to `1`.

Every session started after that sends its data, headless `claude -p` ones and workshop's agents included. Prompts, responses and commands aren't sent unless you turn on `OTEL_LOG_USER_PROMPTS` or the like; leave those off.

To check a machine, run `claude -p --model haiku "Reply with ok"`. Within a minute, a new line is in `data/claude-code-events.jsonl` and a request is on the dashboard. If nothing comes, `curl -s -o /dev/null -w "%{http_code}\n" http://<host>:4318/v1/logs` from that machine: any HTTP code means the collector is reachable, and a timeout means it isn't, such as from WSL that can't see the host.

## Tags

A run from a PR is a review, a reply, a CI fix or a conflict fix. Its work item is the one of the run that opened the PR. Else it is what GitHub says the PR closes. In a repo with Jira work items, workshop finds one only for a PR it opened.

`OTEL_RESOURCE_ATTRIBUTES` tags every request of a session. The `host` label above is one. Workshop adds these to each agent it starts, after any tags you set. Each one-shot call it makes carries `repo`, `ticket` and `step`:

- `repo` and `ticket`: the repo and the work item key.
- `cell`: the size cell of the run, such as `S-low`. A run from a PR takes the size and risk of its work item, for this tag alone. It is `none` or `no work item` where there is none to give.
- `round`: how often the work went back, from `0`. A step that sends work back adds one. So do your no at a gate and a rework from your-review. A person stepping in does not reset it. An agent that stays on across steps keeps the `round` it started with.
- `role`: `run` for an agent of a run. It is `principal` for the Principal, `lead` for each Lead and `operator` for the Operator.
- `step`: the step the agent runs. Once a draft reaches you, your own session in its worktree is tagged `step=your-review`.

The `host` variable at the top of the dashboard is multi-select, and All is the default. Pick one or more machines and every panel shows only those. All counts requests with no `host` too, and a picked machine does not. The list fills from `host` as an index label in Loki, set in `telemetry/loki-config.yaml`. A host sends nothing under that label until new data arrives after a redeploy, so an old request has none.

A gap is a request that lacks a tag. Where a panel splits by that tag, it names the gap:

- `principal`: the Principal or a helper agent of it.
- `lead`: a Lead or a helper agent of it.
- `operator`: the Operator.
- `own session`: a session with no workshop tags, such as one you open in your own checkout.
- `one-shot`: a single call workshop made, with no size, risk or round.
- `no host`: a request with no `host` tag, on **Spend by host** only.
- `no work item`: a run from a PR with no work item, on **Spend outside a size and risk** only.
- `none`: a run with no size or risk. Its work item lacks one, or workshop failed to read it. Old runs from a PR keep it.
- `untagged`: a workshop agent that lacks the tag the panel splits by.

Old data shows under these names too, apart from `no work item`.

Each panel answers one question.

- **Spend by host** (`host`): which machine costs most. One stacked bar a day. A request with no `host` shows as `principal`, `lead`, `operator`, `own session` or `no host`.
- **Spend by model** (`model`): which model costs most. One stacked bar a day.
- **Spend by repo** (`repo`): where the money goes. The top five repos over the range, and the rest as `other`.
- **Spend by step** (`step`): which step costs most. The top five steps, and the rest as `other`.
- **Spend by size and risk** (`size` and `risk`, split from `cell`): what a work item costs. One row for each size and risk, with the highest spend per work item first. [Work items in the spend panels](#work-items-in-the-spend-panels) says which work items count.
- **Spend outside a size and risk**: what the rest costs. One row for each gap name but `no host`, and one for `PR run`. Each has its spend and share of the total.
- **Lead spend per merged work item**: what the Principal and the Leads add to each work item. It divides all spend under `principal` and `lead` by the number of work items merged in the range.
- **Spend by round** (`round`): how much rework costs. Rounds 4 and above sum into `4+`.
- **Spend by work item and step** (`ticket` and `step`): which work items cost most. A table of the top 20 work items, one row for each work item and one column for each step.
- **Cache writes by step: 5-minute vs 1-hour**: how each step writes the cache. A table of the top ten steps.
- **Spend**, **API requests**, **5-minute cache writes (tokens)** and **1-hour cache writes (tokens)**: the totals over the range.
- **Requests**: each request, as a log.

The row **What each step costs over time** has [a section of its own](#what-each-step-costs-over-time).

## What each step costs over time

An agent can call a second model as its advisor. The panels above count that spend under the model of the agent. This row reads Prometheus, which keeps the spend of the advisor apart.

- **Spend per day by step and model** (`step` and `model`): which model each step pays for. One stacked bar a day.
- **Share of spend outside the main model**: how much of each step goes to any other model, such as the advisor.
- **Output tokens per day by step**: how much each step writes. The advisor counts here too.

A blue line marks a new version of Claude Code. Where a step gets a new main model, the line is orange. These lines are on this row alone. Hover over the foot of a line to read its name.

## How to read the row on step costs

The main model of a step is the one that reads and writes the most cache that day. The main version is the one with the most spend. A line shows where one of them differs from the last day with data. That looks back up to 14 days. A request with no `step` never sets off an orange line.

- A session that runs over midnight counts in both days. The second day holds the spend of the first day too.
- A bar stands at the start of its day. In the panels above, a bar stands at the end.
- Prometheus drops data after 15 days, so the row goes no further back.

## Check the row on step costs against Loki

Run both queries in **Explore**, as instant queries. Set the end of the time range to the midnight that ends the day you want. Each gives the spend of `ai-review` over the 24 hours before it.

In Prometheus:

```text
sum(max_over_time(claude_code_cost_usage_USD_total{step="ai-review"}[1d]))
```

In Loki:

```text
sum(sum_over_time({service_name="claude-code"} | event_name="api_request" | step="ai-review" | unwrap cost_usd [1d]))
```

The two figures agree when they are within 5% of each other. A session over midnight makes the one from Prometheus higher, so try a day without one before you suspect a fault.

## Work items in the spend panels

**Spend by size and risk** counts each work item that has a size, a risk and a request in the range. It need not have merged. Two repos can use the same work item number, and each pair of `repo` and `ticket` counts once.

A run from a PR does not count as a work item here. Its `ticket` tag holds the name of the run, such as `rev-12`, and not the key of its work item. **Spend outside a size and risk** has the cost of these runs under `PR run`. One with no size or risk is under `none` or `no work item` there.

The `Middle work item` column is the median spend. One dear work item can sway a row with fewer than five work items, and `Note` marks such a row.

- A work item that began before the range counts in part. Pick a long range.
- A work item that changed size or risk counts once in both rows.
- **Spend outside a size and risk** has the cost of one-shot calls too. Add its total to that of **Spend by size and risk** to get **Spend**.
- Loki gives an error past 5,000 work items. To fix it, raise `max_query_series` in `telemetry/loki-config.yaml`. Keep the `topk` in **Spend by size and risk** higher than the new value.
- **Lead spend per merged work item** needs [the events of workshop](#workshops-events), and is blank where no work item merged. Each event has the `host` of the machine that runs workshop. Pick All or that machine.

## Workshop's events

Each tick also sends workshop's events to the same place, under the service name `workshop`. [What is sent and what stays](../../plugins/workshop/workshop/features/otel.md) has the detail. To chart them by day, [import the delivery dashboard](see-delivery-over-time.md). To send the events from before telemetry was on, do these in order:

1. Copy `telemetry/loki-config.yaml` to the telemetry machine, and run `docker compose restart lgtm` there. Loki drops old records without this, and still answers that it took them.
2. On each machine with a workshop, run `workshop send-past` once.

## Behind HTTPS with a private CA

Put the collector behind a reverse proxy that serves HTTPS on a certificate from your own CA. On each machine, make the endpoint `https://` and add the root certificate of that CA, in PEM, to the same `env` block:

```json
"OTEL_EXPORTER_OTLP_ENDPOINT": "https://<host>:4318",
"NODE_EXTRA_CA_CERTS": "/path/to/root-ca.pem"
```

`NODE_EXTRA_CA_CERTS` works from the `env` block, with no need to set it in the shell.

## Ask for a token

This is optional. Without it, any machine that reaches the ports can send data. In `collector.yaml`, add the extension, name it under both ports and list it under `service`. Both ports need it, or the one left out stays open:

```yaml
extensions:
  bearertokenauth:
    token: <token>

receivers:
  otlp:
    protocols:
      http:
        endpoint: 0.0.0.0:4318
        auth:
          authenticator: bearertokenauth
      grpc:
        endpoint: 0.0.0.0:4317
        auth:
          authenticator: bearertokenauth

service:
  extensions: [bearertokenauth]
```

Keep the rest of the file as it is, and run `docker compose up -d --force-recreate collector`. Then add this to the `env` block on each machine, with the same token:

```json
"OTEL_EXPORTER_OTLP_HEADERS": "Authorization=Bearer <token>"
```

Machines without the header are refused, so set it on every machine first.

## What's in the data

Each `api_request` event has the model, effort, cost in USD, input and output tokens, cache reads, 5-minute and 1-hour cache writes, duration and session id. Events also carry your account's email and organisation id, so keep the files private.

Most panels read cost from these events in Loki. The row on step costs takes the highest value of each session from the counters in Prometheus, with `max_over_time`. A short session can send its counter once, and `increase()` reads that as no spend.

## Read it from a script

A script or a Claude session can query the data with a read-only Grafana service account. Nothing is clicked through.

1. In Grafana, as `admin`, go to **Administration** → **Users and access** → **Service accounts** and add one with the `Viewer` role.
2. Add a token to it and set an expiry. Pick a short one, and make a new token when it ends.
3. Save the token to a private file. `read -rs` hides what you paste, and the file is only for you:

```bash
mkdir -p ~/.config/grafana && umask 077
printf 'Grafana token: '; read -rs t; echo
printf 'Authorization: Bearer %s\n' "$t" > ~/.config/grafana/auth
chmod 600 ~/.config/grafana/auth; unset t
```

The commands below read the file with `-H @file`. That keeps the token off the screen and out of `ps`.

Spend by `step` and `model`. An instant query on the raw counter sees only sessions from the last five minutes. `max_over_time` reads each series over the range, so the sum is spend for the period:

```bash
curl -s --cacert /path/to/root-ca.pem -H @$HOME/.config/grafana/auth -G \
  "https://<host>:3000/api/datasources/proxy/uid/prometheus/api/v1/query" \
  --data-urlencode 'query=sum by (step, model) (max_over_time(claude_code_cost_usage_USD_total[30d]))'
```

Events by `event_name`, from Loki:

```bash
curl -s --cacert /path/to/root-ca.pem -H @$HOME/.config/grafana/auth -G \
  "https://<host>:3000/api/datasources/proxy/uid/loki/loki/api/v1/query" \
  --data-urlencode 'query=sum by (event_name) (count_over_time({service_name="claude-code"}[30d]))'
```

`--cacert` is for Grafana behind HTTPS on a private CA. Grafana on port 3000 serves plain HTTP, so there use `http://<host>:3000` and drop `--cacert`. The data source uids are `prometheus` and `loki`. To list them, run `curl -s -H @$HOME/.config/grafana/auth http://<host>:3000/api/datasources`.

The `Viewer` role reads everything in both data sources. That includes prompts, where `OTEL_LOG_USER_PROMPTS` is on. It also includes the email and organisation id on each event and data point. Treat the token like the data files.

## Upkeep

- The images are pinned. To update, change their tags in `compose.yaml` and run `docker compose up -d`.
- The JSONL files grow without limit, at about 1 KB a request.
- Loki keeps history as the image's defaults say. If Grafana loses it, the JSONL files still have every request.
