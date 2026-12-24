"""The learn sweep's side of things: what failed lately, gathered into its folder, as its agent can't read other runs' folders. Imports only leaks, pipeline, review, shell and store, as lead imports the engine and the engine imports this."""

import json
import re
import shutil
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any, NamedTuple

from . import leaks
from .pipeline import prompt_dirs, prompt_source, workflow_files
from .review import finding_blocks, findings, load_notes, verdicts
from .shell import ToolError, passes
from .store import Run, Store, stamp

DECISIONS = "## Standing decisions"
WINDOW = 90 * 86400  # how far back a finding still counts with a newer one
DIGEST, EARLIER, ROUNDS = "rounds.md", "rounds-earlier.md", "rounds.json"
FOLLOWED = {"reverted": "commit", "followed_up": "fix"}  # each event, and its field for what followed
COPIES = "rounds"  # each round's report, whole, in the sweep's folder, which the two digests index
# What a report says when its round didn't simply pass.
FAILING = {"CHANGES_NEEDED", "FAILED", "REQUEST_CHANGES", "COMMENTS", "FIXED", "RERUN", "NEEDS_YOU", "REPLIED", "REWORK"}
QA_TAIL = 3_000  # where a failed qa's key is read, from the end of its output, not what the sweep sees
SAID = ("## On the PR", "## Thread on")  # the headings of what people said, in a reply's brief
# Where a repo's rules live, besides the standing decisions, so one that nothing matches can be deleted.
RULE_FILES = ("AGENTS.md", "CLAUDE.md", "REVIEW.md", ".workshop/standards.md", ".workshop/prompts/*.md", ".claude/skills/verify/SKILL.md")
GUARDS = ("lint", "test", "qa", "standard", "prompt")  # cheapest that enforces first
COUNTED = ("blocking", "needs you")  # the findings that send work back
# A `path:line` in prose. It can't start after a slash, so a URL or a path outside the worktree is no match.
SITE = re.compile(r"(?<![\w./@+-])((?:[\w.@+\[\]-]+/)*[\w.@+\[\]-]*\.[A-Za-z]\w*|(?:[\w.@+\[\]-]+/)+[\w.@+\[\]-]+):\d+")
ASKED = r"[a-z][a-z0-9-]* asks:"  # a waiting run that asked something, not one at a gate
BUDGET = r"It has spent \$"  # a waiting run that stopped for its budget
# Why a run stopped, read from engine.py's own words so older events group too. Each matches only where the reason starts,
# as the rest can quote an agent, a person, a screen or a tool. The first that matches wins.
STOPPED = (
    ("login", r"login:"),
    ("budget", BUDGET),
    ("watch", r"watch:"),
    ("conflict", r"A conflict needs your call|A merge is still in progress|fix-conflict failed:"),
    ("round cap", r"\S+ still says \S+ after \d+ (rounds|tries)|CI still fails|\S+ sent \d+ bad diffs for"),
    ("time limit", r"\S+ ran past its time limit"),
    ("command died", r"\S+ process died"),
    ("agent gone", r"Agent \S+ has gone, so"),
    ("quiet", r"Agent \S+ showed nothing new for"),
    ("deadline", r"\S+ passed its deadline of"),
    ("question", ASKED + r"|Agent \S+ is waiting for an answer in its pane|The ticket needs clarifying|The AI review needs your call"),
    ("Copilot", r"Copilot |GitHub didn't request a Copilot review|copilot failed:"),
    ("CI", r"CI hasn't finished|No checks ran|CI needs|ci failed:"),
    ("setup", r"Set git user|no prompt called|\S+ has gone, and \S+ with it|\S+ is checked out in|The worktree (may|still) hold|Putting the change's files back|The diff you said yes to may be only partly applied|\S+ is blocked at Claude Code's trust prompt|\S+ has changed since the last review|\S+ holds no work, and workshop can't"),
    ("stack", r"The PR for \S+ below it|\S+ has commits of its own on|Moving onto"),
    ("safety", r"\S+ (went against|ended, but) the diff rules|\S+ committed what looks like a secret|\S+ adds or changes hooks|The hooks in|\S+ changed (lockfiles|tracked files)|\S+ left processes running|\S+ is read-only but changed|The agreed glossary and ADRs look like|The clone at .+ has a (tag|local branch) named"),
    ("commit refused", r"origin/\S+ isn't merged into|Merging the PR's head|Couldn't move|The agreed glossary and ADRs weren't written|The ticket's design has a glossary"),
    ("push refused", r"Someone else pushed|The PR's head is|The PR is \S+, so workshop won't push|The worktree is on|The fixes in|GitHub has"),
    ("report", r"\S+ finished without writing|\S+ gave no valid verdict|\S+ left (hidden tests|a report)|\S+ showed nothing:|\S+ has nothing to check|\S+ needs (branch|a title)|The line `OWNS:|PR \d+ and PR \d+ both own|A HANDOFF line|PR \d+'s size wasn't set|The report's glossary|\S+ is missing, so there is nothing to post|You approved proposal|\S+ has no readable|\S+ says .* with no blocking finding|This TOPIC line in|\S+ lists no sub-topics"),
    ("proof", r"The proof's|A hidden test's run|The hidden tests go where|A finding's test run would write"),
    ("step failed", r"\S+ failed\. |The fix after qa failed changed no files|\S+'s fixes failed twice"),
    ("tool error", r"\S+( \S+){0,2} +failed: |GitHub didn't merge |Attaching \S+ to \S+ failed|Publishing to .* failed|The failed checks couldn't be rerun"),
    ("blocked", r"No tests could be written|The app couldn't be run"),
    ("rejected", r"Rejected at "),
    ("your note", r"You stopped it at \S+ with a note|Done line \d+ is saved, but"),
    ("nothing to do", r"The agents changed nothing|\S+ has no new commits|This run works on a PR that exists|\S+ hasn't stopped"),
)


