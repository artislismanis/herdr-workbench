"""What Claude Code's transcripts hold: where they are, their lines, and what a session shows of its own state. Claude Code writes them, so a change in its format is a change here."""

import contextlib
import json
import os
import re
import sys
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from .throttle import LENGTHS, clock_time, within

INPUT = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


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


def _role(record: Path) -> str:
    """What workshop started the session as, or nothing."""
    with contextlib.suppress(OSError, ValueError):
        return str(fields(json.loads(record.read_text(encoding="utf-8"))).get("role", ""))
    return ""


def turn_end(folder: Path, files: Path, since: float, records: Path) -> float:
    """When an agent given this run's folder last replied since then, or 0 where none can be read. A talk or a session of yours never counts: features/second_check.md."""
    last = 0.0
    for path in folder.glob("*.jsonl"):
        if path.stat().st_mtime >= since and _role(records / f"{path.stem}.guard") == "run" and any(listed(note, files) for note in snapshots(path)):
            last = max([last, *(at for at, _ in turns(path) if at >= since)])
    return last


def started(pid: int) -> str:
    """When the process began, in /proc/<pid>/stat's own units, or nothing if there is none."""
    try:
        return (Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace").rsplit(")", 1)[1].split())[19]  # the name in front of it can hold spaces
    except (OSError, IndexError):
        return ""


SESSION = {"pid": int, "procStart": str, "sessionId": str, "cwd": str}  # what in_use reads of a session record


def running() -> Iterator[dict[str, Any]]:
    """The record of each session running now. A record in Claude Code's sessions folder proves nothing alone: its process may have ended, or its pid gone to another, so its start time must match too."""
    for record in (claude_config() / "sessions").glob("*.json"):
        try:
            session = fields(json.loads(record.read_text(encoding="utf-8")))
        except FileNotFoundError:  # a session that just ended
            continue
        pid, begun = session.get("pid"), session.get("procStart")
        if isinstance(pid, int) and (not Path(f"/proc/{pid}").exists() or (begun and isinstance(begun, str) and started(pid) != begun)):
            continue  # its process ended, or its pid went to another, so it protects nothing
        if not all(isinstance(session.get(name), kind) and session.get(name) != "" for name, kind in SESSION.items()):
            raise ValueError(f"{record.name} lacks a field ({', '.join(SESSION)}) that finding a running session needs")  # its process may be running
        yield session


def in_use(files: Path) -> set[str]:
    """The scratchpads, by where they really are, of the sessions running now that were not given this run's folder. A session without a transcript or a note holds none that can be named."""
    held: set[str] = set()
    for session in running():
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
            for block in blocks(entry):
                if block.get("type") == "tool_use" and block.get("name") == "Bash":
                    commands[block.get("id", "")] = str((block.get("input") or {}).get("command", ""))
                elif block.get("type") == "tool_result" and block.get("is_error") and block.get("tool_use_id") in commands:
                    said = block.get("content")
                    if (at := when(entry)) is not None and isinstance(said, str) and DENIED.match(said) and at >= since:
                        found.append(commands[block["tool_use_id"]].splitlines()[0][:120])
    return list(dict.fromkeys(found))


# The wordings of a refusal: a Bash deny rule, a file tool's deny rule, and a Bash path check, which names the path in full.
REFUSALS = re.compile(r"^Permission to use |File is in a directory that is denied by your permission settings| was blocked by a deny rule")


GUARD_HOOK = "workshop acting-guard"
# How each kind of rule words its refusal, from the start of the result, so output that only quotes one never counts. A hook that asks for a step first is none of these: features/denied.md.
DENIALS = {
    "bash_rule": DENIED,
    "tool_rule": re.compile(r"^Permission to use \S+( .*)? has been denied\.$", re.DOTALL),
    "path_rule": re.compile(r"^(<tool_use_error>)?(File is in a directory that is denied by your permission settings|(\S+ (from|to)|Output redirection to) '[^\n]*' was blocked by a deny rule|\S+ reads '[^\n]*' after a cd whose target cannot be resolved, and a deny rule )"),
    "auto_mode": re.compile(r"^Permission for this action was denied by the Claude Code auto mode classifier\."),
    "safety_check": re.compile(r"^Permission for this command was denied by a built-in Claude Code safety check"),
    "guard": re.compile(rf"^PreToolUse:\w+ hook error: \[{GUARD_HOOK}( [^\n]*)?\]: Refused: "),
}


def denials(folder: Path, since: float, until: float) -> list[tuple[str, str, str]]:
    """Each call a rule denied in this window, in the session's transcripts and its subagents', as its id, tool and kind of rule. Nothing of the call or the message."""
    return list({call: (call, tool, kind) for call, tool, kind, _ in _denied(folder, since, until)}.values())  # two transcripts can hold one call


