# Odd cases and causes

A first review often finds an odd case, such as a damaged file. The plan says what happens in such cases before anyone builds. Each `blocking` finding then says what caused it. The causes show whether this helps.

## The list

`tasks` reads a [short list](../prompts/odd-cases.md), in groups by what the change touches. It settles three to eight cases, and none where no group fits.

Each case is a done line or a non-goal. Its bullet ends with a mark that names the group, as in `(odd case: files)`.

- Workshop counts the marked bullets. A plan with over eight goes back to the planner once. The run then goes on with what it wrote.
- A plan never goes back for too few.
- A work item in cell `S-low`, small and at low risk, gets no list.
- A repo with its own `pipeline` has no cell. Its `tasks` step gets the list where it uses `tasks.md`.
- An `analysis` run changes no code, and gets none.

Each plan that had the list logs an `odd_cases` event with its count.

## What caused a finding

`ai-review` and `security` give each `blocking` finding a `Traced to:` line:

| Cause | What it means |
|---|---|
| `plan` | the plan missed the case, or got it wrong |
| `build` | the code is wrong where the plan was right |
| `test` | a test is missing, wrong or proves nothing |
| `ticket` | the work item didn't say, or asked for the wrong thing |
| `narrow format` | a check misses a form that the tool behind it accepts |

Workshop logs `unknown` for a missing line, two causes or a word off this list. A finding raised again takes a newer cause. Where it gives none, the old one stays.

Workshop only records the cause. It changes no verdict and sends no work back.

`workshop stats` counts `blocking` findings by cause. It leaves out any logged before causes existed. `--share` exports counts by cause too. `--since` limits them, and a word off the list is `other`.

## Compare before and after

The script below reads your event log. It takes the last 20 work items planned before the first plan with the list. It takes the first 20 that had the list.

It counts the `blocking` findings of the first `ai-review` round, without the dropped ones.

```bash
python3 - ~/.local/state/workshop/events.jsonl <<'EOF'
import json, sys

runs, sent, since = {}, {}, ""
for e in map(json.loads, open(sys.argv[1], encoding="utf-8")):
    name, kind = (e["repo"], e["key"]), e["type"]
    if kind == "claimed":
        runs[name] = {}
    run = runs.setdefault(name, {})
    if kind == "profiled":
        run["cell"] = e["cell"]
    elif kind == "odd_cases":
        run["listed"], since = True, since or e["at"]
    elif kind == "step" and e["state"] == "running" and e["step"] == "ai-review":
        sent[name] = sent.get(name, 0) + 1
    elif kind == "step" and e["state"] == "done" and e["step"] == "tasks":
        run.setdefault("planned", e["at"])
    elif kind == "step" and e["state"] == "done" and e["step"] == "ai-review":
        run["reviewed"], run["arm"] = True, e.get("arm", "")
        run.setdefault("round", sent.get(name))
    elif kind == "finding" and e["step"] == "ai-review" and e["kind"] == "blocking" and e["round"] == run.get("round", sent.get(name)) and e["outcome"] != "dropped":
        run["faults"] = run.get("faults", 0) + 1
    elif kind == "finished":
        run["finished"] = True

done = sorted((r for r in runs.values() if r.get("finished") and r.get("reviewed") and r.get("planned") and r.get("cell") != "S-low"), key=lambda r: r["planned"])
for arm in sorted({r["arm"] for r in done}):
    mine = [r for r in done if r["arm"] == arm]
    before = [r for r in mine if not r.get("listed") and (not since or r["planned"] < since)][-20:]
    after = [r for r in mine if r.get("listed")][:20]
    for label, found in (("before", before), ("after", after)):
        faults = [r.get("faults", 0) for r in found]
        print(f"{label}{f' ({arm} arm)' if arm else ''}: {len(found)} work items, {sum(faults)} blocking faults, {sum(map(bool, faults))} work items with any")
EOF
```

Read the result with care:

- A small gain can be chance. A few work items often hold most of the faults.
- The count of faults can fall with no list at all. Compare older groups of 20 work items too.
- Both sets leave out `S-low` work items.
- Where a [trial](trial.md) changes what blocks, compare the two rows of one arm only.
