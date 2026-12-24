"""What each step spent, from Claude Code's transcripts: agents run in panes, so no result event reports it. On a subscription the dollars are the API equivalent, not a bill."""

from collections import Counter
from collections.abc import Collection, Iterable
from itertools import pairwise
from pathlib import Path
from typing import Any

from . import transcripts

# USD per million tokens: input, 5-minute cache write, 1-hour cache write, cache read, output.
# From platform.claude.com/docs/en/about-claude/pricing, 2026-12-22. A model not listed shows as unpriced.
RATES = {
    "claude-fable-5-2": (8, 10, 16, 0.2, 40),
    "claude-fable-5-1": (10, 12.5, 20, 0.25, 50),
    "claude-fable-5": (10, 12.5, 20, 1, 50),
    "claude-opus-5-6": (4, 5, 8, 0.2, 20),
    "claude-opus-5-5": (4, 5, 8, 0.2, 20),
    "claude-opus-5": (5, 6.25, 10, 0.5, 25),
    "claude-opus-4-8": (5, 6.25, 10, 0.5, 25),
    "claude-sonnet-5-6": (2, 2.5, 4, 0.1, 10),
    "claude-sonnet-5-5": (2, 2.5, 4, 0.1, 10),
    "claude-sonnet-5": (2, 2.5, 4, 0.2, 10),
    "claude-sonnet-4-6": (3, 3.75, 6, 0.3, 15),
    "claude-haiku-5-5": (0.1, 0.125, 0.2, 0.01, 0.5),
    "claude-haiku-4-5": (1, 1.25, 2, 0.1, 5),
}
HAIKU_LONG = 100_000  # Haiku 5.5 costs five times as much for a prompt over this
SYNTHETIC = "<synthetic>"  # the model on a message Claude Code writes itself, such as its usage-limit notice
IDLE_SECONDS = 15 * 60  # a longer gap between two turns is idle time


def writes(usage: dict[str, Any]) -> tuple[int, int]:
    """Tokens written to the 5-minute and the 1-hour cache."""
    long = usage.get("cache_creation", {}).get("ephemeral_1h_input_tokens", 0)
    return usage.get("cache_creation_input_tokens", 0) - long, long


def usd(model: str, usage: dict[str, Any]) -> float | None:
    if model not in RATES:
        return None
    counts = (usage.get("input_tokens", 0), *writes(usage), usage.get("cache_read_input_tokens", 0), usage.get("output_tokens", 0))
    total = sum(n * rate for n, rate in zip(counts, RATES[model], strict=True)) / 1_000_000
    return total * 5 if model == "claude-haiku-5-5" and sum(counts[:4]) > HAIKU_LONG else total


def messages(folder: Path, since: float, until: float, pattern: str = "**/*.jsonl", skip: Collection[str] | None = None) -> dict[str, dict[str, Any]]:
    """Each message sent in this window, by id. The default pattern takes in subagents' transcripts, which `*.jsonl` leaves out. With `skip`, every message not in it counts whatever its time, as a line is written some seconds after the time it carries and a window can't tell which are in yet."""
    found: dict[str, dict[str, Any]] = {}
    for path in folder.glob(pattern):
        for at, message in transcripts.turns(path):
            if "id" in message and (skip is None and since <= at <= until or skip is not None and message["id"] not in skip):
                found[message["id"]] = message  # One message spans several lines; the last holds its final count.
    return found


def input_tokens(message: dict[str, Any]) -> int:
    return sum(message.get("usage", {}).get(f, 0) for f in transcripts.INPUT)


def setup(folder: Path, since: float, until: float) -> int | None:
    """The first turn's input of a session that started in this window: what an agent reads before it does anything. Subagents' transcripts sit in folders below, so they don't count."""
    firsts = (next(((at, input_tokens(m)) for at, m in transcripts.turns(path) if input_tokens(m)), None) for path in folder.glob("*.jsonl"))
    new = [first for first in firsts if first and since <= first[0] <= until]
    return min(new)[1] if new else None


def peak(folder: Path, since: float, until: float) -> int:
    """The largest input to any one turn of the step's own sessions, so how full its context got. A subagent has a context of its own. 0 with no turns."""
    return max((input_tokens(m) for m in messages(folder, since, until, "*.jsonl").values() if m.get("model") != SYNTHETIC), default=0)


def session_seconds(folder: Path, ids: Collection[str]) -> float:
    """The gaps between these messages in each session, its subagents' transcripts included, summed. A gap over IDLE_SECONDS is left out."""
    sessions: dict[str, dict[str, float]] = {}
    for path in folder.glob("**/*.jsonl"):
        firsts = sessions.setdefault(path.relative_to(folder).parts[0].removesuffix(".jsonl"), {})
        for at, message in transcripts.turns(path):
            if message.get("id") in ids and message.get("model") != SYNTHETIC:
                firsts[message["id"]] = min(at, firsts.get(message["id"], at))
    return sum(later - at for firsts in sessions.values() for at, later in pairwise(sorted(firsts.values())) if later - at <= IDLE_SECONDS)


def busiest(folder: Path, ids: Collection[str]) -> str:
    """The session with the most of these turns, its subagents' among them. Empty with none."""
    found = Counter(path.relative_to(folder).parts[0].removesuffix(".jsonl") for path in folder.glob("**/*.jsonl") for i in {m.get("id") for _, m in transcripts.turns(path)} if i in ids)
    return found.most_common(1)[0][0] if found else ""