def denied_commands(folder: Path) -> dict[str, str]:
    """Each denied call's Bash command in full, or "" for another tool, by the call's id. For memory only: a command can hold a token."""
    return {call: command for call, _, _, command in _denied(folder, 0, float("inf"))}


def ran(folder: Path, since: float, until: float) -> dict[str, str] | None:
    """Each command run in this window by the session and its subagents, by the call's id, without those a rule denied. None where no agent has a line in it. For memory only: a command can hold a token."""
    found: dict[str, str] = {}
    seen = False
    for path in folder.glob("**/*.jsonl"):
        if path.stat().st_mtime < since:
            continue
        for entry in entries(path):
            if entry.get("type") != "assistant" or (at := when(entry)) is None or not since <= at <= until:
                continue
            seen = True
            for block in blocks(entry):
                if block.get("type") == "tool_use" and isinstance(command := fields(block.get("input")).get("command"), str):  # Monitor runs one too
                    found[str(block.get("id"))] = command
    for call, *_ in _denied(folder, since, until):
        found.pop(call, None)
    return found if seen else None


def _denied(folder: Path, since: float, until: float) -> Iterator[tuple[str, str, str, str]]:
    for path in folder.glob("**/*.jsonl"):
        if path.stat().st_mtime < since:
            continue
        tools: dict[str, str] = {}
        commands: dict[str, str] = {}
        for entry in entries(path):
            for block in blocks(entry):
                if block.get("type") == "tool_use":
                    tools[str(block.get("id"))] = str(block.get("name"))
                    if block.get("name") == "Bash":
                        commands[str(block.get("id"))] = str(fields(block.get("input")).get("command", ""))
                elif block.get("type") == "tool_result" and block.get("is_error") and (call := str(block.get("tool_use_id"))) in tools:
                    said = _result_text(block.get("content"))
                    kind = next((kind for kind, wording in DENIALS.items() if wording.match(said)), "")
                    if kind and (at := when(entry)) is not None and since <= at <= until:
                        yield call, tools[call], kind, commands.get(call, "")


def timed(folder: Path, since: float, until: float, wanted: Callable[[str], bool]) -> list[tuple[float, float]]:
    """When each Bash call that `wanted` picks ran inside this window, in the session's transcripts and its subagents'. A call sent to the background ends at its task's notice or stop. A refused call never ran."""
    began: dict[str, float] = {}
    ended: dict[str, float] = {}
    tasks: dict[str, str] = {}  # by call
    done: dict[str, float] = {}  # by task
    for path in folder.glob("**/*.jsonl"):
        if path.stat().st_mtime < since:
            continue
        for entry in entries(path):
            if (at := when(entry)) is None:
                continue
            result = fields(entry.get("toolUseResult")) if entry.get("type") == "user" else {}
            if task := task_ended(entry):
                done[task] = min(at, done.get(task, at))
            for block in blocks(entry):
                if block.get("type") == "tool_use" and block.get("name") == "Bash" and wanted(str(fields(block.get("input")).get("command", ""))):
                    began.setdefault(str(block.get("id")), at)
                elif block.get("type") == "tool_result" and (call := str(block.get("tool_use_id"))) in began:
                    if block.get("is_error") and any(wording.match(_result_text(block.get("content"))) for wording in DENIALS.values()):
                        del began[call]
                        continue
                    ended.setdefault(call, at)
                    if task := result.get("backgroundTaskId"):
                        tasks[call] = str(task)
    spans = []
    for call, start in began.items():
        end = done.get(tasks[call]) if call in tasks else ended.get(call)
        if end is None:  # still running. From an earlier round, its end was lost, and it would fill each round after
            end = until if start >= since else since
        if (end := min(end, until)) > (start := max(start, since)):
            spans.append((start, end))
    return spans


def task_ended(entry: dict[str, Any]) -> str:
    """The task or helper this line says has ended, by its notice or its stop, or ""."""
    result = fields(entry.get("toolUseResult")) if entry.get("type") == "user" else {}
    told = TASK_ID.search(notice(entry))
    return str(told[1] if told else result.get("task_id") or "" if "task_type" in result else "")


