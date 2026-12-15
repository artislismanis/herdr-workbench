# Memory across runs and repos

Research for ticket 362, on herdr-workbench's recorded runs up to 2026-12-15 21:00 UTC. Nothing here is built or configured.

## Recommendation

**Change nothing.** Keep what a run should remember in reviewed files: the repo's rule files, and `workflow.md` for your own decisions. Build no memory store, add no MCP memory server and no compression tool. **No follow-up ticket is needed**, as there's no chosen path to build.

| Criterion | Why the current setup stays |
| --- | --- |
| What's remembered, who approves | You approve each standing decision and each learn proposal. Auto memory and the reference MCP server write with no approval step |
| Secrets kept out | No option checks what a memory says. A store would add a new place to leak into, outside the commit check |
| Work and personal apart | A repo's files stay with the repo. A shared store would need a rule for this that none of the options has shown |
| Cost per run | Nothing is added. No measurement here shows what a store would save |
| Reviewable place | Repo files change in a PR. A store outside the repo changes unseen |

Compression is the one option with a measurable saving: at most about 16% by cutting long tool results, and 7% for handovers if they were removed altogether. But a later turn used a name from the cut part of 22% of those results, and a summary of the handovers dropped a name that 26 of 51 review findings cited. These proxies can't show whether a review or fix would then miss something. A paid check could: see [Paid check](#paid-check).

What would change this answer: evidence that runs spend real money working out what an earlier run knew. Nothing records that today, so its cost is **unknown**.

Gaps found on the way, none of which a new store closes:

- The secret check reads file names and the lines a change adds, and `add_decision` runs it on a standing decision ([Safety](../plugins/workshop/README.md#safety)). It knows a set list of shapes, so another kind of secret, or a work detail, still gets through.
- `workflow.md` can be one file for all repos ([Whose rules apply](workflow.md#whose-rules-apply)), so a line kept there reaches work and personal repos alike.

## The options

"Today" is Standing decisions, the learn sweep, `CLAUDE.md` and Claude Code's auto memory. When this was written, herdr-workbench had no `CLAUDE.md` or `REVIEW.md`. #538 has since added a root `CLAUDE.md`. Its event log holds no `decision_kept` or `correction` event, and no `committed` event with a held or secret file.

| Option | What's remembered, who approves | Secrets: deny check on writes | Work and personal apart | Cost per run | Reviewable place | What a later step misses |
| --- | --- | --- | --- | --- | --- | --- |
| Today: repo files and `workflow.md` | Standing decisions on your yes (`keep`, `plugins/workshop/workshop/__main__.py:99`). Learn guards on your go, then a PR ([README](../plugins/workshop/README.md#maintain)) | By file name at commit only (`tools.py:1200`, `:1221`). None on content | Per repo, unless the one shared `workflow.md` is used (`plugins/workshop/workshop/pipeline.py:56`, [README](../plugins/workshop/README.md#changing-how-a-step-works)) | No store. The lead agent's looks averaged $0.24 over 29, the 3 sweep rounds $1.47 in all (`measure.py`) | Yes for repo files. `workflow.md` under `~/.config` isn't in a PR (`pipeline.py:56`) | n/a: compresses nothing |
| Today: Claude Code auto memory | Claude decides, with no approval ([docs](https://code.claude.com/docs/en/memory)). Off for workshop's agents (`tools.py:328`, checked at `doctor.py:185`). A delivered worktree drops the switch (`tools.py:319`) | None documented ([docs](https://code.claude.com/docs/en/memory)) | One directory per git repo, shared by its worktrees, local to the machine ([docs](https://code.claude.com/docs/en/memory)) | $0 for agents, as it's off. In your own sessions: **unknown**, not measured | Plain files under `~/.claude/projects/`, not in a PR ([docs](https://code.claude.com/docs/en/memory)) | n/a: compresses nothing |
| Planned `~/agent-vault` | **Unknown**: no design found (`ls -d ~/agent-vault`: no such directory) | **Unknown**, same reason | The ticket says one per machine, work and personal apart. How is **unknown** | **Unknown**: no design found | **Unknown**: no design found | n/a: compresses nothing |
| MCP memory server ([reference](https://github.com/modelcontextprotocol/servers/tree/main/src/memory)), on paper | The agent writes entities and relations through 9 tools. No approval step documented ([reference](https://github.com/modelcontextprotocol/servers/tree/main/src/memory)) | None in the server. A `PreToolUse` hook can match its tools and deny a call ([hooks](https://code.claude.com/docs/en/hooks)), which you'd have to write | One file, set by `MEMORY_FILE_PATH`. Separation means one path for each side ([reference](https://github.com/modelcontextprotocol/servers/tree/main/src/memory)) | **Unknown**: tool definitions and reads add input, not run. A step must name the server, or `mcp__*` is denied and `--strict-mcp-config` set (`tools.py:309`, `:327`) | A JSONL file, not in a PR ([reference](https://github.com/modelcontextprotocol/servers/tree/main/src/memory)) | n/a: compresses nothing |
| Compression: summarised handovers | Nothing across runs, so no approval: it only rewrites a run's handovers (`handover.py`) | No new store, so no write to check (`handover.py`) | Stays in the run's folder (`handover.py` reads one run at a time) | Saves at most 7.2% (`measure.py`). The summarising call isn't counted | The summary would be a run file, not in a PR (`handover.py`) | 26 of 51 findings cited a name only in the dropped part (estimate) |
| Compression: cut long tool results, or a tool that does | Nothing across runs, so no approval: it only shortens what one session reads (`trace.py`) | No new store, so no write to check (`trace.py`) | Stays in the session (`trace.py`) | Saves at most about 15.6% (`trace.py`) | None: the cut happens inside a session (`trace.py`) | A later turn used a dropped name in 22% of cut results (estimate) |

No specific compression tool was tried, so what any one of them does is **unknown**.

## Handovers against context within a step

`measure.py`, over 721 `spent` events of 109 herdr-workbench runs, 2026-11-28 to 2026-12-15, $470.29, 7 rounds unpriced.

| Step | Rounds | Total | Mean a round | Mean turns | Mean `tokens_in` |
| --- | --- | --- | --- | --- | --- |
| `ai-review` | 216 | $158.78 | $0.74 | 14 | 0.96M |
| `tasks` | 107 | $148.94 | $1.39 | 21 | 1.57M |
| `implement` | 201 | $126.15 | $0.63 | 17 | 1.96M |
| `pr-text` | 126 | $19.88 | $0.16 | 6 | 0.29M |

- `tokens_in` is nearly all cache. Over 619 rounds ($434.87) that could be split, fresh input was about 0%, cache writes 48M tokens (49% of the money), cache reads 732M (24%), and output 27%. 7 more rounds didn't solve, as they likely mixed models.
- A handover (a step's prompt and every run file it names) is about 5,300 tokens at the median and 6,100 at the mean, over 741 prompts, counting 4 bytes a token.
- Writing that once and reading it on every later turn comes to $33.38 of $463.15: **7.2% at most**. It's high, as it counts the instructions and the files a step writes. Halving handovers would save under 4%.
- So most spend is context that builds up within a step, plus output. Summarising handovers can't reach it.

## What compression would lose

Both are estimates from kept files. A miss that left no trace can't show in either.

**Cut tool results** (`trace.py`, 627 sessions in run worktrees). The rule: a tool result over 4,000 characters keeps its first and last 2,000. A cut counts as lost when a `snake_case` or `camelCase` name found only in the dropped middle turns up later in what the agent wrote or ran, before anything showed it again. Bash gave 67% of tool-result text, run files 28%, `Read` 5%.

| Step | Sessions | Spend | Cuts | Cuts with a loss | Sessions with a loss | Saved, at most |
| --- | --- | --- | --- | --- | --- | --- |
| `tasks` | 98 | $215.19 | 1470 | 16% | 80 | $28.23 (13.1%) |
| `ai-review` | 180 | $153.82 | 1346 | 22% | 135 | $27.51 (17.9%) |
| `implement` | 191 | $128.81 | 1889 | 27% | 159 | $22.17 (17.2%) |
| All steps | 627 | $527.29 | 5215 | 22% | 477 | $82.03 (15.6%), $0.13 a session |

Spend here is priced from the transcripts, so it differs from the event log's. A session counts under its first prompt's step, so the later work of a run's own agent, such as self-review talk, counts under `tasks`. The saving ignores what it costs to fetch a dropped part again. The loss counts names only, and a name the agent knew from elsewhere counts too.

**Summarised handovers** (`handover.py`, 51 `blocking` and `needs you` findings from 28 runs). The rule: a summary keeps headings, table rows and the first sentence of each paragraph or bullet, which is 59% of the ticket, plan and builder's report. 50 findings quoted a name from those files, and 26 quoted one that only the dropped part held. The reviewer may also have seen it in the code. Cut the same way, a review report itself loses 284 of the 1,025 names its findings quote, which is what the fix would be handed.

## Paid check

Not run. Prices use the recorded mean of $0.74 an `ai-review` round, and eval cases may cost less.

- **Summarised handovers, about $36**: 8 `ai-review` cases, 3 runs, 2 arms. The committed cases hand over a short brief and no plan, so this is a weak test.

  ```bash
  plugins/workshop/evals/run.sh --runs 3 --max-cost-usd 40 --out /tmp/full
  # in a throwaway checkout, cut plugins/workshop/evals/ai-review/fixture/brief.md by the rule above
  plugins/workshop/evals/run.sh --runs 3 --max-cost-usd 40 --out /tmp/cut
  ```

  Compare the two reports' verdicts and found bugs.
- **Cut tool results, about $90**: 20 recorded review rounds, 3 runs, 2 arms. No command does this today. It needs a harness that cuts results as the agent runs, which is a build.

## Reproduce

Save each block under its name and run it with `python3` from the repo root. They read `~/.local/state/workshop/` and, for `trace.py`, the transcripts under `~/.claude/projects/`. They only read, and print totals. All three stop at 2026-12-15 21:00 UTC, so figures move only if those files are removed or rewritten.

`measure.py`:

```python
import json, re, sys, statistics as st
from collections import defaultdict
from datetime import datetime
from pathlib import Path
sys.path.insert(0, "plugins/workshop")
from workshop.cost import RATES
HOME = Path.home()
STATE = HOME / ".local/state/workshop"
UNTIL = "2026-12-15T21:00:00Z"
END = datetime.fromisoformat(UNTIL).timestamp()
ev = [json.loads(l) for l in (STATE / "events.jsonl").open()]
spent = [e for e in ev if e["type"] == "spent" and e["repo"] == "herdr-workbench" and e["at"] < UNTIL]
runs = {e["key"] for e in spent}
usd = lambda es: sum(e["usd"] or 0 for e in es)
print("== spent: rounds", len(spent), "runs", len(runs), "usd", round(usd(spent), 2), spent[0]["at"][:10], spent[-1]["at"][:10], "unpriced", sum(e["usd"] is None for e in spent))
by = defaultdict(list)
for e in spent: by[e["step"]].append(e)
for s, es in sorted(by.items(), key=lambda x: -usd(x[1]))[:8]:
    m = lambda f: round(st.mean(e.get(f, 0) or 0 for e in es))
    print(s, len(es), "usd", round(usd(es), 2), "mean", round(usd(es)/len(es), 2), "turns", m("turns"), "in", m("tokens_in"), "out", m("tokens_out"))
# split input: solve fresh and cache reads from the price
parts = defaultdict(float); n = 0; bad = 0; tot = 0
for e in spent:
    if "cache_write_5m" not in e or e.get("model") not in RATES or e["usd"] is None: continue
    ri, r5, r1, rr, ro = RATES[e["model"]]
    w5, w1, out = e["cache_write_5m"], e["cache_write_1h"], e["tokens_out"]
    rest = e["tokens_in"] - w5 - w1
    fresh = (e["usd"]*1e6 - w5*r5 - w1*r1 - out*ro - rest*rr) / (ri - rr)
    if not -0.02*rest - 100 <= fresh <= rest + 100: bad += 1; continue
    fresh = min(max(fresh, 0), rest); n += 1; tot += e["usd"]
    for k, t, p in (("fresh", fresh, ri), ("write", w5, r5), ("write", w1, r1), ("read", rest-fresh, rr), ("out", out, ro)):
        parts[k+"_tok"] += t; parts[k+"_usd"] += t*p/1e6
print("== split: rounds", n, "unsolvable(mixed models)", bad, "usd", round(tot, 2))
for k in ("fresh", "write", "read", "out"): print(k, round(parts[k+"_tok"]/1e6, 2), "Mtok", f"{parts[k+'_usd']/tot:.0%}")
s = [e["setup_tokens"] for e in spent if e.get("setup_tokens")]
print("setup n", len(s), "median", st.median(s))
# handovers: each prompt plus every run-folder file it names
sizes = defaultdict(list)
for run in (STATE / "runs").glob("herdr-workbench--*"):
    if not run.is_dir() or run.name == "herdr-workbench--362": continue
    for p in run.glob("prompt-*.md"):
        if p.stat().st_mtime > END: continue
        text = p.read_text(errors="replace")
        names = set(re.findall(re.escape(str(run)) + r"/([\w.-]+\.(?:md|json))", text))
        total = p.stat().st_size + sum((run/f).stat().st_size for f in names if (run/f).is_file() and (run/f).stat().st_mtime <= END)
        sizes[re.sub(r"prompt-(.*)-\d+", r"\1", p.stem)].append(total/4)
allh = [x for v in sizes.values() for x in v]
print("== handover tokens (bytes/4): prompts", len(allh), "median", round(st.median(allh)), "mean", round(st.mean(allh)))
for k, v in sorted(sizes.items(), key=lambda x: -len(x[1]))[:8]: print(k, len(v), round(st.mean(v)))
# dollars: written once, then read on every later turn
h = 0; hn = 0
for e in spent:
    if e["step"] in sizes and e.get("model") in RATES and e["usd"] is not None:
        r = RATES[e["model"]]; h += st.mean(sizes[e["step"]])*(r[2] + max(e["turns"]-1, 0)*r[3])/1e6; hn += e["usd"]
print("handover carry usd", round(h, 2), "of", round(hn, 2), f"{h/hn:.1%}")
```

`trace.py`:

```python
import json, re, sys
from collections import Counter, defaultdict
from pathlib import Path
sys.path.insert(0, "plugins/workshop")
from workshop.cost import RATES, usd
CUT = 4000  # a result longer than this keeps its first and last CUT/2 characters
WORD = re.compile(r"\b(?=\w*(?:_|[a-z][A-Z]))[A-Za-z_]\w{7,}\b")  # snake_case and camelCase names
def text(c):
    if isinstance(c, str): return c
    return "\n".join(b.get("text", "") for b in c or [] if isinstance(b, dict))
chars = Counter(); steps = defaultdict(Counter); files = 0
for f in Path.home().glob(".claude/projects/*-herdr-worktrees-herdr-workbench-workshop-*/*.jsonl"):
    if "scratchpad" in f.parent.name: continue
    events, msgs, calls, step = [], {}, {}, None  # events: (kind, text, message id)
    for line in f.open(errors="replace"):
        d = json.loads(line); m = d.get("message") or {}
        if d.get("timestamp", "") >= "2026-12-15T21": break
        c = m.get("content")
        if d.get("type") == "assistant":
            msgs[m["id"]] = m
            for b in c:
                if b["type"] == "tool_use":
                    calls[b["id"]] = (b["name"], json.dumps(b["input"])); events.append(("say", calls[b["id"]][1], m["id"]))
                elif b["type"] == "text": events.append(("say", b["text"], m["id"]))
        elif d.get("type") == "user":
            if isinstance(c, str):
                events.append(("seen", c, None))
                step = step or (s.group(1) if (s := re.search(r"prompt-([a-z-]+?)-\d+\.md", c)) else None)
            for b in c if isinstance(c, list) else []:
                if b["type"] == "tool_result":
                    name, args = calls.get(b["tool_use_id"], ("?", ""))
                    kind = "handover files" if "/.local/state/workshop/runs/" in args else name if name in ("Read", "Bash") else "other"
                    events.append(("result", text(b["content"]), None)); chars[kind] += len(events[-1][1])
                elif b["type"] == "text": events.append(("seen", b["text"], None))
    if not step or not msgs: continue
    files += 1; s = steps[step]; ids = list(msgs)
    s["sessions"] += 1; s["usd"] += sum(usd(m["model"], m["usage"]) or 0 for m in msgs.values())
    seen, turn, hit = set(), 0, False
    for i, (kind, t, mid) in enumerate(events):
        if kind == "say": turn = ids.index(mid) + 1
        if kind == "result" and len(t) > CUT:
            mid_part = t[CUT//2:-CUT//2]
            only = set(WORD.findall(mid_part)) - seen - set(WORD.findall(t[:CUT//2] + " " + t[-CUT//2:]))
            used, again = False, set()
            for k2, t2, _ in events[i+1:]:
                words = set(WORD.findall(t2))
                if k2 == "say" and words & (only - again): used = True; break
                if k2 != "say": again |= words  # shown again later, so the cut lost nothing
            s["cut"] += 1; s["lost"] += used; hit = hit or used
            rest = msgs[ids[turn]] if turn < len(ids) else None
            if rest and rest["model"] in RATES:
                r = RATES[rest["model"]]; tok = len(mid_part)/4
                s["tok"] += tok; s["saved"] += tok*(r[2] + (len(ids)-turn-1)*r[3])/1e6
        seen |= set(WORD.findall(t))
    s["hit"] += hit
total = Counter()
for v in steps.values(): total.update(v)
print("sessions", files, "tool-result chars by source", {k: f"{v/sum(chars.values()):.0%}" for k, v in chars.most_common()}, "total Mtok", round(sum(chars.values())/4e6, 2))
for k, v in sorted(steps.items(), key=lambda x: -x[1]["usd"])[:6] + [("all", total)]:
    print(f"{k}: sessions {v['sessions']} usd {v['usd']:.2f} cut {v['cut']} sessions_with_a_loss {v['hit']} lost {v['lost']} ({v['lost']/max(v['cut'],1):.0%}) saved_usd {v['saved']:.2f} ({v['saved']/max(v['usd'],0.01):.1%}) per session ${v['saved']/v['sessions']:.3f} tok {v['tok']/v['sessions']:.0f}")
```

`handover.py`:

```python
import re
from datetime import datetime
from pathlib import Path
FINDING = re.compile(r"^### (F\d+) (blocking|needs you)\b.*?(?=^##|\Z)", re.M | re.S)
def terms(s): return {t for t in re.findall(r"`([^`\n]{4,})`", s)}
def summary(s):
    """Headings, table rows, and the first sentence of each paragraph or bullet."""
    keep, start = [], True
    for line in s.splitlines():
        item = re.match(r"\s*([-*]|\d+\.) ", line)
        if line.startswith(("#", "|")): keep.append(line); start = True
        elif not line.strip(): start = True
        elif start or item: keep.append(re.split(r"(?<=[.?!]) ", line)[0]); start = False
    return "\n".join(keep)
END = datetime.fromisoformat("2026-12-15T21:00:00Z").timestamp()
def old(p): return p.is_file() and p.stat().st_mtime <= END
seen, rows, sizes = set(), [], [0, 0]
for run in sorted((Path.home() / ".local/state/workshop/runs").glob("herdr-workbench--*")):
    hand = "".join((run/f).read_text() for f in ("brief.md", "tasks.md", "implement.md") if old(run/f))
    short = summary(hand); sizes[0] += len(hand); sizes[1] += len(short)
    for report in sorted(filter(old, run.glob("ai-review*.md"))):
        body = report.read_text()
        for f in FINDING.finditer(body):
            key = (run.name, f.group(0))
            if key in seen: continue
            seen.add(key); t = terms(f.group(0)); given = {x for x in t if x in hand}
            gone = {x for x in given if x not in short}
            rest = summary(body); lost_fix = {x for x in t if x not in rest}
            rows.append((run.name, bool(t), bool(given), bool(gone), bool(lost_fix), len(t), len(lost_fix)))
n = len(rows)
print("runs with findings", len({r[0] for r in rows}), "findings", n, "naming something", sum(r[1] for r in rows))
print("name something from the handover", sum(r[2] for r in rows), "- of that, only in the dropped part", sum(r[3] for r in rows))
print("summarised report loses a cited name", sum(r[4] for r in rows), "names lost", sum(r[6] for r in rows), "of", sum(r[5] for r in rows))
print("handover kept by summary", f"{sizes[1]/sizes[0]:.0%}")
```
