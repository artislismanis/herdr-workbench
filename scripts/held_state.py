#!/usr/bin/env python3
"""Rewrites saved workshop state for `held`: one `state` field with a `reason` word and a `detail`.

Run it with no flag to see each change, then with --apply. It backs up each file before it writes it, never writes the config, and a second --apply changes nothing.
"""

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

# The words a stop's text started with before `held`, as engine.py and learn.py wrote them.
ASKED = r"[a-z][a-z0-9-]* asks:"
BUDGET = r"It has spent \$"
STOPPED = (
    ("login", r"login:"),
    ("budget", BUDGET),
    ("watch", r"watch:"),
    ("conflict", r"A conflict needs your call|A merge is still in progress|fix-conflict failed:"),
    ("round cap", r"\S+ still says \S+ after \d+ (rounds|tries)|CI still fails"),
    ("time limit", r"\S+ ran past its time limit"),
    ("command died", r"\S+ process died"),
    ("agent gone", r"Agent \S+ has gone, so"),
    ("quiet", r"Agent \S+ showed nothing new for"),
    ("deadline", r"\S+ passed its deadline of"),
    ("question", ASKED + r"|Agent \S+ is waiting for an answer in its pane|The ticket needs clarifying|The AI review needs your call"),
    ("Copilot", r"Copilot |GitHub didn't request a Copilot review|copilot failed:"),
    ("CI", r"CI hasn't finished|No checks ran|CI needs|ci failed:"),
    ("setup", r"Set git user|no prompt called|\S+ has gone, and \S+ with it|\S+ is checked out in|The worktree (may|still) hold|Putting the change's files back|\S+ is blocked at Claude Code's trust prompt|\S+ has changed since the last review"),
    ("stack", r"The PR for \S+ below it|\S+ has commits of its own on|Moving onto"),
    ("safety", r"\S+ committed what looks like a secret|\S+ adds or changes hooks|The hooks in|\S+ changed (lockfiles|tracked files)|\S+ left processes running|\S+ is read-only but changed|The agreed glossary and ADRs look like"),
    ("commit refused", r"origin/\S+ isn't merged into|Merging the PR's head|Couldn't move|The agreed glossary and ADRs weren't written|The ticket's design has a glossary"),
    ("push refused", r"Someone else pushed|The PR's head is|The PR is \S+, so workshop won't push|The worktree is on"),
    ("report", r"\S+ finished without writing|\S+ gave no valid verdict|\S+ left (hidden tests|a report)|\S+ showed nothing:|\S+ has nothing to check|\S+ needs (branch|a title)|The line `OWNS:|PR \d+ and PR \d+ both own|A HANDOFF line|PR \d+'s size wasn't set|The report's glossary|\S+ is missing, so there is nothing to post|You approved proposal|\S+ has no readable|\S+ says .* with no blocking finding"),
    ("proof", r"The proof's|A hidden test's run|The hidden tests go where|A finding's test run would write"),
    ("step failed", r"\S+ failed\. |The fix after qa failed changed no files|\S+'s fixes failed twice"),
    ("tool error", r"\S+( \S+){0,2} +failed: |GitHub didn't merge |Attaching \S+ to \S+ failed|Publishing to .* failed|The failed checks couldn't be rerun"),
    ("blocked", r"No tests could be written|The app couldn't be run"),
    ("rejected", r"Rejected at "),
    ("nothing to do", r"The agents changed nothing|\S+ has no new commits|This run works on a PR that exists|\S+ hasn't stopped"),
)
CHANGED = "changed files, which would land in the PR"
REVIEW_CALL = "The AI review needs your call"
WAITING = "is waiting for an answer in its pane"
REFUSED = "The settings refused the agent"
# The stops only a person could clear, which the lead agent left alone.
PERSON = ("Rejected at", "trust prompt", WAITING, "someone else has pushed", "into the fix failed", "is checked out in", "changed tracked files", "still says", "failed twice on one premise", "CI still fails", "Copilot left", "Copilot threads still open", "couldn't move onto the PR below", "hit a conflict again", "nothing to sit on", "A conflict needs your call", REVIEW_CALL, "isn't merged into this branch", "watch: three pushes", "which run outside the deny list", "looks like a secret", "preflight failed", "preflight didn't finish", "preflight process died", CHANGED)
WHOLE = {"login": "login", "budget": "budget", "watch": "watch", "round cap": "rounds", "agent gone": "gone", "quiet": "quiet", "deadline": "deadline", "CI": "ci", "report": "report", "tool error": "tool", "blocked": "blocked", "rejected": "rejected", "nothing to do": "nothing"}
SPLIT = {"commit refused": ("unmerged", "commit"), "conflict": ("conflict", "conflict-tool"), "push refused": ("pushed", "push"), "proof": ("proof-changed", "proof"), "Copilot": ("copilot", "copilot-tool"), "time limit": ("time-limit-changed", "time-limit"), "other": ("restack", "other")}
OLD_KEYS = ("status", "parked", "your_turn")