def maker_ended(session: str, command: str, shown: str) -> bool | None:
    """Whether the agent whose Bash call of `command` printed `shown` has ended: the session, or a helper inside it, which has the same session id. None where that can't be told. A helper sent more work writes on after its notice, so only a notice after its last line counts."""
    paths = [path for shape in (f"*/{session}.jsonl", f"*/{session}/subagents/**/*.jsonl") for path in (claude_config() / "projects").glob(shape)]
    if not paths or not (claude_config() / "sessions").is_dir():
        return None
    if all(one["sessionId"] != session for one in running()):
        return True
    makers: dict[str, float] = {}  # each one's last line
    ends: dict[str, float] = {}
    for path in paths:
        calls, last, made = set(), 0.0, False
        for entry in entries(path):
            at = when(entry) or 0.0
            last = max(last, at)
            for name in filter(None, (task_ended(entry), _finished(entry))):
                ends[name] = max(at, ends.get(name, 0.0))
            for block in blocks(entry):
                if block.get("type") == "tool_use" and block.get("name") == "Bash" and command in str(fields(block.get("input")).get("command", "")):
                    calls.add(block.get("id"))
                made = made or block.get("type") == "tool_result" and block.get("tool_use_id") in calls and shown in _result_text(block.get("content"))
        if made:
            makers[path.stem.removeprefix("agent-")] = last
    return all(name != session and ends.get(name, -1.0) >= last for name, last in makers.items()) if makers else None


def _finished(entry: dict[str, Any]) -> str:
    """The helper whose whole answer is on this line, as one that ran in the foreground sends no notice."""
    result = fields(entry.get("toolUseResult"))
    return str(result.get("agentId")) if result.get("status") == "completed" else ""


def _result_text(content: object) -> str:
    return content if isinstance(content, str) else plain(content)


def touched(folder: Path, since: float, until: float, spots: list[str], codes: set[str], known: Callable[[set[str]], set[str]]) -> tuple[list[str], list[str]]:
    """The calls in this window, in the session's transcripts and its subagents', that reached the hidden tests, each as its tool and the first line of its input: those that got through, then those the settings refused. A call counts when its input names the folder in any of its `spots`, or its output holds the folder's full path or a line from `codes`, unless `known` says that line is already at the base. Only calls and their outputs are read: Claude Code copies the deny rules, which name the folder, into every transcript.  No output goes in the result, as the builder reads what's recorded."""
    reached: dict[str, str] = {}
    refused: dict[str, str] = {}
    hidden_lines: set[str] = set()  # labels of denied Bash calls, named by their tool alone, once counted
    pending: list[tuple[str, str, set[str]]] = []
    calls: dict[str, tuple[str, bool]] = {}  # by transcript and id: its label, and whether its input names the folder
    for path in folder.glob("**/*.jsonl"):
        if path.stat().st_mtime < since:
            continue
        for entry in entries(path):
            if (at := when(entry)) is None:
                continue
            for block in blocks(entry):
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
                    if label.startswith("Bash:") and block.get("is_error") and (denied or any(wording.match(said) for wording in DENIALS.values())):
                        hidden_lines.add(label)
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
    got_through, turned_away = (["Bash" if label in hidden_lines else label for label in dict.fromkeys(found.values())] for found in (reached, refused))
    return got_through, turned_away


def entries(path: Path, holding: tuple[str, ...] = ()) -> Iterator[dict[str, Any]]:
    """Each line of a transcript that holds a JSON object. The last one may be half written. With `holding`, only a line with one of those is parsed, as a long chat takes seconds to parse whole."""
    for line in path.read_text(encoding="utf-8", errors="replace").split("\n"):  # splitlines() also breaks on U+2028 and the like, which JSON leaves unescaped
        if holding and not any(mark in line for mark in holding):
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            yield entry


def _typed(entry: dict[str, Any]) -> str:
    """The text of a message a person typed, or nothing. One typed while a turn runs is an attachment."""
    queued = entry.get("type") == "attachment"
    said = fields(entry.get("attachment") if queued else entry)
    if not (queued or entry.get("type") == "user") or entry.get("isSidechain") or fields(said.get("origin")).get("kind") != "human":
        return ""
    return plain(said.get("prompt") if queued else fields(said.get("message")).get("content")).strip()


def _queued(entry: dict[str, Any], held: list[tuple[str, float]]) -> None:
    """Keeps `held` as the messages typed during a turn that Claude Code has yet to take in. A queue line has no origin, and a task's notice starts with `<`.

    A `user` line with the same text also drops a queued one. Some get no end, so `dequeue` can miss.
    """
    if entry.get("type") == "user" and not entry.get("isSidechain"):
        taken = plain(fields(entry.get("message")).get("content")).strip()
        held[:] = [one for one in held if one[0] != taken]
    if entry.get("type") != "queue-operation":
        return
    said = plain(entry.get("content")).strip()
    if entry.get("operation") == "enqueue":
        held.append((said, when(entry) or 0.0))
    elif entry.get("operation") == "remove":
        held[:] = [one for one in held if one[0] != said]
    elif entry.get("operation") == "dequeue":
        del held[:1]
    else:
        held.clear()  # pulled back to edit


