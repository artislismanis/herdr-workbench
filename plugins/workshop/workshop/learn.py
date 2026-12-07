"""The learn sweep's side of things: what failed lately, gathered into its folder, as its agent can't read other runs' folders. Imports only pipeline and store, as triage imports the engine and the engine imports this."""

import json
import re
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any

from .pipeline import prompt_dirs, prompt_source, workflow_source
from .store import Run, Store

DECISIONS = "## Standing decisions"
WINDOW = 90 * 86400  # how far back a finding still counts with a newer one
DIGEST, EARLIER, ROUNDS = "rounds.md", "rounds-earlier.md", "rounds.json"
# What a report says when its round didn't simply pass.
FAILING = {"CHANGES_NEEDED", "FAILED", "REQUEST_CHANGES", "COMMENTS", "FIXED", "RERUN", "NEEDS_YOU", "REPLIED", "REWORK"}
REPORT_CUT = 8_000  # characters from the start of a file, where its findings are
QA_CUT = 3_000  # characters from the end of a failed qa's output, where the failure is
BUILD_CUT = 3_000  # enough of an implement report to show how it started and exercised the app
SAID = ("## On the PR", "## Thread on")  # the headings of what people said, in a reply's brief
# Where a repo's rules live, besides the standing decisions, so one that nothing matches can be deleted.
RULE_FILES = ("CLAUDE.md", "REVIEW.md", ".workshop/prompts/*.md", ".claude/skills/verify/SKILL.md")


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


def add_decision(workflow: Path, line: str) -> None:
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


def _seconds(at: str) -> float:
    return datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).timestamp()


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
    return _seconds(last) if last else 0.0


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


def _rounds(folder: Path, run: Run, events: list[dict[str, Any]]) -> Iterator[tuple[str, float, str, bool]]:
    """A run's rounds worth learning from: what each is, when it was, what it says and whether it's a failure rather than a comment."""
    reports = {path: _read(path) for path in sorted(folder.glob("*.md")) if not path.name.startswith("prompt-")}
    said: Counter[str] = Counter()
    for path, text in sorted(reports.items(), key=lambda one: one[0].stat().st_mtime):  # oldest first, and by name brief-10 would come before brief-2
        found = re.findall(r"^VERDICT: ([A-Z_]+)\s*$", text, re.MULTILINE)
        comments = path.name.startswith("context") or (run.replying and path.name.startswith("brief"))
        mine = path.name.startswith(("feedback", "rework-plan"))
        # A review's COMMENT is a finding only once it's yours to have posted, which the caller sees to.
        failed = bool(found) and found[-1] in FAILING | ({"COMMENT"} if run.reviewing else set())
        if comments or mine or failed:
            if comments and path.name.startswith("brief"):
                # It opens with your own description, which isn't what people said, and alone there's nothing to learn from.
                start = min((at for mark in SAID if (at := text.find(f"\n{mark}")) >= 0), default=-1)
                if start < 0 or not (text := _unsaid(text[start:], said)):
                    continue
            yield path.name, path.stat().st_mtime, text[:REPORT_CUT].strip(), not comments
    # qa writes no verdict, and its exit file holds only the last one, so the log says which outputs failed.
    outputs = sorted(((path.stat().st_mtime, path) for path in folder.glob("qa*.md")), reverse=True)
    for event in events:
        if event["type"] == "step" and event.get("step") == "qa" and event.get("verdict") == "FAILED":
            if found_at := next(((at, path) for at, path in outputs if at <= _seconds(event["at"]) + 1), None):
                yield f"{found_at[1].name}, qa failed", found_at[0], _read(found_at[1])[-QA_CUT:], True
        elif event["type"] in ("rejected", "passed"):
            what = "you rejected it" if event["type"] == "rejected" else f"you passed the stopped {event['step']} step"
            yield what, _seconds(event["at"]), event["note"] or "No note.", True


