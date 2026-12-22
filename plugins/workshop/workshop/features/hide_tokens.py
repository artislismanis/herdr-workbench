"""The hook that hides tokens in what an agent's tools print, and the note on a run where one got through. See hide_tokens.md."""

import json
import re
import sys
from pathlib import Path
from typing import Any

from ..events import Event, Field
from ..leaks import ASSIGNED, HIDE_HOOK as HOOK, SHAPES, is_value

HIDDEN = "<hidden secret>"
FAILED_CALL = "a failed call printed what looks like a token, and a hook can't change that output"
SEEN = "hide-tokens.json"  # how far each transcript was read
WHY = {"failed call": FAILED_CALL, "broke": "the hook that hides tokens broke", "stopped": "a hook after a tool call was stopped before it ended"}

HEADER = dict(SHAPES)["a private key"].pattern
# Looser than the commit scan: no word boundary, and the whole of the token.
SECRET = re.compile("|".join([
    *(rf"(?:{shape.pattern})[\w-]*".replace(r"\b", "") for kind, shape in SHAPES if kind != "a private key"),
    rf"(?s:{HEADER}(?=.{{0,400}}?[A-Za-z0-9+/]{{60}}).*?(?:{HEADER.replace('BEGIN', 'END')}|\Z))",
    r"eyJ[\w-]{15,4000}\.[\w-]{10,}\.[\w-]+",  # a JWT
    r"gl(?:pat-|sa_)[\w-]{20,}",  # GitLab and Grafana
]))
NAMED = re.compile(r"(?i)token|secret|passw|api[_-]?key")


def _value(found: re.Match[str]) -> str:
    return found[0][: -len(found[2])] + HIDDEN if is_value(found[1], found[2]) else found[0]


def hide(text: str) -> str:
    text = SECRET.sub(HIDDEN, text)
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


EVENTS = {"output_unhidden": Event("2026-12-22", "What a tool of the agent printed reached it unchecked for tokens, or with one in it.", {"why": Field(f"`failed call` where {FAILED_CALL}, `broke` where {WHY['broke']}, or `stopped` where {WHY['stopped']}")})}
