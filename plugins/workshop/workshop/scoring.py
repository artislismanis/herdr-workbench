"""Grades a sampled share of deliveries against a rubric, with a cheap model, so drift in real work shows in `stats`. It only records a score: nothing here acts on a run."""

import random
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .engine import STOPS, Engine
from .engine_base import RETRY_AFTER
from .launch import PATIENCE, config_path, locked
from .pipeline import contract_text, standards
from .shadow import claims
from .shell import ToolError
from .store import Run, stamp
from .tools import UsageLimit
from .usage import spent_at

SCORES = "scores.json"  # when each scorer was first seen, and what was decided for each delivery
KEYS = {"name", "rubric", "labels", "pass_mark", "target", "sampling", "max_usd", "model"}
MODEL = "claude-haiku-5-5"
SAMPLING = 20
MAX_USD = 0.5
PER_TICK = 2  # so a lifted hold or a batch of handovers doesn't burst
TIMEOUT = 180
TOOLS = ["Read", "Grep", "Glob"]
# Characters. Together they keep a prompt well under the tokens past which Haiku costs more (cost.HAIKU_LONG).
RUBRIC_ROOM, WORK_ITEM_ROOM, REPORTS_ROOM, DIFF_ROOM = 20_000, 20_000, 60_000, 120_000
RNG = random.Random()


@dataclass(frozen=True)
class Scorer:
    name: str
    labels: dict[str, float]
    pass_mark: float
    target: str  # a step's id, or `run`
    sampling: float
    max_usd: float
    model: str
    rubric: Path | None  # none grades on the repo's standards


@dataclass(frozen=True)
class Delivery:
    """One claim's first handover."""

    repo: str
    key: str
    claimed: str
    finished: dict[str, Any]
    before: list[dict[str, Any]]  # the claim's events up to it


def _number(value: Any) -> bool:
    return type(value) in (int, float)


def _scorer(raw: dict[str, Any], folder: Path) -> Scorer:
    if unknown := set(raw) - KEYS:
        raise ValueError(f"it has unknown keys: {', '.join(sorted(unknown))}")
    labels, mark = raw.get("labels"), raw.get("pass_mark")
    if not isinstance(labels, dict) or not all(label == label.strip() and label and _number(score) for label, score in labels.items()):
        raise ValueError("labels is a table of label to score")
    if not _number(mark):
        raise ValueError("pass_mark is a number")
    if not any(score >= mark for score in labels.values()):
        raise ValueError("no label reaches pass_mark, so nothing could pass")
    if all(score >= mark for score in labels.values()):
        raise ValueError("every label reaches pass_mark, so nothing could fail")
    sampling, max_usd = raw.get("sampling", SAMPLING), raw.get("max_usd", MAX_USD)
    if not _number(sampling) or not 0 <= sampling <= 100:
        raise ValueError("sampling is a percentage from 0 to 100")
    if not _number(max_usd) or max_usd <= 0:
        raise ValueError("max_usd is a number over 0")
    rubric = None
    if "rubric" in raw:
        rubric = folder / Path(str(raw["rubric"])).expanduser()
        if not rubric.is_file():
            raise ValueError(f"there's no rubric at {rubric}")
    return Scorer(str(raw["name"]), labels, mark, str(raw.get("target", "run")), sampling, max_usd, str(raw.get("model", MODEL)), rubric)


def scorers(cfg: dict[str, Any]) -> tuple[list[Scorer], dict[str, str]]:
    """The config's scorers that can run, and why each of the others can't, by name."""
    listed = cfg.get("scorers", [])
    if not isinstance(listed, list):
        return [], {"scorers": "write each one as a [[scorers]] table"}
    found: dict[str, Scorer] = {}
    bad: dict[str, str] = {}
    for number, raw in enumerate(listed, 1):
        name = str(raw.get("name") or "") if isinstance(raw, dict) else ""
        try:
            if not name:
                raise ValueError("every scorer is a table with a name")
            if name in found or name in bad:
                raise ValueError("another scorer has its name")
            found[name] = _scorer(raw, config_path().parent)
        except ValueError as failed:
            bad[name or f"#{number}"] = str(failed)
    return list(found.values()), bad


def _deliveries(history: list[dict[str, Any]], repos: dict[str, Any]) -> list[Delivery]:
    """Oldest first. Only a delivery logs the commits to diff, so sweeps and runs on a PR are never here."""
    found = []
    for (repo, key), attempts in claims(history).items():
        for attempt in attempts if repo in repos else []:
            first = next((n for n, e in enumerate(attempt) if e["type"] == "finished"), None)
            if first is not None and attempt[first].get("head") and attempt[first].get("fork"):
                found.append(Delivery(repo, key, attempt[0]["at"], attempt[first], attempt[:first]))
    return sorted(found, key=lambda d: d.finished["at"])


def pick(engine: Engine, cfg: dict[str, Any], found: list[Scorer]) -> list[tuple[str, Scorer, Delivery]]:
    """Decides once for each new delivery whether it's sampled, and takes those to grade now. A taken one is marked here, before any call, so no other tick grades it too."""
    state, now = engine.store.read(SCORES), engine.clock()
    since = {s.name: state.get("since", {}).get(s.name, int(now)) for s in found}  # nothing that finished before a scorer was there is graded
    seen: dict[str, float] = state.get("seen", {})  # when each sampled one is due, or -1 once it needs nothing more
    due = []
    for delivery in _deliveries(engine.store.history(), cfg.get("repos", {})):
        for scorer in found:
            if spent_at(delivery.finished) < since[scorer.name]:
                continue
            ident = f"{scorer.name}|{delivery.repo}|{delivery.key}|{delivery.claimed}"
            if ident not in seen:
                ran = scorer.target == "run" or any(e["type"] == "step" and e["step"] == scorer.target for e in delivery.before)
                seen[ident] = 0 if ran and RNG.random() * 100 < scorer.sampling else -1
            if 0 <= seen[ident] <= now:
                due.append((ident, scorer, delivery))
    picked = [] if not due or engine.throttle.hold_steps() else due[:PER_TICK]
    for ident, _, _ in picked:
        seen[ident] = -1
    engine.store.write(SCORES, {"since": since, "seen": seen})
    return picked