def _kind(reason: str) -> str:
    return next((kind for kind, words in STOPPED if re.match(words, reason)), "other")


def _section(text: str) -> tuple[str, str, str, str]:
    """A workflow.md around its standing decisions: what's before the heading, the heading or nothing, the decisions, and from the next heading on."""
    head, mark, rest = text.partition(DECISIONS)
    body, *after = re.split(r"^(?=##? )", rest, maxsplit=1, flags=re.MULTILINE)
    return head, mark, body, "".join(after)


def decisions(path: Path | None) -> str:
    return "" if path is None else _section(path.read_text(encoding="utf-8"))[2].strip()


def bare(line: str) -> str:
    """A decision without its bullet, so one reads the same as an agent gives it and as the file holds it."""
    return re.sub(r"^[-*](\s+|$)", "", line.strip())


def _items(lines: list[str]) -> Iterator[tuple[range, str]]:
    """Each decision's places among the section's lines, and what it says: a bullet, or a line that isn't indented, with the lines indented under it."""
    indents = [len(one) - len(one.lstrip()) if one.strip() else None for one in lines]
    for start, indent in enumerate(indents):
        if indent is None or (indent and bare(lines[start]) == lines[start].strip()):
            continue
        end = start + 1
        for place in range(end, len(lines)):
            if (under := indents[place]) is None:
                continue
            if under <= indent:
                break
            end = place + 1
        yield range(start, end), bare(" ".join(one.strip() for one in lines[start:end] if one.strip()))


def standing(files: list[Path]) -> str:
    """The standing decisions of every file, in order."""
    return "\n".join(text for file in files if (text := decisions(file)))


def stands(workflows: list[Path], line: str) -> bool:
    """Whether the line is already one of the standing decisions in any of the files, a wrapped one read as one line."""
    return bare(line) in [said for _, said in _items(standing([w for w in workflows if w.is_file()]).splitlines())]


def shared_workflow(repo: Path, name: str) -> Path:
    """The workflow.md every repo without its own reads."""
    return dict(prompt_dirs(repo, name))["yours"].parent / "workflow.md"


def into(workflow: Path, shared: Path) -> str:
    """The file a standing decision goes into, which your yes covers."""
    return f"{workflow}{', which every repo reads' if workflow == shared else ''}"


def masked(text: str) -> str:
    """What may be shown of a text that could hold a secret."""
    return f"(not shown, as it looks to hold {kind})" if (kind := leaks.kind_of(text)) else text


def add_decision(workflow: Path, line: str) -> None:
    if kind := leaks.kind_of(line):  # the file may be one every repo reads
        raise leaks.SecretRefused(leaks.refusal(kind))
    head, mark, body, after = _section(workflow.read_text(encoding="utf-8"))
    if not mark:
        head, mark = head.rstrip() + "\n\n", DECISIONS
    gap = "\n" if after else ""
    workflow.write_text(f"{head}{mark}{body.rstrip()}\n- {line}\n{gap}{after}", encoding="utf-8")