def group(text: str) -> str:
    return next((name for name, words in STOPPED if re.match(words, text)), "other")


def failure_word(text: str) -> str:
    """The word for an old stop that went wrong: one in the group stats counted it under, split as the lead agent treated it."""
    kind, person = group(text), any(word in text for word in PERSON)
    if kind in WHOLE:
        return WHOLE[kind]
    if kind in SPLIT:
        return SPLIT[kind][0 if person else 1]
    if kind == "question":
        return "review-call" if REVIEW_CALL in text else "prompt" if person else "unclear"
    if kind == "setup":
        return "trust" if "trust prompt" in text else "checked-out" if person else "setup"
    if kind == "stack":
        return "stack-gone" if "nothing to sit on" in text else "stack-conflict" if person else "stack"
    if kind == "safety":
        return "secret" if "looks like a secret" in text else "hooks" if "deny list" in text else "tracked" if person else "safety"
    if kind == "step failed":
        return "premise" if "failed twice on one premise" in text else "failed-changed" if person else "failed"
    return "preflight" if "preflight process died" in text else "died-changed" if person else "died"


def planned_word(text: str) -> str:
    """The word for an old stop a person was asked about as planned."""
    if re.match(ASKED, text):
        return "refused" if REFUSED in text else "asks"
    if re.match(BUDGET, text):
        return "budget"
    if text.startswith(("It's in prod, and it has release steps", "The live check passed")):
        return "release"
    if text.startswith("The live check"):
        return "live"
    if re.match(r"The \S+ fix (is ready|changes check config)", text):
        return "ready"
    if text.startswith("What: "):
        return "merge"
    return "gate"


def run_state(run: dict[str, Any]) -> tuple[str, str, str]:
    """The new state, reason and detail of an old run file."""
    status, text = run.get("status", "running"), run.get("reason", "")
    if status == "parked":
        return "held", failure_word(text), text
    if status == "waiting":
        return "held", planned_word(text), text
    if status == "done":
        return "done", "", text
    steps, at = run.get("pipeline", {}).get("steps", []), run.get("step", 0)
    step = steps[at] if at < len(steps) else {}
    if run.get("your_turn"):
        return "held", "queued" if step.get("queues") else "talk", f"Your turn on {step.get('id', '')}."
    if run.get("held"):
        return "working", "limit", run["held"]
    if run.get("wake_at"):
        return "working", "later", f"Runs again from {time.strftime('%a %H:%M', time.localtime(run['wake_at']))}."
    return "working", "", ""


def new_run(run: dict[str, Any]) -> dict[str, Any]:
    if "state" in run and not any(key in run for key in ("status", "your_turn", "held")):
        return run
    state, reason, detail = run_state(run)
    found = {key: value for key, value in run.items() if key not in ("status", "your_turn", "held", "reason")}
    found = {"state": state, "reason": reason, "detail": detail, **found}
    for step in found.get("pipeline", {}).get("steps", []):
        for rule in step.get("then", {}).values():
            if "park" in rule and "reason" not in rule:
                rule["reason"] = failure_word(rule["park"])
    return found


def new_event(line: dict[str, Any]) -> dict[str, Any]:
    kind, text = line.get("type"), line.get("reason", "")
    if kind == "parked":
        word = failure_word(text)
    elif kind == "waiting":
        word = planned_word(text)
    elif kind == "held" and "detail" not in line:
        word = "limit"
    elif kind == "unparked":
        return {**line, "type": "unheld"}
    else:
        return line
    return {**{key: value for key, value in line.items() if key != "reason"}, "type": "held", "reason": word, "detail": text}


def new_change(change: str, runs: list[dict[str, Any]], key: str) -> str:
    """A snooze until it changes, as `state|step|reason|detail`, after a PR's state and head where it has them."""
    parts = change.split("|")
    at = 0 if parts[0] in ("running", "waiting", "parked", "done") else 2 if len(parts) > 2 and parts[2] in ("running", "waiting", "parked", "done") else -1
    if at < 0 or len(parts) < at + 3:
        return change
    status, step, text = parts[at], parts[at + 1], "|".join(parts[at + 2:])
    mine = [r for r in runs if (f"{r.get('repo')}/{r.get('key')}" == key or r.get("pr") == key) and step == current(r)]
    if status == "running" and len(mine) == 1:
        state, reason, detail = run_state(mine[0])
    elif status == "running":
        state, reason, detail = "working", "", ""
    else:
        state, reason, detail = run_state({"status": status, "reason": text})
    return "|".join([*parts[:at], state, step, reason, detail])