def _cut(text: str, room: int) -> str:
    return text if len(text) <= room else text[:room] + "\n[Cut off here.]"


def _reports(engine: Engine, run: Run, target: str, delivery: Delivery) -> str:
    """Each step's latest round as it stood at the handover, so a later rework or restart isn't graded in its place."""
    claimed, handed = stamp(delivery.claimed), spent_at(delivery.finished)
    found = {}
    for step in run.pipeline["steps"]:
        if target not in ("run", step["id"]):
            continue
        report = engine.store.files(run) / step.get("output", f"{step['id']}.md")
        aside = [p for p in report.parent.glob("stale-*") if re.fullmatch(rf"stale-\d+\.{re.escape(report.stem)}(-\d+)?{re.escape(report.suffix)}", p.name)]  # a later `send-to` renamed them
        rounds = [p for p in (report, *engine._numbered(report).values(), *aside) if p.exists() and claimed - 1 <= p.stat().st_mtime <= handed + 1]
        if rounds:
            found[report.name] = max(rounds, key=lambda p: p.stat().st_mtime).read_text(encoding="utf-8", errors="replace")
    return "\n\n".join(f"### {name}\n\n{_cut(text, REPORTS_ROOM // len(found))}" for name, text in found.items())


def grade(engine: Engine, cfg: dict[str, Any], scorer: Scorer, delivery: Delivery) -> None:
    repo, finished = cfg["repos"][delivery.repo], delivery.finished
    run = engine.store.load(delivery.repo, delivery.key)
    files, checkout = engine.store.files(run), Path(repo["path"]).expanduser()  # the worktree may be gone, and its commits are here too
    rubric = scorer.rubric.read_text(encoding="utf-8") if scorer.rubric else standards(delivery.repo, checkout, f"origin/{repo.get('base', 'main')}", engine.tools.file_at)[1]
    prompt = contract_text("score.md").format(
        labels="\n".join(f"- {label}" for label in scorer.labels),
        rubric=_cut(rubric, RUBRIC_ROOM),
        folder=files,
        work_item=_cut((files / "work-item.md").read_text(encoding="utf-8", errors="replace"), WORK_ITEM_ROOM),
        reports=_reports(engine, run, scorer.target, delivery) or "None.",
        diff=_cut(engine.tools.patch(checkout, finished["fork"], finished["head"]), DIFF_ROOM),
    )
    reply = engine.tools.claude(prompt, scorer.model, TOOLS, add_dirs=[files], user_settings_only=True, timeout=TIMEOUT, max_usd=scorer.max_usd, tags={"repo": run.repo, "ticket": run.key, "step": "score"})
    engine.store.note(delivery.repo, delivery.key, "spent", step="score", check=True, scorer=scorer.name, **{k: v for k, v in reply.items() if k != "result"})
    if (reply["usd"] or 0) >= scorer.max_usd:  # what it says then may be cut short
        raise ToolError(f"it reached its cost cap of ${scorer.max_usd:.2f}")
    label = reply["result"].strip()
    if label not in scorer.labels:
        raise ToolError(f"its reply isn't one of the labels: {label[:200]!r}")
    built = "build" if scorer.target == "run" else scorer.target
    step_model = next((e.get("model", "") for e in reversed(delivery.before) if e["type"] == "spent" and e["step"] == built and not e.get("check")), "")
    year, week, _ = datetime.fromtimestamp(spent_at(finished), UTC).isocalendar()
    score = scorer.labels[label]
    engine.store.note(delivery.repo, delivery.key, "scored", scorer=scorer.name, target=scorer.target, label=label, score=score, passed=score >= scorer.pass_mark, step_model=step_model, week=f"{year}-W{week:02}")


def score(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    """A tick's share of the grading. The model calls run outside the lock, which is held only to take them."""
    found, _ = scorers(cfg)  # doctor reports the others
    if not found and not engine.store.read(SCORES).get("since"):
        return
    picked: list[tuple[str, Scorer, Delivery]] = []
    locked(root, lambda: picked.extend(pick(engine, cfg, found)))  # a busy lock leaves them for the next tick
    for ident, scorer, delivery in picked:
        try:
            grade(engine, cfg, scorer, delivery)
        except UsageLimit as limited:
            engine.store.note(delivery.repo, delivery.key, "check_failed", reason=f"scorer {scorer.name}: {limited}", scorer=scorer.name)
            until = limited.resets + RETRY_AFTER
            locked(root, lambda: _put_off(engine, ident, until), PATIENCE, saving=True)  # no one is waiting on a grade, so it says nothing
        except (*STOPS, TypeError) as failed:  # not tried again: a sampled point isn't worth a second call
            engine.store.note(delivery.repo, delivery.key, "check_failed", reason=f"scorer {scorer.name}: {failed}", scorer=scorer.name)


def _put_off(engine: Engine, ident: str, until: float) -> None:
    state = engine.store.read(SCORES)
    state.setdefault("seen", {})[ident] = until
    engine.store.write(SCORES, state)