def spoke_at(folder: Path, ignored: str, replied: bool = True) -> float:
    """When a person last typed a message in these sessions that has a finished reply, or 0. `ignored` is a line that is typed for them.

    Without `replied`, any typed message counts, and a chat that can't be read raises, as leaving it out could miss one.
    """
    found = 0.0
    try:
        paths = sorted(path for path in folder.iterdir() if path.suffix == ".jsonl")  # glob() hides a folder that can't be read
    except FileNotFoundError:
        paths = []
    except OSError as failed:
        if not replied:
            raise
        print(f"workshop: {folder} can't be read, so it's left out: {failed}", file=sys.stderr)
        paths = []
    for path in paths:
        waiting, held = 0.0, []
        try:
            marks = ('"human"', '"end_turn"', '"queue-operation"') + (() if replied else ('"user"',))
            for entry in entries(path, marks):
                _queued(entry, held)
                if entry.get("type") == "assistant" and not entry.get("isSidechain") and fields(entry.get("message")).get("stop_reason") == "end_turn":
                    found, waiting = max(found, waiting), 0.0
                elif (text := _typed(entry)) and text != ignored and (at := when(entry)) is not None:
                    waiting = max(waiting, at)
        except OSError as failed:
            if not replied:
                raise
            print(f"workshop: {path} can't be read, so it's left out: {failed}", file=sys.stderr)
        if not replied:
            found = max([found, waiting, *(at for said, at in held if said and said != ignored and not said.startswith("<"))])
    return found


def fields(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def when(entry: dict[str, Any]) -> float | None:
    """The time on a line, in seconds, with a trailing Z read as UTC. Nothing for a missing or bad stamp."""
    try:
        return datetime.fromisoformat(str(entry.get("timestamp", "")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def blocks(entry: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """The content blocks of a line's message. A line with no list of them holds none, and a block that is no object is skipped."""
    content = fields(entry.get("message")).get("content")
    if isinstance(content, list):
        yield from (block for block in content if isinstance(block, dict))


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
            if (at := when(entry)) is not None and at >= since:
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


def replied(work: Path, since: float) -> bool:
    """Whether the last thing since then was a reply of the agent's own: no refusal, no API error and no limit notice."""
    _, found, _ = last_said(work, since)
    return found.get("type") == "assistant" and found.get("apiError") != USAGE_LIMIT and not found.get("isApiErrorMessage")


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


def cut_window(work: Path, since: float) -> str:
    """Which window that cut-off is of, by its name in the refusal. A notice with no refusal is the 5h window's."""
    _, found, reply = last_said(work, since)
    noticed = limit_notice(found) == REACHED
    named = reply if noticed else found
    if refusal(named):
        return named["apiErrorParams"]["rate_limit_info"]["rateLimitType"]
    return "five_hour" if noticed else ""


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


def model_refused(work: Path, since: float) -> str:
    """Claude Code's own words where the last reply since then says it can't use the model. Otherwise ""."""
    _, _, reply = last_said(work, since)
    refused = reply.get("isApiErrorMessage") and reply.get("error") == "model_not_found"
    return plain(fields(reply.get("message")).get("content")) if refused else ""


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
    pairs = [(entry, block) for entry in lines for block in blocks(entry)]
    asked = {b.get("id") for e, b in pairs if e.get("type") == "assistant" and b.get("type") == "tool_use" and b.get("name") == "Bash" and fields(b.get("input")).get("run_in_background")}
    # A call that was refused or failed has no task for real reasons.
    ran = [entry for entry, b in pairs if b.get("type") == "tool_result" and b.get("tool_use_id") in asked and not b.get("is_error")]
    if not ran:
        return [*missing, *gone], [TASK, NOTICE, *untried]
    tasks = {task for e in ran if e.get("type") == "user" and (task := fields(e.get("toolUseResult")).get("backgroundTaskId"))}
    ended = {told[1] for entry in lines if (told := TASK_ID.search(notice(entry)))}
    if not tasks:  # with no id to match a notice to, any one shows they're still read
        return [*missing, TASK, *([] if ended else [NOTICE]), *gone], untried
    return [*missing, *([] if tasks <= ended else [NOTICE]), *gone], untried


def turns(path: Path) -> Iterator[tuple[float, dict[str, Any]]]:
    """Each assistant line of a transcript, with its time."""
    for entry in entries(path):
        if entry.get("type") == "assistant" and isinstance(entry.get("message"), dict) and (at := when(entry)) is not None:
            yield at, entry["message"]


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
