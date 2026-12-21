"""What each step spent, from Claude Code's transcripts: agents run in panes, so no result event reports it. On a subscription the dollars are the API equivalent, not a bill."""

import contextlib
import json
import os
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from .throttle import LENGTHS, clock_time, within

# USD per million tokens: input, 5-minute cache write, 1-hour cache write, cache read, output.
# From platform.claude.com/docs/en/about-claude/pricing, 2026-10-31. A model not listed shows as unpriced.
RATES = {
    "claude-fable-5-1": (10, 12.5, 20, 0.25, 50),
    "claude-fable-5": (10, 12.5, 20, 1, 50),
    "claude-opus-5-5": (4, 5, 8, 0.2, 20),
    "claude-opus-5": (5, 6.25, 10, 0.5, 25),
    "claude-opus-4-8": (5, 6.25, 10, 0.5, 25),
    "claude-sonnet-5-5": (2, 2.5, 4, 0.1, 10),
    "claude-sonnet-5": (2, 2.5, 4, 0.2, 10),
    "claude-sonnet-4-6": (3, 3.75, 6, 0.3, 15),
    "claude-haiku-5-5": (0.1, 0.125, 0.2, 0.01, 0.5),
    "claude-haiku-4-5": (1, 1.25, 2, 0.1, 5),
}
HAIKU_LONG = 100_000  # Haiku 5.5 costs five times as much for a prompt over this
INPUT = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
SYNTHETIC = "<synthetic>"  # the model on a message Claude Code writes itself, such as its usage-limit notice


def transcripts(work: Path) -> Path:
    return claude_config() / "projects" / re.sub(r"[^a-zA-Z0-9]", "-", str(work))


def snapshots(path: Path) -> list[dict[str, Any]]:
    """The environment notes in a transcript: where the session ran, the folders it was given with --add-dir, and its scratchpad. Claude Code's own fields, so doctor checks they're still there."""
    found = (fields(entry.get("attachment")) for entry in entries(path))
    return [fields(note.get("snapshot")) for note in found if note.get("type") == "environment"]


def claude_config() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude")).expanduser()


def listed(note: dict[str, Any], files: Path) -> bool:
    """Whether the note's --add-dir folders hold this one, by where each really is: a link is no other folder."""
    given = note.get("additionalWorkingDirectories")
    return isinstance(given, list) and os.path.realpath(files) in {os.path.realpath(g) for g in given if isinstance(g, str)}


def scratchpads(folder: Path, files: Path) -> list[str]:
    """Each scratchpad named by a session in these transcripts that was given this run's folder. Any snapshot counts, as a resume drops --add-dir, so a later one may lack the folder while the session is still the run's. Untrusted: a transcript is written while an agent can run Bash."""
    found: list[str] = []
    for path in sorted(folder.glob("*.jsonl")):
        notes = snapshots(path)
        if any(listed(note, files) for note in notes):
            found += [where for note in notes if isinstance(where := note.get("scratchpadDirectory"), str) and where and where not in found]
    return found


def started(pid: int) -> str:
    """When the process began, in /proc/<pid>/stat's own units, or nothing if there is none."""
    try:
        return (Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split())[19]  # the name in front of it can hold spaces
    except (OSError, IndexError):
        return ""


SESSION = {"pid": int, "procStart": str, "sessionId": str, "cwd": str}  # what in_use reads of a session record