def _of_run(store: Store, run: Run, events: list[dict[str, Any]], floor: float) -> list[tuple[str, float, str]]:
    folder = store.files(run)
    found = list(_rounds(folder, run, events))
    if run.reviewing:  # an unposted review is a draft you may disagree with. From the log, as a re-review starts the run's record afresh
        posted = max((_seconds(e["at"]) for e in events if e["type"] == "posted"), default=None)
        found = [one for one in found if posted is not None and one[1] <= posted + 1]
    kept = {(name, at): (text, failed) for name, at, text, failed in found if at >= floor}  # two qa failures can name one output
    if any(failed for _, failed in kept.values()):
        for path in folder.glob("implement*.md"):
            if (at := path.stat().st_mtime) >= floor:
                kept[path.name, at] = _read(path)[:BUILD_CUT], False
    return sorted(((name, at, text) for (name, at), (text, _) in kept.items()), key=lambda one: one[1])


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
    workflow = workflow_source(repo, run.repo)
    replaced = []
    for name in sorted(file.name for file in resources.files("workshop.prompts").iterdir() if file.name.endswith(".md")):
        if (where := prompt_source(name, repo, run.repo)) != "workshop":
            replaced.append(f"- `{name}`: {where}, `{dict(prompt_dirs(repo, run.repo))[where] / name}`")
    ours = [e for e in history if e["repo"] == run.repo]
    rules = list(dict.fromkeys(f"- {e['rule']}" for e in ours if e["type"] == "triage_answered" and _seconds(e["at"]) >= floor))
    filed = [f"- {e['ticket']}" + (f": {e['title']}" if e.get("title") else "") for e in ours if e["type"] == "created" and re.fullmatch(rf"sweep-{re.escape(run.sweeping)}-\d+", e["key"])]
    standing = decisions(workflow)
    return "\n\n".join(
        [
            _listed(f"Standing decisions, in {f'`{workflow}`' if workflow else 'no workflow.md'}", [standing] if standing else []),
            _listed("Prompts that are replaced", replaced),
            _listed("Decision lines the triage agent answered from, last 90 days", rules),
            _listed("Tickets earlier learn sweeps filed", filed),
        ]
    )


def gather(store: Store, run: Run, now: float) -> None:
    """Writes this repo's failed rounds of the last 90 days into the sweep's folder: those since the last sweep, the rest to search, and the PR each run counts as."""
    history = store.history()
    floor = now - WINDOW
    since = max(_since(history, run), floor)
    runs = {found.key: found for found in store.all() if found.repo == run.repo}
    new, earlier, index = [], [], {}
    for key, found in sorted(runs.items()):
        if found.sweeping:
            continue
        rounds = _of_run(store, found, [e for e in history if e["repo"] == run.repo and e["key"] == key], floor)
        if not rounds:
            continue
        pr = _counts_as(found, runs)
        index[key] = {"pr": pr, "new": any(at >= since and not name.startswith("implement") for name, at, _ in rounds)}
        for into, wanted in ((new, True), (earlier, False)):
            if some := [f"### {name}, {_day(at)}\n\n~~~~~~\n{text}\n~~~~~~" for name, at, text in rounds if (at >= since) is wanted]:
                into.append("\n\n".join([f"## Run {key}, counts as PR {pr}", *some]))
    files = store.files(run)
    head = f"# Rounds since {_day(since)}\n\n{_about(store, run, history, floor)}"
    (files / DIGEST).write_text("\n\n".join([head, *(new or ["No rounds since then."])]) + "\n", encoding="utf-8")
    (files / EARLIER).write_text("\n\n".join([f"# Earlier rounds, from {_day(floor)} to {_day(since)}", *(earlier or ["None."])]) + "\n", encoding="utf-8")
    (files / ROUNDS).write_text(json.dumps(index, indent=2), encoding="utf-8")


def _index(store: Store, run: Run) -> dict[str, Any]:
    path = store.files(run) / ROUNDS
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _runs(found: dict[str, Any]) -> list[str]:
    """An agent writes these by hand, so a number counts as a key and anything but a list as none."""
    given = found.get("runs")
    return list(dict.fromkeys(str(key) for key in given)) if isinstance(given, list) else []


def cited(store: Store, run: Run, found: dict[str, Any]) -> str:
    """The runs a proposal comes from, with how many PRs they are where that's fewer. Nothing for a sweep that gathered none."""
    index, keys = _index(store, run), _runs(found)
    if not index or not keys:
        return ""
    prs = len({index[key]["pr"] for key in keys if key in index})
    return ", ".join(keys) + (f" ({prs} PRs)" if prs < len(keys) else "")


def _in_place(run: Run, rule: str) -> bool:
    repo = Path(run.repo_path)
    texts = [path.read_text(encoding="utf-8", errors="replace") for name in RULE_FILES for path in repo.glob(name) if path.is_file()]
    standing = decisions(workflow_source(repo, run.repo))
    joined = [said for _, said in _items(standing.splitlines())]  # a wrapped one is given as one line
    return any(rule in text for text in [*texts, standing, *joined])


def _why_not(found: dict[str, Any], index: dict[str, Any], run: Run, logged: bool) -> str:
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
    index = _index(store, run)
    logged = any(e["repo"] == run.repo and _seconds(e["at"]) <= now - WINDOW for e in store.history())
    return {place: why for place, found in enumerate(proposals) if (why := _why_not(found, index, run, logged))}