def current(run: dict[str, Any]) -> str:
    steps, at = run.get("pipeline", {}).get("steps", []), run.get("step", 0)
    return steps[at].get("id", "") if at < len(steps) else ""


def new_where(text: str, state: tuple[str, str, str]) -> str:
    held = f", held, {state[1]}."
    text = text.replace("parks the run", "holds the run")
    text = re.sub(r"^(Now: `[^`]*`), (parked|waiting for a person)\.$", lambda m: m[1] + held, text, flags=re.MULTILINE)
    return re.sub(r"^(Now: `[^`]*`), waiting to run again later\.$", r"\1, working, and it runs again later.", text, flags=re.MULTILINE)


def holds_old(value: Any) -> bool:
    if isinstance(value, dict):
        return any(key in OLD_KEYS or holds_old(item) for key, item in value.items())
    if isinstance(value, list):
        return any(holds_old(item) for item in value)
    return value in OLD_KEYS


def leftovers(root: Path, done: set[Path]) -> tuple[list[Path], list[Path]]:
    """The other state files that hold an old key or value, then those it can't read."""
    found, unread = [], []
    for path in sorted(root.rglob("*")):
        if path in done or not path.is_file() or path.suffix not in (".json", ".jsonl") or any(part.name.startswith("held-backup-") for part in path.parents):
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines() if path.suffix == ".jsonl" else [path.read_text(encoding="utf-8")]
            if any(holds_old(json.loads(line)) for line in lines if line.strip()):
                found.append(path)
        except (OSError, ValueError):
            unread.append(path)
    return found, unread


def main(argv: list[str]) -> int:
    apply = "--apply" in argv
    root = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")).expanduser() / "workshop"
    if not root.is_dir():
        print(f"No workshop state at {root}, so nothing to change.")
        return 0
    backups = root / f"held-backup-{time.strftime('%Y%m%d-%H%M%S')}"
    writes: dict[Path, str] = {}
    run_files = sorted((root / "runs").glob("*.json"))
    runs = [json.loads(path.read_text(encoding="utf-8")) for path in run_files]
    for path, run in zip(run_files, runs):
        new = new_run(json.loads(json.dumps(run)))
        if new != run:
            writes[path] = json.dumps(new, indent=2)
            print(f"{path.relative_to(root)}: status {run.get('status', 'running')} becomes state {new['state']}" + (f", reason {new['reason']}" if new["reason"] else ""))
        where = root / "runs" / path.stem / "where.md"
        if where.exists():
            text = where.read_text(encoding="utf-8")
            if (changed := new_where(text, (new["state"], new["reason"], new["detail"]))) != text:
                writes[where] = changed
                print(f"{where.relative_to(root)}: says the run is {new['state']}")
    events = root / "events.jsonl"
    if events.exists():
        lines = events.read_text(encoding="utf-8").splitlines()
        kept, changed = [], 0
        for line in lines:
            try:
                old = json.loads(line)
            except ValueError:
                kept.append(line)
                continue
            new = new_event(old)
            changed += new != old
            kept.append(json.dumps(new) if new != old else line)
        if changed:
            writes[events] = "\n".join(kept) + "\n"
            print(f"events.jsonl: {changed} of {len(lines)} lines become held or unheld")
    snoozed = root / "snoozed.json"
    if snoozed.exists():
        found = json.loads(snoozed.read_text(encoding="utf-8"))
        new = {key: {**entry, "change": new_change(entry["change"], runs, key)} if entry.get("change") else entry for key, entry in found.items()}
        if new != found:
            writes[snoozed] = json.dumps(new, indent=2)
            print(f"snoozed.json: {sum(new[k] != found[k] for k in found)} snoozes take state, step, reason and detail")
    old, unread = leftovers(root, set(writes))
    for path in old:
        print(f"Look at {path.relative_to(root)}: it holds status, parked or your_turn, which workshop no longer reads.")
    for path in unread:
        print(f"Look at {path.relative_to(root)}: this script can't read it, so it may hold an old key.")
    print("Config: nothing to change in ~/.config/workshop.")
    if not writes:
        print("Nothing to rewrite.")
        return 0
    if not apply:
        print(f"{len(writes)} files would change. Run again with --apply to write them, after a backup to {backups.name}.")
        return 0
    for path in writes:
        copy = backups / path.relative_to(root)
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, copy)
    for path, text in writes.items():
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.touch()
        shutil.copymode(path, tmp)
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    print(f"Rewrote {len(writes)} files. The old ones are in {backups}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