def spent(work: Path, since: float, until: float, skip: Collection[str] | None = None) -> dict[str, Any]:
    folder = transcripts.transcripts(work)
    every = messages(folder, since, until, skip=skip)
    sent = [m for m in every.values() if m.get("model") != SYNTHETIC]  # no model ran, so it's no turn and has no price
    prices = [usd(m.get("model", ""), m.get("usage", {})) for m in sent]
    priced = round(sum(p or 0 for p in prices), 4)
    written = [writes(m.get("usage", {})) for m in sent]
    first = setup(folder, since, until)
    most_held = peak(folder, since, until)
    if skip is None:
        minutes = round((until - since) / 60, 1)
    else:  # two rounded running totals, so the passes add up to the same sum whenever they run
        before, after = (round(session_seconds(folder, ids) / 60, 1) for ids in (set(skip), set(skip) | {m["id"] for m in sent}))
        minutes = round(after - before, 1)
    capped = priced + sum(max(usd(model, m.get("usage", {})) or 0 for model in RATES) for m, price in zip(sent, prices, strict=True) if price is None)
    return {
        **({} if skip is None else {"ids": sorted(every)}),  # what this pass read, so the caller marks exactly those
        "turns": len(sent),
        "model": most[0][0] if (most := Counter(m.get("model", "") for m in sent).most_common(1)) else "",
        "tokens_in": sum(map(input_tokens, sent)),
        "tokens_out": sum(m.get("usage", {}).get("output_tokens", 0) for m in sent),
        "cache_write_5m": sum(short for short, _ in written),
        "cache_write_1h": sum(long for _, long in written),
        **({} if first is None else {"setup_tokens": first}),
        **({"peak_context": most_held} if most_held else {}),
        **({"session_id": session} if (session := busiest(folder, {m["id"] for m in sent})) else {}),
        "minutes": minutes,
        "usd": None if None in prices else priced,
        **({"usd_capped": round(capped, 4)} if skip is not None and None in prices else {}),
    }


def line(label: str, s: dict[str, Any]) -> str:
    cost = "unpriced" if s["usd"] is None else f"${s['usd']:.2f}"
    return f"{label}: {s['turns']} turns, {s['tokens_in']:,} tokens in, {s['tokens_out']:,} out, {s['minutes']:.1f} min, {cost}"


def _since_claim(events: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """A run's key is used again by --restart, sweeps and re-reviews, so the log holds older runs' spend too. A scorer's grade of it and the reviewer panel are left out, as neither may use up its budget."""
    rounds: list[dict[str, Any]] = []
    for e in events:
        if e["type"] == "claimed":
            rounds = []
        elif e["type"] == "spent" and not (e.get("scorer") or e.get("panel")):
            rounds.append(e)
    return rounds


def by_step(events: Iterable[dict[str, Any]]) -> dict[str, float]:
    """This run's dollars by step, largest first, the lead agent's looks included. An unpriced round counts as 0."""
    found: Counter[str] = Counter()
    for e in _since_claim(events):
        found[e["step"]] += e["usd"] or 0
    return dict(found.most_common())


WORKSTREAM_LEAD = "workstream-lead"  # a session of the person's about the whole workstream: it has a cap of its own, so it isn't the run's budget


def total(events: Iterable[dict[str, Any]]) -> float:
    """What this run has spent against its budget, to the 4 places a round is logged to, so a sum that shows as the budget counts as it. The workstream lead's rounds are shown beside it but not counted."""
    return round(sum(usd for step, usd in by_step(events).items() if step != WORKSTREAM_LEAD), 4)


def breakdown(events: list[dict[str, Any]]) -> str:
    """Where this run's money went, on one line, saying so when some of it has no price."""
    unpriced = ", plus unpriced" if any(e["usd"] is None for e in _since_claim(events)) else ""
    return ", ".join(f"{step} ${usd:.2f}" for step, usd in by_step(events).items()) + unpriced


ROUND_FIELDS = ("turns", "tokens_in", "tokens_out", "minutes", "usd")


def figures(events: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Every round a run spent and their total, as data. `summary` writes its text from this, so the two can't differ. `usd` is None for a round with no price."""
    rounds = [e for e in events if e["type"] == "spent" and not e.get("scorer")]
    total = {k: sum(e[k] for e in rounds) for k in ROUND_FIELDS[:-1]}
    total["usd"] = None if any(e["usd"] is None for e in rounds) else sum(e["usd"] for e in rounds)
    return {"rounds": [{"step": e["step"] + (" check" if e.get("check") else "")} | {k: e[k] for k in ROUND_FIELDS} for e in rounds], "total": total}


def summary(events: Iterable[dict[str, Any]]) -> str:
    """Every round of every attempt. After a restart, the attempt the budget measures is shown too, so the total doesn't read as an overrun."""
    events = list(events)
    if not (found := figures(events))["rounds"]:
        return ""
    lines = ["Cost (API-equivalent USD):", *(line(e["step"], e) for e in found["rounds"]), line("Total", found["total"])]
    if len((attempt := figures(_since_claim(events)))["rounds"]) < len(found["rounds"]):
        lines.append(line("This attempt (what the budget counts)", attempt["total"]))
    return "\n".join(lines)
