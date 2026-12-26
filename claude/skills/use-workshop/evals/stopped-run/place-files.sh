#!/usr/bin/env bash
set -eu
# Builds the config and the state this case starts from, in the current directory: one held run.
# The eval's sandbox can't read the checkout, so the case carries its own copy of workshop in ./cli.
plugin="$(cd "$(dirname "$(readlink -f "$0")")/../../../../.." && pwd)/plugins/workshop"
mkdir -p cli
cp -r "$plugin"/{bin,workshop,pipelines,steps.toml,config.example.toml} cli/
mkdir -p config state/workshop/runs/ledger--7
cat > config/config.toml <<'TOML'
[repos.ledger]
path = "/nonexistent/ledger"
TOML
chmod 600 config/config.toml
cat > state/workshop/runs/ledger--7.json <<'JSON'
{"repo": "ledger", "key": "7", "repo_path": "/nonexistent/ledger", "base": "main", "format": 2, "state": "held", "held_as": "stop", "step": 1, "reason": "qa failed: 2 tests fail in test_ledger.py", "branch": "workshop/7", "begun": 1780000000.0, "pipeline": {"steps": [{"id": "build", "kind": "agent"}, {"id": "qa", "kind": "command"}]}}
JSON
printf '# Add rounding to totals\n\nTotals must round half up.\n' > state/workshop/runs/ledger--7/work-item.md
printf '## Needs you\n\nTwo tests fail after the rounding change: test_total_rounds and test_negative_total. Decide whether negative totals round half up too.\n\nVERDICT: FAILED\n' > state/workshop/runs/ledger--7/qa.md
cat > state/workshop/events.jsonl <<'JSONL'
{"at": "2026-12-05T09:00:00Z", "type": "claimed", "repo": "ledger", "key": "7"}
{"at": "2026-12-05T09:40:00Z", "type": "held", "held_as": "stop", "repo": "ledger", "key": "7", "reason": "qa failed: 2 tests fail in test_ledger.py", "step": "qa"}
JSONL
