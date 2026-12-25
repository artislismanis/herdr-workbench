"""Rules a repo sets on what a step may change and run, checked as the step ends. See diff_rules.md."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..boardview import visible
from ..engine_base import RULED, Park
from ..events import Event, Field
from ..pipeline import _repos
from ..shadow import only_globs, path_glob
from ..shell import ToolError
from ..spacing import forms, glob, patterns
from ..store import Run

if TYPE_CHECKING:
    from ..engine import Engine

FILE, FOLDER = "diff-rules.toml", ".workshop"
KEYS = {"purpose", "action", "paths", "commands"}
SHOWN = 10  # paths a stop names for each rule


@dataclass(frozen=True)
class Rule:
    purpose: str
    action: str
    paths: tuple[str, ...] = ()
    commands: tuple[str, ...] = ()

    def covers(self, path: str) -> bool:
        return any(path_glob(one).fullmatch(path) for one in self.paths)

    def bars(self, parts: Iterable[str]) -> bool:
        return any(glob(one, part) for text in self.commands for one in patterns(f"Bash({text})") for part in parts)


@dataclass(frozen=True)
class Hit:
    rule: Rule
    paths: list[str]
    ran: bool = False


def _rule(raw: Any) -> Rule:
    if not isinstance(raw, dict) or set(raw) - KEYS:
        raise ValueError(f"a rule takes only {', '.join(sorted(KEYS))}")
    purpose, action, paths, commands = raw.get("purpose"), raw.get("action"), raw.get("paths", []), raw.get("commands", [])
    if not isinstance(purpose, str) or not purpose.strip():
        raise ValueError("every rule needs a purpose")
    if action not in ("refuse", "gate"):
        raise ValueError(f"{purpose}: action is refuse or gate")
    if "paths" in raw and not only_globs(paths):
        raise ValueError(f"{purpose}: paths is a list of globs from the repo's root, with `*` and `**` only")
    if "commands" in raw and not (isinstance(commands, list) and commands and all(isinstance(c, str) and c.strip() and not c.startswith("Bash(") for c in commands)):
        raise ValueError(f"{purpose}: commands is a list of deny rules without their `Bash(...)`")
    if not paths and not commands:
        raise ValueError(f"{purpose}: a rule needs paths, commands or both")
    return Rule(purpose, action, tuple(paths), tuple(commands))


def parse(text: str | bytes, where: str) -> list[Rule]:
    try:
        raw = tomllib.loads(text if isinstance(text, str) else text.decode())
        if set(raw) - {"rules"} or not isinstance(raw.get("rules", []), list):
            raise ValueError("it takes only [[rules]] tables")
        return [_rule(one) for one in raw.get("rules", [])]
    except ValueError as bad:
        raise ValueError(f"{where} didn't load: {bad}") from bad


def load(tools: Any, repo: str, path: Path | None, ref: str) -> list[Rule]:
    """The repo's rules as its base has them, then yours. Raises where either can't be read, as that never counts as no rules."""
    rules, name = [], f"{FOLDER}/{FILE}"
    if path and name in tools.listed_at(path, ref, FOLDER):
        if (text := tools.file_at(path, ref, name)) is None:
            raise ToolError(f"git can't read {name} on {ref}")
        rules += parse(text, f"{name} on {ref}")
    if os.path.lexists(own := _repos() / repo / FILE):
        rules += parse(own.read_bytes(), str(own))
    return rules


def _load(engine: Engine, run: Run) -> list[Rule]:
    return load(engine.tools, run.repo, Path(run.repo_path) if run.repo_path else None, f"origin/{engine._root_base(run)}")


def begin(engine: Engine, run: Run, step: dict[str, Any]) -> list[Any]:
    """The worktree, the time, the step and the commit as it starts, or nothing in a repo with no rules."""
    try:
        if not _load(engine, run):
            return []
    except (ToolError, OSError, ValueError):
        pass  # the end of the step says why, and stops
    work = Path(run.worktree)
    return [engine.tools.proof_snapshot(work), engine.clock(), step["id"], engine.tools.head(work)]


def _changed(engine: Engine, run: Run) -> dict[str, str]:
    """What each file changed since the start holds, by path. One as the base has it is no part of the PR. One as the foot of a stack has it came in with a merge, where the foot changed it since the start."""
    work, tools = Path(run.worktree), engine.tools
    now = tools.proof_snapshot(work)
    if not (touched := tools.touched(work, run.rules_from[0], now)):
        return {}
    here = tools.blobs(work, now)
    base, root = tools.blobs(work, tools.fork_point(work, run.base)), engine._root_base(run)
    merged: set[str] = set()
    if root != run.base:
        foot = tools.blobs(work, tools.fork_point(work, root))
        was = tools.blobs(work, tools.fork_point(work, root, run.rules_from[3])) if run.rules_from[3:] else {}  # a run saved before this kept no commit
        merged = {path for path in touched if here.get(path) == foot.get(path) != was.get(path)}
    return {path: here.get(path, "") for path in touched if path not in merged and here.get(path) != base.get(path)}


def match(rules: list[Rule], paths: Iterable[str], ran: dict[str, set[str]]) -> list[tuple[Rule, list[str], list[str]]]:
    """Each rule the step hit, with the paths and the calls that hit it."""
    found = [(rule, [path for path in paths if rule.covers(path)], [call for call, parts in ran.items() if rule.bars(parts)]) for rule in rules]
    return [one for one in found if one[1] or one[2]]


def outcome(rules: Iterable[Rule]) -> str:
    """The strictest action among the rules a step hit."""
    actions = {rule.action for rule in rules}
    return "refuse" if "refuse" in actions else "gate" if actions else ""


def find(engine: Engine, run: Run, step: dict[str, Any], quiet: bool = False) -> list[Hit]:
    """What the step did that a rule matches and nobody has accepted. Logs each hit once, or none where `quiet`."""
    try:
        rules = _load(engine, run)
        # A read-only step leaves no edits, so what is there is from a step before it: the next one that can write answers for it.
        changed = _changed(engine, run) if run.rules_from and not step.get("read_only") and any(rule.paths for rule in rules) else {}
    except (ToolError, OSError, ValueError) as bad:
        fault = f"{step['id']} {run.rules_from}: {bad}"
        if run.rules_hit.get(fault):
            return []
        run.rules_hit[fault] = False
        raise Park(f"{step['id']} ended, but {RULED} can't be checked: {bad}. Put that right, then retry.", "rule") from bad
    if not rules or not run.rules_from:
        return []
    since = run.rules_from[1]
    ran: dict[str, set[str]] = {}
    found, calls = [], {}
    if any(rule.commands for rule in rules):
        calls = engine.tools.commands_run(Path(run.worktree), since, engine.clock())
        if calls is None:
            found.append((Rule("a step with no transcript, so workshop can't check its commands", "refuse"), [], [f"since {since}"]))
        for call, command in (calls or {}).items():
            try:
                ran[call] = forms(command)
            except ValueError:
                found.append((Rule("a command workshop can't take apart, so no rule can clear it", "refuse"), [], [call]))
    hits, seen, told_of = [], set(), dict(run.rules_hit)  # the run keeps it once each hit is logged, or a failed write hides one from the person
    for rule, paths, made in [*match(rules, changed, ran), *found]:
        name = f"{rule.action}\n{rule.purpose}\n"
        keys = {f"{name}{path}\n{changed[path]}": path for path in paths} | {f"{name}{call}": "" for call in made}
        seen |= keys.keys()
        if left := {key: path for key, path in keys.items() if not told_of.get(key)}:
            hits.append(Hit(rule, [path for path in left.values() if path], "" in left.values()))
            if not (quiet or left.keys() <= told_of.keys()):
                engine.store.event(run, "rule_hit", step=step["id"], purpose=rule.purpose, action=rule.action, paths=hits[-1].paths)
            told_of |= {key: not path and calls is not None for key, path in left.items()}  # a command can't be undone, so it's told once
    run.rules_hit = {key: taken for key, taken in told_of.items() if taken or key in seen}  # an undone change is no part of a later yes
    return hits


def told(hits: list[Hit]) -> str:
    lines = []
    for hit in hits:
        named = [f"`{visible(path)}`" for path in hit.paths[:SHOWN]] + [f"{len(hit.paths) - SHOWN} more"] * (len(hit.paths) > SHOWN) + ["a command it ran"] * hit.ran
        lines.append(f"- {hit.rule.action}: {hit.rule.purpose}: {', '.join(named)}")
    return "\n".join(lines)


def hold(engine: Engine, run: Run, step: dict[str, Any], hits: list[Hit]) -> None:
    """Puts a gate after the step for this one answer, and waits at it."""
    ask = f"{step['id']} did what {RULED} hold for your yes:\n{told(hits)}\nThe change is in {run.worktree}."
    run.pipeline["steps"].insert(run.step + 1, {"id": f"{step['id']}-rules", "stage": step.get("stage", ""), "kind": "gate", "report": step["id"], "rules": True, "go": "Accept the change", "change": "Say what to change", "ask": ask})
    run.until += bool(run.until)
    run.step, run.phase = run.step + 1, ""
    engine._wait(run, ask, "rule")  # never _block, or a comment on the work item could answer it


def release(run: Run) -> None:
    """Takes the gate out again and goes back to its step, so a later round doesn't stop there."""
    run.pipeline["steps"].pop(run.step)
    run.until -= bool(run.until)
    run.step -= 1


def doctor(cfg: dict[str, Any]) -> list[Any]:
    from ..doctor import Result
    from ..tools import Tools

    results = []
    for name, repo in cfg["repos"].items():
        path = Path(repo["path"]).expanduser() if "path" in repo else None
        try:
            if rules := load(Tools(), name, path if path and (path / ".git").exists() else None, f"origin/{repo.get('base', 'main')}"):
                results.append(Result(f"diff rules {name}", True, note=f"{len(rules)} on"))
        except (ToolError, OSError, ValueError) as bad:
            results.append(Result(f"diff rules {name}", False, str(bad)))
    return results


EVENTS = {
    "rule_hit": Event(
        "2026-12-24",
        "A step did what a rule in `diff-rules.toml` refuses or holds for your yes.",
        {"step": Field("the step's id"), "purpose": Field("the purpose of the rule"), "action": Field("`refuse` or `gate`"), "paths": Field("the paths that hit it, none for a command")},
    ),
}