def in_use(files: Path) -> set[str]:
    """The scratchpads, by where they really are, of the sessions running now that were not given this run's folder. A record in Claude Code's sessions folder proves nothing alone: its process may have ended, or its pid gone to another, so its start time must match too. A session without a transcript or a note holds none that can be named."""
    held: set[str] = set()
    for record in (claude_config() / "sessions").glob("*.json"):
        try:
            session = fields(json.loads(record.read_text(encoding="utf-8")))
        except FileNotFoundError:  # a session that just ended
            continue
        pid, begun = session.get("pid"), session.get("procStart")
        if isinstance(pid, int) and (not Path(f"/proc/{pid}").exists() or (begun and isinstance(begun, str) and started(pid) != begun)):
            continue  # its process ended, or its pid went to another, so it protects nothing
        if not all(isinstance(session.get(name), kind) and session.get(name) != "" for name, kind in SESSION.items()):
            raise ValueError(f"{record.name} lacks a field ({', '.join(SESSION)}) that finding a running session's scratchpad needs")  # its process may be running, and its scratchpad can't be found
        name, cwd = session["sessionId"], session["cwd"]
        transcript = transcripts(Path(cwd)) / f"{name}.jsonl"
        notes = snapshots(transcript) if transcript.is_file() else []
        if not any(listed(note, files) for note in notes):
            held |= {os.path.realpath(where) for note in notes if isinstance(where := note.get("scratchpadDirectory"), str) and where}
    return held


TASK_ID = re.compile(r"<task-id>(\w+)</task-id>")


DENIED = re.compile(r"^Permission to use Bash with command .* has been denied\.$", re.DOTALL)


def refused(folder: Path, since: float) -> list[str]:
    """The first line of each Bash command the settings refused an agent in this checkout since then. A hook's refusal reads differently, and isn't one."""
    found: list[str] = []
    for path in folder.glob("*.jsonl"):
        if path.stat().st_mtime < since:
            continue
        commands: dict[str, str] = {}
        for entry in entries(path):
            content = (entry.get("message") or {}).get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use" and block.get("name") == "Bash":
                    commands[block.get("id", "")] = str((block.get("input") or {}).get("command", ""))
                elif block.get("type") == "tool_result" and block.get("is_error") and block.get("tool_use_id") in commands:
                    said = block.get("content")
                    try:
                        at = datetime.fromisoformat(str(entry.get("timestamp", "")).replace("Z", "+00:00")).timestamp()
                    except ValueError:
                        continue
                    if isinstance(said, str) and DENIED.match(said) and at >= since:
                        found.append(commands[block["tool_use_id"]].splitlines()[0][:120])
    return list(dict.fromkeys(found))


# The wordings of a refusal: a Bash deny rule, a file tool's deny rule, and a Bash path check, which names the path in full.
REFUSALS = re.compile(r"^Permission to use |File is in a directory that is denied by your permission settings| was blocked by a deny rule")


def _result_text(content: object) -> str:
    return content if isinstance(content, str) else plain(content)


