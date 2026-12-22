"""The hook that hides tokens in what an agent's tools print, and the note on a run where one got through. See hide_tokens.md."""

import json
import re
import sys
from pathlib import Path
from typing import Any

from ..events import NAME, Event, Field
from ..leaks import ASSIGNED, HIDE_HOOK as HOOK, SHAPES, is_value

HIDDEN = "<hidden secret>"
FAILED_CALL = "a failed call printed what looks like a token, and a hook can't change that output"
MANAGED = Path("/etc/claude-code/managed-settings.json")
SEEN = "hide-tokens.json"  # how far each transcript was read
WHY = {"failed call": FAILED_CALL, "broke": "the hook that hides tokens broke", "stopped": "a hook after a tool call was stopped before it ended"}

HEADER = dict(SHAPES)["a private key"].pattern
START = r"(?:(?<![A-Za-z0-9+])|(?<=\\[nrt])|(?<=\dm)|(?m:(?<=^\+))|(?<=\\n\+))"  # so that no picture in base64 loses a piece
# Looser than the commit scan: no word boundary, and the whole of the token.
SECRET = re.compile("|".join([
    *(rf"(?:{shape.pattern})[\w-]*".replace(r"\b", "") for kind, shape in SHAPES if kind != "a private key"),
    r"gl(?:pat-|sa_)[\w-]{20,}",  # GitLab and Grafana
    r"(?:xox[cde]|xwfp)-[\w%-]{10,}",  # Slack
    r"(?<=hooks\.slack\.com/)(?:services|workflows|triggers)/[\w/+]{20,}",
    r"ATCTT3[\w=+/-]{20,}",  # Bitbucket
    rf"{START}AIza[\w-]{{35}}",  # Google
    rf"{START}sk-(?:(?:proj|svcacct|admin)-(?=[a-z_-]{{0,99}}[A-Z0-9])[\w-]{{20,}}|[A-Za-z0-9]{{20}}T3BlbkFJ[A-Za-z0-9]{{20}})",  # OpenAI
    rf"{START}(?:[rs]k_(?:live|test)|whsec)_(?=[A-Za-z]{{0,99}}\d)[A-Za-z0-9+/=]{{16,}}",  # Stripe
    r"npm_[A-Za-z0-9]{36}",
    r"pypi-[\w-]{85,}",
]))
# These two match the start alone as well, and the code then decides, as a pattern that retries from each start takes minutes on a long line.
JWT = re.compile(r"eyJ[\w-]{15,}+(\.[\w-]{10,}+\.[\w-]++)?")
KEY = re.compile(rf"{HEADER}((?:[^-]|-(?!----))*+)({HEADER.replace('BEGIN', 'END')})?")
KEY_LINE = re.compile(r"(?=[a-z0-9+/]{0,47}[A-Z])(?=[A-Z0-9+/]{0,47}[a-z])(?=[A-Za-z+/]{0,47}\d)[A-Za-z0-9+/]{48}")  # and not a hash or a path
BEARER = re.compile(r"(?i)(bearer\s+)([\w.~+/=-]{16,}+)")
URL_PASSWORD = re.compile(r"(://[^\s:/@\"'<>]{0,64}:)(?!\d{1,5}[?#,;])[^\s/@\"'<>${}]{1,256}(?=@(?!sha\d+:))")
LONGEST_KEY = 16_000
NOT_SECRET = re.compile(r"(?i)[_-](?:id|hash)[\"'\]]*\s*[:=]")  # the name of an id or a hash
UUID = re.compile(r"(?i)[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
NAMED = re.compile(r"(?i)token|secret|passw|api[_-]?key")


def _value(found: re.Match[str]) -> str:
    name, value = found[0][: found.start(2) - found.start()], found[2]
    return name + HIDDEN if is_value(*found.groups()) and not NOT_SECRET.search(name) and not UUID.fullmatch(value) else found[0]


def _key(found: re.Match[str]) -> str:
    """A key goes from its header to its footer. With no footer in reach, a set length goes where a line of a key follows the header."""
    body = found[1]
    if found[2] and len(body) <= LONGEST_KEY:
        return HIDDEN if KEY_LINE.search(body) else found[0]
    return HIDDEN + body[LONGEST_KEY:] + (found[2] or "") if KEY_LINE.search(body[:300]) else found[0]


def hide(text: str) -> str:
    text = KEY.sub(_key, SECRET.sub(HIDDEN, text))
    text = JWT.sub(lambda found: HIDDEN if found[1] else found[0], text)
    text = BEARER.sub(lambda found: found[1] + HIDDEN if is_value("", found[2]) else found[0], text)
    text = URL_PASSWORD.sub(rf"\1{HIDDEN}", text)
    return "\n".join(ASSIGNED.sub(_value, line) if NAMED.search(line) else line for line in text.split("\n"))


def clean(value: Any) -> Any:
    if isinstance(value, str):
        return hide(value)
    if isinstance(value, list):
        return [clean(one) for one in value]
    if isinstance(value, dict):
        return {key: clean(one) for key, one in value.items()}
    return value


def main() -> int:
    """Any exit but 0 goes in the transcript, where `consult` finds it. The error text stays out, as it can quote the output."""
    try:
        said = json.load(sys.stdin.buffer)
        if said["hook_event_name"] == "PostToolUseFailure":
            if clean(said.get("error")) != said.get("error"):
                print(FAILED_CALL, file=sys.stderr)
                return 1
        elif (after := clean(before := said.get("tool_response"))) != before:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedToolOutput": after}}))
    except Exception as failed:
        print(f"workshop hide-tokens broke: {type(failed).__name__}", file=sys.stderr)
        return 1
    return 0


def doctor(cfg: dict[str, Any]) -> list[Any]:
    """Warns, and never fails, where the settings an agent loads hold another hook after a tool call. It names files alone, as a command can hold a secret."""
    from ..doctor import Result, _commands
    from ..tools import LOCAL_SETTINGS, SHARED_SETTINGS
    from ..transcripts import claude_config, fields

    repos = [Path(repo["path"]).expanduser() for repo in cfg["repos"].values() if "path" in repo]
    others = []
    for path in dict.fromkeys([MANAGED, claude_config() / "settings.json", *(repo / name for repo in repos for name in (SHARED_SETTINGS, LOCAL_SETTINGS))]):
        try:
            groups = fields(fields(json.loads(path.read_text(encoding="utf-8"))).get("hooks")).get("PostToolUse")
        except (OSError, ValueError):
            continue
        if isinstance(groups, list) and any(hook and _commands(hook) != [HOOK] for group in groups for hook in fields(group).get("hooks") or []):
            others.append(str(path))
    if not others:
        return []
    note = f"warning: {', '.join(others)} holds another PostToolUse hook. Check whether it returns updatedToolOutput. If it does and ends after workshop's, Claude reads its version, so a token that workshop hid can come back"
    return [Result("hooks after a tool call", True, note=note)]


def _unhidden(line: bytes) -> str:
    """Why this line of a transcript says an output went through unhidden, or nothing."""
    try:
        note = json.loads(line)["attachment"]
        kind = note["type"]
    except (ValueError, KeyError, TypeError):
        return ""
    if kind == "hook_non_blocking_error" and note.get("command") == HOOK:
        return "failed call" if FAILED_CALL in str(note.get("stderr")) else "broke"
    return "stopped" if kind == "hook_cancelled" and note.get("hookEvent") == "PostToolUse" else ""


def consult(engine: Any, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """Reads what each run's transcripts gained since the last tick, subagents' too."""
    from ..transcripts import transcripts  # here, as hide_tokens.md says the hook must load fast

    before, read, found = engine.store.read(SEEN), {}, []
    for run in engine.store.all():
        for path in sorted(transcripts(Path(run.worktree)).glob("**/*.jsonl")) if run.worktree else ():
            at = before.get(str(path), 0)
            if path.stat().st_size > at:
                with path.open("rb") as log:
                    log.seek(at)
                    whole = log.read().rpartition(b"\n")[0]
                at += len(whole) + 1 if whole else 0
                found += [(run.repo, run.key, why) for line in whole.split(b"\n") if b'"hook_' in line and (why := _unhidden(line))]
            read[str(path)] = at
    return {"read": read, "found": list(dict.fromkeys(found))} if read != before else None


def settle(engine: Any, seen: dict[str, Any]) -> None:
    engine.store.write(SEEN, seen["read"])
    for repo, key, why in seen["found"]:
        engine.store.note(repo, key, "output_unhidden", why=why)
    for repo, key in dict.fromkeys((repo, key) for repo, key, _ in seen["found"]):
        why = "; ".join(dict.fromkeys(WHY[why] for *run, why in seen["found"] if run == [repo, key]))
        engine.tools.notify(f"Workshop: {repo}/{key} may have shown a token", f"Output reached the agent unhidden: {why}. If it holds a token, change that token.")


EVENTS = {"output_unhidden": Event("2026-12-22", "What a tool of the agent printed reached it unchecked for tokens, or with one in it.", {"why": Field(f"`failed call` where {FAILED_CALL}, `broke` where {WHY['broke']}, or `stopped` where {WHY['stopped']}", mark=NAME)})}