def remove_decision(workflow: Path, line: str) -> bool:
    """Takes it out of the standing decisions, and nowhere else in the file. False where it isn't one of them, and a wrapped one counts only whole, so nothing goes that you weren't shown."""
    head, mark, body, after = _section(workflow.read_text(encoding="utf-8"))
    lines = body.splitlines(keepends=True)
    gone = {place for places, said in _items(lines) if said == bare(line) for place in places}
    kept = [one for place, one in enumerate(lines) if place not in gone]
    if not mark or not gone:
        return False
    workflow.write_text("".join([head, mark, *kept, after]), encoding="utf-8")
    return True


def _day(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%d")


def _since(history: list[dict[str, Any]], run: Run) -> float:
    """When the last sweep of this kind that finished began, or 0. A dropped one moves nothing, so it loses nothing."""
    claimed: dict[str, str] = {}
    last = ""
    for event in history:
        if event["repo"] != run.repo or not re.fullmatch(rf"sweep-{re.escape(run.sweeping)}-\d+", event["key"]):
            continue
        if event["type"] == "claimed":
            claimed[event["key"]] = event["at"]
        elif event["type"] == "swept" and event["key"] in claimed:
            last = max(last, claimed[event["key"]])
    return stamp(last) if last else 0.0


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").strip()


def _unsaid(text: str, said: Counter[str]) -> str:
    """The part of a reply's brief that the earlier ones didn't have, as each is fetched whole. Counted by paragraph, so the same words said again are new. Adds it to what's been said."""
    here: Counter[str] = Counter()
    heading, fresh = "", []
    for part in re.split(r"\n{2,}", text.strip()):
        if part.startswith(SAID):  # it changes as a thread grows, so it only comes with something new under it
            heading = part
            continue
        here[part] += 1
        if here[part] > said[part]:
            fresh += [heading, part] if heading else [part]
            heading = ""
    said |= here
    return "\n\n".join(fresh)


class Round(NamedTuple):
    name: str
    at: float
    text: str  # what keys are read from, and for a round with no file or only part of one, what the sweep gets
    failed: bool  # rather than a comment
    source: Path | None = None  # the file it's from, and none for what only the log has
    part: bool = False  # only what's new in a reply's brief


def _rounds(folder: Path, run: Run, events: list[dict[str, Any]]) -> Iterator[Round]:
    """A run's rounds worth learning from."""
    reports = {path: _read(path) for path in sorted(folder.glob("*.md")) if not path.name.startswith("prompt-") and "pr-body" not in path.name}
    said: Counter[str] = Counter()
    for path, text in sorted(reports.items(), key=lambda one: one[0].stat().st_mtime):  # oldest first, and by name brief-10 would come before brief-2
        found = verdicts(text)
        comments = path.name.startswith("context") or (run.replying and path.name.startswith("brief"))
        mine = path.name.startswith(("feedback", "rework-plan"))
        # A review's COMMENT is a finding only once it's yours to have posted, which the caller sees to.
        failed = bool(found) and found[-1] in FAILING | ({"COMMENT"} if run.reviewing else set())
        if comments or mine or failed:
            part = comments and path.name.startswith("brief")
            if part:
                # It opens with your own description, which isn't what people said, and alone there's nothing to learn from.
                start = min((at for mark in SAID if (at := text.find(f"\n{mark}")) >= 0), default=-1)
                if start < 0 or not (text := _unsaid(text[start:], said)):
                    continue
            yield Round(path.name, path.stat().st_mtime, text, not comments, path, part)
    # qa writes no verdict, and its exit file holds only the last one, so the log says which outputs failed.
    outputs = sorted(((path.stat().st_mtime, path) for path in folder.glob("qa*.md")), reverse=True)
    for event in events:
        if event["type"] == "step" and event.get("step") == "qa" and event.get("verdict") == "FAILED":
            if found_at := next(((at, path) for at, path in outputs if at <= stamp(event["at"]) + 1), None):
                yield Round(f"{found_at[1].name}, qa failed", found_at[0], _read(found_at[1])[-QA_TAIL:], True, found_at[1])
        elif event["type"] in ("rejected", "passed"):
            what = "you rejected it" if event["type"] == "rejected" else f"you passed the stopped {event['step']} step"
            yield Round(what, stamp(event["at"]), event["note"] or "No note.", True)


def _of_run(store: Store, run: Run, events: list[dict[str, Any]], floor: float) -> list[Round]:
    folder = store.files(run)
    found = list(_rounds(folder, run, events))
    if run.reviewing:  # an unposted review is a draft you may disagree with
        posted = _posted(events)
        found = [one for one in found if one.at <= posted]
    # A stop is nobody's draft. One that matches no pattern would pool unrelated stops under one key.
    found += [Round(f"stopped, {kind}", stamp(e["at"]), e["reason"], False) for e in events if e["type"] == "parked" and (kind := _kind(e["reason"])) != "other"]
    kept = {(one.name, one.at): one for one in found if one.at >= floor}  # two qa failures can name one output
    if any(one.failed for one in kept.values()):
        for path in folder.glob("implement*.md"):
            if (at := path.stat().st_mtime) >= floor:
                kept[path.name, at] = Round(path.name, at, _read(path), False, path)
    return sorted(kept.values(), key=lambda one: one.at)


def _posted(events: list[dict[str, Any]]) -> float:
    """When a review last went to its PR, or before anything. From the log, as a re-review starts the run's record afresh."""
    return max((stamp(e["at"]) + 1 for e in events if e["type"] == "posted"), default=float("-inf"))


def _key(*parts: str) -> str:
    """One string for one thing, every sweep. A long part keeps its end, where a path differs."""
    return ":".join(re.sub(r"[^a-z0-9._-]", "-", part.lower().replace("/", "."))[-40:] for part in parts)


def _file(text: str, run: Run, location: str = "") -> str:
    """The file a finding or a failure names, from its heading's location first. Empty where it names none."""
    if run.worktree:
        text, location = text.replace(f"{run.worktree}/", ""), location.replace(f"{run.worktree}/", "")
    given = re.match(r"[\s`]*([^\s:,`/][^\s:,`]*):\d", location)
    found = given or SITE.search(text)
    if not found:
        return ""
    name = found[1].removeprefix("./")
    return name if "]" in name else name.lstrip("[")


def _keys(folder: Path, run: Run, events: list[dict[str, Any]], rounds: list[Round], floor: float) -> dict[str, float]:
    """What a run's rounds count toward, and when each last did. A fix round adds none of its own, as the finding or failure that sent it back is already here."""
    keys: dict[str, float] = {}
    kinds: dict[str, float] = {}
    named: dict[str, list[tuple[str, float]]] = defaultdict(list)
    reviewed = 0.0  # when the latest review's report was written

    def count(at: float, *parts: str) -> None:
        key = _key(*parts)
        keys[key] = max(at, keys.get(key, at))

    for name, at, text, *_ in rounds:
        if name.startswith("stopped, "):
            count(at, "stop", name.removeprefix("stopped, "))
        elif name.endswith(", qa failed"):
            if file := _file(text, run):
                count(at, "qa", file)
        elif name.endswith(".md") and not name.startswith(("context", "brief", "feedback", "rework-plan", "implement")):
            reviewed = max(at, reviewed)
            report = _read(folder / name)
            blocks = finding_blocks(report)
            for finding in findings(report) or []:
                if (kind := finding["kind"]) in COUNTED:
                    kinds[kind] = max(at, kinds.get(kind, at))
                    if file := _file(blocks[finding["id"]], run, finding["location"]):
                        named[kind].append((file, at))
    until = _posted(events) if run.reviewing else float("inf")
    notes = [note for path in folder.glob("notes*.json") if floor <= path.stat().st_mtime <= until for note in load_notes(path)]
    if run.reviewing and reviewed:  # a review of someone's PR lists its findings only in its notes
        for kind in COUNTED:
            if any(str(note["note"]).lower().startswith(f"{kind}:") for note in notes):
                kinds.setdefault(kind, reviewed)
    for kind, last in kinds.items():
        noted = [(_file("", run, f"{note['file']}:{note['line']}"), last) for note in notes if str(note["note"]).lower().startswith(f"{kind}:")]
        for file, at in [one for one in noted if one[0]] or named[kind]:
            count(at, "review", kind, file)
    return keys


def _escaped(history: list[dict[str, Any]], repo: str, floor: float) -> list[tuple[dict[str, Any], str]]:
    """Each logged revert and follow-up with what followed the PR, once, however many runs logged it."""
    found = {}
    for event in history:
        if event["repo"] == repo and event["type"] in FOLLOWED and stamp(event["at"]) >= floor:
            by = event[FOLLOWED[event["type"]]]
            found[event["type"], event["pr"], by] = (event, by)
    return list(found.values())


def _escape(event: dict[str, Any], by: str, read: Callable[[str, str], tuple[Any, ...]]) -> tuple[Round, list[str], str, str]:
    """A revert or follow-up as a round, with the files it changed, why it couldn't be read or nothing, and the PR that made the change."""
    what = f"reverted by commit {by}" if event["type"] == "reverted" else f"followed by the fix {by}"
    reason, files, change, failed = "", [], [], ""
    try:
        reason, files, *change = read(event["type"], by)
    except (ToolError, OSError, ValueError, KeyError) as error:
        if passes(error):  # or the sweep ends as swept, and these never count as new again
            raise
        failed = f"{by} couldn't be read, so it counts toward no key: {error}"
    told = failed or f"Reason given: {reason or 'none'}\n\nFiles it changed: {', '.join(files) or 'none'}"
    return Round(event["type"].replace("_", " "), stamp(event["at"]), f"{event['pr']} was {what}.\n\n{told}", True), files, failed, next(iter(change), "") or by


def ledger(history: list[dict[str, Any]], repo: str, own: str = "") -> dict[str, dict[str, Any]]:
    """Each correction's latest record, with `landed` or `released` read from what became of its ticket. A sweep that ends releases what it left unanswered, and `own` leaves out what the asking sweep proposed."""
    records: dict[str, list[dict[str, Any]]] = defaultdict(list)
    landed, merged = set(), set()
    ended: dict[str, str] = {}  # the tickets that can no longer land their guard, and since when
    for event in history:
        if event["repo"] != repo:
            continue
        kind, key = event["type"], event["key"]
        if kind == "correction" and event["state"] == "released":  # about the ticket, so the key's latest record stays its approval
            ended[event["ticket"]] = event["at"]
        elif kind == "correction" and not (key == own and event["state"] == "proposed"):
            records[event["correction"]].append(event)
            if event["state"] == "approved":
                ended.pop(event.get("ticket"), None)
        elif kind in ("dropped", "swept"):
            for found in records.values():
                found[:] = [one for one in found if (one["key"], one["state"]) != (key, "proposed")]
            if kind == "dropped":
                ended[key] = event["at"]
        elif kind == "claimed":  # a restart is building the guard again
            ended.pop(key, None)
        elif kind == "merged":
            merged.add(key)
        elif kind == "landed" and event["state"] == "merged":
            landed.add(key)
        elif kind == "landed" and event["state"] == "closed":
            ended[key] = event["at"]
    latest = {}
    for correction, found in records.items():
        if not found:
            continue
        one = found[-1]
        if one["state"] == "approved":
            ticket = one.get("ticket")
            if ticket in landed:
                one = {**one, "state": "landed"}
            elif ticket in ended and ticket not in merged:  # once merged, only the checks after it can stop
                one = {**one, "state": "released", "at": ended[ticket]}
        latest[correction] = one
    return latest


def _same(key: str, other: str, corrections: dict[str, Any]) -> bool:
    """Whether two files' keys are one guard: the PRs of one hold those of the other, with fewer than two more."""
    if not (key.startswith("escape:") and other.startswith("escape:")):
        return False
    one, two = corrections[key]["prs"].keys(), corrections[other]["prs"].keys()
    return (one <= two or one >= two) and abs(len(one) - len(two)) < 2


def covered(key: str, corrections: dict[str, Any], records: dict[str, Any]) -> list[str]:
    """The keys one question is about, the asked one first. Stored as it's asked, as their PRs grow apart later."""
    return [key, *(other for other in corrections if other != key and _same(key, other, corrections) and not _answered(corrections[other], records.get(other)))]


def _answered(correction: dict[str, Any], record: dict[str, Any] | None) -> str:
    """Why this record holds a correction back, or nothing."""
    state = record["state"] if record else ""
    if state == "proposed":
        return "it's already proposed and waiting for you"
    if state == "approved":
        return f"it's approved as {record.get('ticket')}, which hasn't landed"
    if state == "landed":
        return "its guard has landed"
    if state in ("rejected", "released") and sum(at > stamp(record["at"]) for at in correction["prs"].values()) < 2:
        why = "you rejected it" if state == "rejected" else f"its ticket {record.get('ticket')} was closed or dropped"
        return f"{why}, and it hasn't come back on two PRs since"
    return ""


def held(key: str, corrections: dict[str, Any], records: dict[str, Any], index: dict[str, Any]) -> str:
    """Why a key can't be proposed now, or nothing."""
    if why := _answered(corrections[key], records.get(key)):
        return why
    # Or one set of old rounds would be proposed every sweep for 90 days.
    return "" if any(index[run]["new"] for run in corrections[key]["runs"]) else "nothing behind it is new since the last sweep"


def _corrected(seen: dict[str, dict[str, float]], index: dict[str, Any], records: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The keys that show on two PRs or more, as a finding on one PR isn't a rule yet."""
    corrections = {}
    for key in sorted({key for keys in seen.values() for key in keys}):
        runs = [run for run, keys in seen.items() if key in keys]
        prs: dict[str, float] = {}
        for run in runs:
            pr = index[run]["pr"]
            prs[pr] = max(seen[run][key], prs.get(pr, 0))
        if len(prs) > 1:
            corrections[key] = {"prs": prs, "runs": runs, "last_seen": _day(max(prs.values())), "state": records.get(key, {}).get("state", "")}
    return corrections


def _corrections_table(corrections: dict[str, dict[str, Any]], index: dict[str, Any], records: dict[str, dict[str, Any]]) -> str:
    rows = [f"| `{key}` | {len(one['prs'])} | {', '.join(one['runs'])} | {one['last_seen']} | {f'no: {why}' if (why := held(key, corrections, records, index)) else 'yes'} |" for key, one in corrections.items()]
    return _listed("Corrections", ["| Key | PRs | Runs | Last seen | Proposable |", "|---|---|---|---|---|", *rows] if rows else [])


def _counts_as(run: Run, runs: dict[str, Run]) -> str:
    """The PR a run's rounds belong to, so a ticket's prep, build, fixes and replies count once."""
    if run.pr:
        return run.pr
    key = run.key.removeprefix("prep-")
    return runs[key].pr if key in runs and runs[key].pr else key


def _listed(title: str, lines: list[str]) -> str:
    return "\n".join([f"## {title}", "", *(lines or ["None."])])


def _about(store: Store, run: Run, history: list[dict[str, Any]], floor: float) -> str:
    """What's already in place, so nothing is proposed twice."""
    repo = Path(run.repo_path)
    files = workflow_files(repo, run.repo)
    replaced = []
    for name in sorted(file.name for file in resources.files("workshop.prompts").iterdir() if file.name.endswith(".md")):
        if (where := prompt_source(name, repo, run.repo)) != "workshop":
            replaced.append(f"- `{name}`: {where}, `{dict(prompt_dirs(repo, run.repo))[where] / name}`")
    ours = [e for e in history if e["repo"] == run.repo]
    rules = list(dict.fromkeys(f"- {e['rule']}" for e in ours if e["type"] == "lead_answered" and stamp(e["at"]) >= floor))
    filed = [f"- {e['ticket']}" + (f": {e['title']}" if e.get("title") else "") for e in ours if e["type"] == "created" and re.fullmatch(rf"sweep-{re.escape(run.sweeping)}-\d+", e["key"])]
    held = standing(files)
    return "\n\n".join(
        [
            _listed(f"Standing decisions, in {' and '.join(f'`{file}`' for file in files) or 'no workflow.md'}", [held] if held else []),
            _listed("Prompts that are replaced", replaced),
            _listed("Decision lines the lead agent answered from, last 90 days", rules),
            _listed("Tickets earlier learn sweeps filed", filed),
        ]
    )


def _entry(one: Round, copies: Path, clean: Callable[[str, bool], str]) -> str:
    """A round in a digest: a line that links its report, copied whole, as the sweep's agent can't follow a link into another run's folder. What only the log has is written out."""
    theirs = one.name.startswith(("you ", "feedback"))  # only a person writes these
    if one.source is None:
        return f"### {one.name}, {_day(one.at)}\n\n~~~~~~\n{clean(one.text, theirs)}\n~~~~~~"
    copies.mkdir(parents=True, exist_ok=True)
    copy, note = copies / one.source.name, ""
    raw = clean(one.source.read_bytes().decode("utf-8", "surrogateescape"), theirs).encode("utf-8", "surrogateescape")  # in bytes, so line ends stay
    if one.part:
        whole = copies / f"{one.source.stem}.whole.md"
        whole.write_bytes(raw)
        copy.write_text(f"{clean(one.text, theirs)}\n", encoding="utf-8")
        note = f" (only what's new since the earlier briefs of this run; your own description and what was already said are left out; the whole brief: `{whole}`)"
    else:
        copy.write_bytes(raw)
    found = verdicts(_read(one.source))
    verdict = f", {found[-1]}" if found else ""
    return f"- {one.name}, {_day(one.at)}{verdict}, {copy.stat().st_size:,} bytes: `{copy}`{note}"


def gather(store: Store, run: Run, now: float, cleaner: Callable[[Run], Callable[[str, bool], str]], read: Callable[[Path, str, str], tuple[Any, ...]]) -> None:
    """Writes this repo's failed rounds of the last 90 days into the sweep's folder: each report whole, an index of those since the last sweep, one of the rest, and the PR each run counts as."""
    files = store.files(run)
    history = store.history()
    floor = now - WINDOW
    # All read before anything is saved, so a fault that passes leaves the next sweep the same work.
    escapes = [(event, by, *_escape(event, by, lambda kind, by: read(Path(run.repo_path), kind, by))) for event, by in _escaped(history, run.repo, floor)]
    if (files / COPIES).exists():  # from a gather before a restart, whose window was another
        shutil.rmtree(files / COPIES)
    since = max(_since(history, run), floor)
    runs = {found.key: found for found in store.all() if found.repo == run.repo}
    new, earlier, index, seen = {}, {}, {}, {}
    for key, found in sorted(runs.items()):
        if found.sweeping:
            continue
        events = [e for e in history if e["repo"] == run.repo and e["key"] == key]
        rounds = _of_run(store, found, events, floor)
        if not rounds:
            continue
        seen[key] = _keys(store.files(found), found, events, rounds, floor)
        pr = _counts_as(found, runs)
        index[key] = {"pr": pr, "new": any(one.at >= since and not one.name.startswith("implement") for one in rounds)}
        clean = cleaner(found)  # by its own denials, as the agent of the sweep has none of them
        for into, wanted in ((new, True), (earlier, False)):
            if some := [_entry(one, files / COPIES / key, clean) for one in rounds if (one.at >= since) is wanted]:
                into[key] = [f"## Run {key}, counts as PR {pr}", *some]
    counted: set[str] = set()  # one PR that reverts or fixes is one fault, however it was logged
    for event, by, one, changed, failed, change in escapes:
        key, pr = event["key"], event["pr"]
        # A restarted ticket has two PRs, and each escape counts under its own.
        name = key if index.get(key, {}).get("pr", pr) == pr else f"{key}-pr-{pr.rsplit('/', 1)[-1]}"
        if failed:
            store.event(run, "check_failed", reason=failed)
        entry = index.setdefault(name, {"pr": pr, "new": False})
        entry["new"] = entry["new"] or one.at >= since
        keys = seen.setdefault(name, {})
        for file in [] if change in counted else changed:
            found = _key("escape", file)
            keys[found] = max(one.at, keys.get(found, one.at))
        if changed:
            counted.add(change)
        into = new if one.at >= since else earlier
        into.setdefault(name, [f"## Run {name}, counts as PR {pr}"]).append(_entry(one, files / COPIES / name, cleaner(runs.get(key, run))))
    records = ledger(history, run.repo)
    corrections = _corrected(seen, index, records)
    head = f"# Rounds since {_day(since)}\n\n{_about(store, run, history, floor)}\n\n{_corrections_table(corrections, index, records)}"
    new, earlier = (["\n\n".join(section) for _, section in sorted(part.items())] for part in (new, earlier))
    (files / DIGEST).write_text("\n\n".join([head, *(new or ["No rounds since then."])]) + "\n", encoding="utf-8")
    (files / EARLIER).write_text("\n\n".join([f"# Earlier rounds, from {_day(floor)} to {_day(since)}", *(earlier or ["None."])]) + "\n", encoding="utf-8")
    (files / ROUNDS).write_text(json.dumps({**index, "corrections": corrections}, indent=2), encoding="utf-8")


def _saved(store: Store, run: Run) -> tuple[dict[str, Any], dict[str, Any]]:
    """The runs a sweep gathered, and its corrections."""
    path = store.files(run) / ROUNDS
    index = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return index, index.pop("corrections", {})


def _keyed(found: dict[str, Any]) -> bool:
    """A new guard is proposed by its correction's key. A rule's deletion adds none."""
    return found["action"] == "create" and not found.get("removes")


def asked_with(store: Store, run: Run, key: str) -> list[str]:
    """The keys stored with the question about this one, as this sweep logged them."""
    records = ledger(store.history(), run.repo)
    ours = {name: one.get("asked", name) for name, one in records.items() if one["key"] == run.key}
    return [key, *(name for name, asked in ours.items() if name != key and asked == ours.get(key, key))]


def question(store: Store, run: Run, key: str) -> list[str]:
    """The keys a question about to be asked covers, leaving out what this sweep has already logged."""
    corrections, history = _saved(store, run)[1], store.history()
    ours = {name for name, one in ledger(history, run.repo).items() if one["key"] == run.key}
    return [] if key in ours else [name for name in covered(key, corrections, ledger(history, run.repo, run.key)) if name not in ours]


def correction(store: Store, run: Run, found: dict[str, Any]) -> dict[str, Any] | None:
    """The correction a proposal is for, with its key. None for a sweep that gathered none."""
    key = str(found.get("key", ""))
    one = _saved(store, run)[1].get(key) if _keyed(found) else None
    return {**one, "key": key} if one else None


def _runs(found: dict[str, Any]) -> list[str]:
    """An agent writes these by hand, so a number counts as a key and anything but a list as none."""
    given = found.get("runs")
    return list(dict.fromkeys(str(key) for key in given)) if isinstance(given, list) else []


def cited(store: Store, run: Run, found: dict[str, Any]) -> str:
    """The runs a proposal comes from, with how many PRs they are where that's fewer. Nothing for a sweep that gathered none."""
    index = _saved(store, run)[0]
    one = correction(store, run, found)
    keys = one["runs"] if one else _runs(found)
    if not index or not keys:
        return ""
    prs = len({index[key]["pr"] for key in keys if key in index})
    return ", ".join(keys) + (f" ({prs} PRs)" if prs < len(keys) else "")


def _in_place(run: Run, rule: str) -> bool:
    repo = Path(run.repo_path)
    texts = [path.read_text(encoding="utf-8", errors="replace") for name in RULE_FILES for path in repo.glob(name) if path.is_file()]
    held = standing(workflow_files(repo, run.repo))
    joined = [said for _, said in _items(held.splitlines())]  # a wrapped one is given as one line
    return any(rule in text for text in [*texts, held, *joined])


def _why_no_guard(found: dict[str, Any], corrections: dict[str, Any], records: dict[str, Any], index: dict[str, Any], taken: dict[str, list[str]]) -> str:
    key = str(found.get("key", ""))
    if key not in corrections:
        return "it names no correction from the rounds"
    if why := held(key, corrections, records, index):
        return why
    if key in taken:
        return "another proposal here has the same key"
    # Two PRs that share several files have a key for each, and one cause needs one guard.
    if any(key in keys for keys in taken.values()):
        return "another proposal here is for the same PRs"
    if missing := [name for name in ("guard", "test", "check") if not found.get(name)]:
        return f"it has no {', '.join(missing)}"
    if found["guard"] not in GUARDS:
        return f"its guard isn't one of {', '.join(GUARDS)}"
    if found["guard"] == "prompt" and not found.get("because"):
        return "a prompt line needs a `because`, saying why nothing deterministic fits"
    return ""


def _why_not(found: dict[str, Any], index: dict[str, Any], run: Run, logged: bool) -> str:
    """The checks on anything but a new guard."""
    if found["action"] not in ("create", "decision", "skip"):
        return "a learn sweep proposes only new tickets and standing decisions"
    if found["action"] == "skip":
        return ""
    keys = _runs(found)
    deleted = found.get("removes") if found["action"] == "create" else found["line"] if found.get("remove") else ""
    if not keys and (rule := bare(str(deleted or ""))):  # a rule nothing has matched has no runs to show
        if not _in_place(run, rule):
            return "the rule it deletes isn't in the repo's rule files or standing decisions"
        return "" if logged else "the log doesn't go back 90 days, so no rule has gone that long without a match"
    if not keys:
        return "it cites no runs"
    if unknown := [key for key in keys if key not in index]:
        return f"it cites runs that have no rounds: {', '.join(unknown)}"
    if len({index[key]["pr"] for key in keys}) < 2:
        return "a finding on one PR isn't a rule yet"
    # Or one set of old rounds would be proposed every sweep for 90 days.
    return "" if any(index[key]["new"] for key in keys) else "nothing it cites is new since the last sweep"


def unbacked(proposals: list[dict[str, Any]], store: Store, run: Run, now: float) -> dict[int, str]:
    """Why each proposal that can't be asked can't, by its place in the list: the rounds don't back it."""
    index, corrections = _saved(store, run)
    history = store.history()
    records = ledger(history, run.repo, run.key)
    logged = any(e["repo"] == run.repo and stamp(e["at"]) <= now - WINDOW for e in history)
    why: dict[int, str] = {}
    taken: dict[str, list[str]] = {}
    for place, found in enumerate(proposals):
        reason = _why_no_guard(found, corrections, records, index, taken) if _keyed(found) else _why_not(found, index, run, logged)
        if reason:
            why[place] = reason
        elif _keyed(found):
            key = str(found["key"])
            taken[key] = covered(key, corrections, records)
    return why