def touched(folder: Path, since: float, until: float, spots: list[str], codes: set[str], known: Callable[[set[str]], set[str]]) -> tuple[list[str], list[str]]:
    """The calls in this window, in the session's transcripts and its subagents', that reached the hidden tests, each as its tool and the first line of its input: those that got through, then those the settings refused. A call counts when its input names the folder in any of its `spots`, or its output holds the folder's full path or a line from `codes`, unless `known` says that line is already at the base. Only calls and their outputs are read: Claude Code copies the deny rules, which name the folder, into every transcript.  No output goes in the result, as the builder reads what's recorded."""
    reached: dict[str, str] = {}
    refused: dict[str, str] = {}
    pending: list[tuple[str, str, set[str]]] = []
    calls: dict[str, tuple[str, bool]] = {}  # by transcript and id: its label, and whether its input names the folder
    for path in folder.glob("**/*.jsonl"):
        if path.stat().st_mtime < since:
            continue
        for entry in entries(path):
            try:
                at = datetime.fromisoformat(str(entry.get("timestamp", "")).replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
            content = fields(entry.get("message")).get("content")
            for block in map(fields, content) if isinstance(content, list) else ():
                key = f"{path}:{block.get('tool_use_id') or block.get('id')}"
                if block.get("type") == "tool_use":
                    given = fields(block.get("input"))
                    first = str(given.get("command") or given.get("file_path") or given.get("pattern") or "").strip().splitlines()[:1]
                    shown = "" if not first or any(code in first[0] for code in codes) else f": {first[0][:120]}"  # a line of a test never goes in the log
                    calls[key] = (f"{block.get('name', 'tool')}{shown}", since <= at <= until and any(spot in json.dumps(given, ensure_ascii=False) for spot in spots))
                elif block.get("type") == "tool_result":
                    said = _result_text(block.get("content"))
                    label, named = calls.get(key, ("output", False))
                    denied = bool(block.get("is_error")) and REFUSALS.search(said) is not None
                    if named:
                        (refused if denied else reached)[key] = label
                    elif since <= at <= until and denied:
                        if spots[0] in said:  # a call that didn't name the folder, refused by a check that did
                            refused[key] = label
                    elif since <= at <= until:
                        if spots[0] in said:
                            reached[key] = label
                        elif found := {code for code in codes if code in said}:
                            pending.append((key, label, found))
    old = known({code for _, _, found in pending for code in found}) if pending else set()
    for key, label, found in pending:
        if found - old:
            reached[key] = label
    return list(dict.fromkeys(reached.values())), list(dict.fromkeys(refused.values()))


def entries(path: Path) -> Iterator[dict[str, Any]]:
    """Each line of a transcript that holds a JSON object. The last one may be half written."""
    for line in path.read_text(encoding="utf-8", errors="replace").split("\n"):  # splitlines() also breaks on U+2028 and the like, which JSON leaves unescaped
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            yield entry


def fields(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def plain(content: object) -> str:
    """A message's own text, leaving out tool results."""
    if isinstance(content, list):
        return "".join(str(block.get("text", "")) for block in map(fields, content) if block.get("type") == "text")
    return content if isinstance(content, str) else ""


def notice(entry: dict[str, Any]) -> str:
    """The text of a task notification Claude Code put on this line, if it is one."""
    kind, attachment = entry.get("type"), fields(entry.get("attachment"))
    if kind == "user" and fields(entry.get("origin")).get("kind") == "task-notification":
        return plain(fields(entry.get("message")).get("content"))  # a header may come before the tag
    text = ""
    if kind == "queue-operation" and entry.get("operation") == "enqueue":
        text = plain(entry.get("content"))
    elif kind == "attachment" and attachment.get("commandMode") == "task-notification":
        text = plain(attachment.get("prompt"))
    return text if text.startswith("<task-notification>") else ""


def background(work: Path, since: float) -> set[str]:
    """Commands and agents an agent started in the background and hasn't heard back from. It ends its turn to wait, so its pane looks finished."""
    started: set[str] = set()
    ended: set[str] = set()
    # Only the fields Claude Code writes itself: anything an agent reads or runs can quote a notice.
    for path in transcripts(work).glob("*.jsonl"):
        if path.stat().st_mtime < since:
            continue
        for entry in entries(path):
            result = fields(entry.get("toolUseResult")) if entry.get("type") == "user" else {}
            if task := result.get("backgroundTaskId"):
                started.add(task)
            if result.get("status") == "async_launched" and (task := result.get("agentId")):
                started.add(task)
            if "task_type" in result and (task := result.get("task_id")):  # stopping a task sends no notice
                ended.add(task)
            if found := TASK_ID.search(notice(entry)):  # the first: the event text after it can hold anything
                ended.add(found[1])
    return started - ended


# Claude Code's account of a reply the usage limit refused, and its own notice after it. Only fields it writes itself: an agent can quote the text.
USAGE_LIMIT = "usage_limit_reached"
LIMIT = ("apiError", "apiErrorParams.rate_limit_info.rateLimitType", "apiErrorParams.rate_limit_info.resetsAt")
REACHED, RESET = "Usage limit reached", "Usage limit reset"  # how its notices start
NOTICE_TIME = re.compile(r"\bat (?:(?P<hour>\d+)(?::(?P<minute>\d+))?(?P<half>am|pm))\b")  # "set to continue automatically at 4:50am", in the machine's time


def limit_notice(entry: dict[str, Any]) -> str:
    """Which of Claude Code's own limit notices this line is: REACHED, RESET or neither. Not an agent's quote of one."""
    said = entry.get("content")
    if entry.get("type") != "system" or entry.get("subtype") != "informational" or not isinstance(said, str):
        return ""
    return next((start for start in (REACHED, RESET) if said.startswith(start)), "")


def said_since(work: Path, since: float) -> Iterator[tuple[float, dict[str, Any]]]:
    """Each line with a time since then, from the agent's own sessions."""
    for path in transcripts(work).glob("*.jsonl"):  # subagents' sit in folders below
        if path.stat().st_mtime < since:
            continue
        for entry in entries(path):
            try:
                at = datetime.fromisoformat(entry["timestamp"]).timestamp()
            except (ValueError, KeyError, TypeError):
                continue
            if at >= since:
                yield at, entry


def last_said(work: Path, since: float) -> tuple[float, dict[str, Any], dict[str, Any]]:
    """The last reply or limit notice since then, with its time, and the last reply."""
    last: tuple[float, dict[str, Any]] = (since, {})
    reply: dict[str, Any] = {}
    for at, entry in said_since(work, since):
        if entry.get("type") != "assistant" and not limit_notice(entry):
            continue
        if at >= last[0]:
            last = (at, entry)
            if entry.get("type") == "assistant":
                reply = entry
    return *last, reply


def limited(work: Path, since: float) -> bool:
    """Whether the last thing since then was Claude Code saying a limit is used up, by its notice or a refusal."""
    _, found, _ = last_said(work, since)
    return limit_notice(found) == REACHED or found.get("apiError") == USAGE_LIMIT


def cut_off(work: Path, since: float) -> float:
    """When the 5h or weekly limit resets, if the last thing since then was Claude Code saying it's used up, otherwise 0."""
    at, found, reply = last_said(work, since)
    if limit_notice(found) != REACHED:
        return refusal(found)
    if reply.get("apiError") == USAGE_LIMIT:  # the refusal before the notice says which limit, and when
        return refusal(reply)
    # No refusal to say which limit, and a bare time of day: the next one after the notice, if it fits the 5h window.
    said = NOTICE_TIME.search(found["content"])
    reset = clock_time(None, None, *said.group("hour", "minute", "half"), None, at) if said else None
    return reset if reset is not None and within(reset, at, LENGTHS["5h"]) else 0


def refusal(found: dict[str, Any]) -> float:
    """The reset a refused reply gives, if it is the 5h or weekly limit's."""
    limit = fields(fields(found.get("apiErrorParams")).get("rate_limit_info"))
    resets = limit.get("resetsAt")
    if found.get("apiError") != USAGE_LIMIT or limit.get("rateLimitType") not in ("five_hour", "seven_day") or not isinstance(resets, (int, float)):
        return 0
    return resets


def api_error(work: Path, since: float) -> tuple[str, bool]:
    """Claude Code's own words where the last reply since then is its API error, and whether the cause passes: a dropped connection, overload, 5xx or timeout. Otherwise ("", False)."""
    latest, reply = since, {}
    for at, entry in said_since(work, since):
        if entry.get("type") == "assistant" and at >= latest:
            latest, reply = at, entry
    if not reply.get("isApiErrorMessage"):  # only Claude Code sets it: an agent can quote the text
        return "", False
    status = reply.get("apiErrorStatus")
    # It calls a dropped connection, a 5xx and its own timeout a server_error, but not a 408.
    passing = reply.get("error") == "server_error" or isinstance(status, int) and (status == 408 or 500 <= status <= 599)
    return plain(fields(reply.get("message")).get("content")), passing and reply.get("apiError") != USAGE_LIMIT


TASK = "toolUseResult.backgroundTaskId on a user line"
NOTICE = "a task notification carrying <task-id>"
NOTICE_LIMIT = "a system line of subtype 'informational' saying 'Usage limit reached'"
# What every turn must hold. The time is checked through turns(), which also needs to read it.
TURN = ("message.id", "message.model", *(f"message.usage.{name}" for name in (*INPUT, "output_tokens", "cache_creation.ephemeral_1h_input_tokens")))


def holds(value: object, dotted: str) -> bool:
    for name in dotted.split("."):
        if name not in fields(value):
            return False
        value = fields(value)[name]
    return True


def unread(folder: Path, since: float) -> tuple[list[str], list[str]]:
    """What the sessions written since then lack of what's read above, and what they never had the chance to show. A rename in Claude Code fails silently: a step looks finished early, or costs nothing."""
    paths = [path for path in folder.glob("*.jsonl") if path.stat().st_mtime >= since]
    lines = [entry for path in paths for entry in entries(path)]
    replies = [entry for entry in lines if entry.get("type") == "assistant"]
    if not replies:
        return ["type 'assistant'"], [TASK, NOTICE, *LIMIT, NOTICE_LIMIT]
    # The limit can't be brought on to look, so its fields are only checked on a launch that happens to meet it.
    refused = [entry for entry in replies if entry.get("error") == "rate_limit"]
    gone = [name for name in LIMIT if refused and not any(holds(entry, name) for entry in refused)]
    # Its notice comes with the refusal, but where no refusal came (as once happened) it can't be told apart from other system lines.
    told = [entry for entry in lines if limit_notice(entry) == REACHED]
    gone += [NOTICE_LIMIT] if refused and not told else []
    untried = [] if refused else [*LIMIT, NOTICE_LIMIT]
    missing = [name for name in TURN if not any(holds(entry, name) for entry in replies)]
    if not any("scratchpadDirectory" in note for path in paths for note in snapshots(path)):  # cleanup finds a run's scratchpads by it
        missing.append("attachment.snapshot.scratchpadDirectory")
    if not any(True for path in paths for _ in turns(path)):
        missing.insert(0, "timestamp")
    blocks = [(entry, block) for entry in lines for content in [fields(entry.get("message")).get("content")] if isinstance(content, list) for block in map(fields, content)]
    asked = {b.get("id") for e, b in blocks if e.get("type") == "assistant" and b.get("type") == "tool_use" and b.get("name") == "Bash" and fields(b.get("input")).get("run_in_background")}
    # A call that was refused or failed has no task for real reasons.
    ran = [entry for entry, b in blocks if b.get("type") == "tool_result" and b.get("tool_use_id") in asked and not b.get("is_error")]
    if not ran:
        return [*missing, *gone], [TASK, NOTICE, *untried]
    tasks = {task for e in ran if e.get("type") == "user" and (task := fields(e.get("toolUseResult")).get("backgroundTaskId"))}
    ended = {told[1] for entry in lines if (told := TASK_ID.search(notice(entry)))}
    if not tasks:  # with no id to match a notice to, any one shows they're still read
        return [*missing, TASK, *([] if ended else [NOTICE]), *gone], untried
    return [*missing, *([] if tasks <= ended else [NOTICE]), *gone], untried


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


def turns(path: Path) -> Iterator[tuple[float, dict[str, Any]]]:
    """Each assistant line of a transcript, with its time."""
    for entry in entries(path):
        try:
            if entry.get("type") == "assistant" and isinstance(entry["message"], dict):
                yield datetime.fromisoformat(entry["timestamp"]).timestamp(), entry["message"]
        except (ValueError, KeyError, TypeError):
            continue


def messages(folder: Path, since: float, until: float, pattern: str = "**/*.jsonl", skip: Collection[str] | None = None) -> dict[str, dict[str, Any]]:
    """Each message sent in this window, by id. The default pattern takes in subagents' transcripts, which `*.jsonl` leaves out. With `skip`, every message not in it counts whatever its time, as a line is written some seconds after the time it carries and a window can't tell which are in yet."""
    found: dict[str, dict[str, Any]] = {}
    for path in folder.glob(pattern):
        for at, message in turns(path):
            if "id" in message and (skip is None and since <= at <= until or skip is not None and message["id"] not in skip):
                found[message["id"]] = message  # One message spans several lines; the last holds its final count.
    return found


def input_tokens(message: dict[str, Any]) -> int:
    return sum(message.get("usage", {}).get(f, 0) for f in INPUT)


def setup(folder: Path, since: float, until: float) -> int | None:
    """The first turn's input of a session that started in this window: what an agent reads before it does anything. Subagents' transcripts sit in folders below, so they don't count."""
    firsts = (next(((at, input_tokens(m)) for at, m in turns(path) if input_tokens(m)), None) for path in folder.glob("*.jsonl"))
    new = [first for first in firsts if first and since <= first[0] <= until]
    return min(new)[1] if new else None


def peak(folder: Path, since: float, until: float) -> int:
    """The largest input to any one turn of the step's own sessions, so how full its context got. A subagent has a context of its own. 0 with no turns."""
    return max((input_tokens(m) for m in messages(folder, since, until, "*.jsonl").values() if m.get("model") != SYNTHETIC), default=0)


def spent(work: Path, since: float, until: float, skip: Collection[str] | None = None) -> dict[str, Any]:
    folder = transcripts(work)
    every = messages(folder, since, until, skip=skip)
    sent = [m for m in every.values() if m.get("model") != SYNTHETIC]  # no model ran, so it's no turn and has no price
    prices = [usd(m.get("model", ""), m.get("usage", {})) for m in sent]
    written = [writes(m.get("usage", {})) for m in sent]
    first = setup(folder, since, until)
    most_held = peak(folder, since, until)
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
        "minutes": round((until - since) / 60, 1),
        "usd": None if None in prices else round(sum(p or 0 for p in prices), 4),
    }


def line(label: str, s: dict[str, Any]) -> str:
    cost = "unpriced" if s["usd"] is None else f"${s['usd']:.2f}"
    return f"{label}: {s['turns']} turns, {s['tokens_in']:,} tokens in, {s['tokens_out']:,} out, {s['minutes']:.1f} min, {cost}"


def _since_claim(events: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """A run's key is used again by --restart, sweeps and re-reviews, so the log holds older runs' spend too. A scorer's grade of it is left out, as that mustn't use up its budget."""
    rounds: list[dict[str, Any]] = []
    for e in events:
        if e["type"] == "claimed":
            rounds = []
        elif e["type"] == "spent" and not e.get("scorer"):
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


def unread_sessions(work: Path, since: float) -> list[str]:
    """What the records of sessions started in this checkout since then lack of what in_use reads, so a rename in Claude Code shows in doctor and not as a cleanup that quietly protects nothing."""
    records = []
    for path in (claude_config() / "sessions").glob("*.json"):
        with contextlib.suppress(OSError, ValueError):
            found = fields(json.loads(path.read_text(encoding="utf-8")))
            if path.stat().st_mtime >= since and os.path.realpath(found["cwd"] if isinstance(found.get("cwd"), str) else work) == os.path.realpath(work):
                records.append(found)
    gaps = [f"sessions/<pid>.json {name}" for name, kind in SESSION.items() if not any(isinstance(r.get(name), kind) for r in records)]
    if gaps:
        return gaps
    # A start time that isn't /proc's own would leave every pid looking reused.
    odd = any(started(r["pid"]) not in ("", r["procStart"]) for r in records if isinstance(r.get("pid"), int) and isinstance(r.get("procStart"), str))
    return ["sessions/<pid>.json procStart as /proc/<pid>/stat gives it"] if odd else []
