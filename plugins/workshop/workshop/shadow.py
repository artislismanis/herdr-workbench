"""What an automatic approval would decide, worked out and logged but never acted on, so it can be checked against what you did first.
The paths, size and source set the ceiling. A reviewer's view, which a work item's or a PR's words can sway, only withholds a pass or supports one inside it."""

import math
import re
import tomllib
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .tools import sets_checks, sets_rules

Files = list[tuple[str, int | None, int | None]]  # path, lines added and deleted, None for a binary file
PER_FILE = 10
BINARY = 100  # lines a binary file counts as
NEVER = 1000  # added to the score, so a one-line auth change never scores low
LEAST_PAST = 10  # past runs before a percentile means anything, a guess
CONFIDENCE = 8
PROVEN_BAR = 50  # for a sweep that has earned it. None has yet
SWEEP_BARS = {"deps": 20, "docs": 20, "backlog": 20}  # the highest percentile that may pass, by source
BAR = 5  # your work item, and any other source
DOCS = (".md", ".mdx", ".rst", ".adoc")
TEST_FOLDERS = {"test", "tests", "__tests__", "spec"}
TEST_NAME = re.compile(r"^(test_.*|conftest\.py|.*(_test|[._-]spec|\.test)\.[a-z]+|.*\.bats)$", re.IGNORECASE)
RULE_KEYS = {"purpose", "paths", "verdict", "override"}
VERDICTS = ("approves", "comments")


def path_glob(pattern: str) -> re.Pattern[str]:
    """`*` stays within one folder, `**` crosses them, and `**/` may match none."""
    parts = re.split(r"(\*\*/|\*\*|\*)", pattern)
    return re.compile("".join({"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}.get(part, re.escape(part)) for part in parts), re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class Rule:
    purpose: str
    paths: tuple[str, ...]
    verdict: str
    percentile: float | None = None  # an override's bars, which a run must meet as well
    confidence: int | None = None
    test: Callable[[str], bool] | None = None  # for a built-in that globs can't say

    @property
    def never_auto(self) -> bool:
        return self.verdict == "comments" and self.percentile is None and self.confidence is None

    def matches(self, path: str) -> bool:
        return bool(self.test and self.test(path)) or any(path_glob(pattern).fullmatch(path) for pattern in self.paths)


def _never(purpose: str, *paths: str, test: Callable[[str], bool] | None = None) -> Rule:
    return Rule(purpose, paths, "comments", test=test)


# A word anywhere in a file's or folder's name, so authors.py asks too, which is the safe way to be wrong.
def _named(*words: str) -> tuple[str, ...]:
    return tuple(pattern for word in words for pattern in (f"**/*{word}*", f"**/*{word}*/**"))


BUILT_IN = (
    _never("files that set rules", test=sets_rules),
    _never("files that set checks", test=sets_checks),
    _never("CI", "**/.gitlab-ci.yml", "**/Jenkinsfile", "**/.circleci/**", "**/.buildkite/**", "**/azure-pipelines.yml"),
    _never("auth", *_named("auth", "login", "session", "permission")),
    _never("billing", *_named("billing", "payment", "invoice")),
    _never("migrations", *_named("migration")),
    _never("secrets and crypto", *_named("security", "secret", "crypto", "jwt", "oauth", "token", "password", "credential")),
    _never("workshop's own rules", "**/workshop/prompts/**", "**/lead-chat.md", "**/pipelines/**", "**/steps.toml"),
    Rule("everything else", ("**",), "approves"),
)


@dataclass(frozen=True)
class Policy:
    rules: tuple[Rule, ...] = BUILT_IN
    error: str = ""  # why your file didn't load, which means no pass

    def matching(self, path: str) -> list[Rule]:
        return [rule for rule in self.rules if rule.matches(path)]

    def never_auto(self, path: str) -> list[str]:
        return [rule.purpose for rule in self.matching(path) if rule.never_auto]

    def with_checks(self, paths: Collection[str]) -> "Policy":
        """This policy, with these paths as files that set checks too: ones only their contents say it of."""
        return replace(self, rules=(*self.rules, _never("files that set checks", test=frozenset(paths).__contains__)))


def only_globs(paths: Any) -> bool:
    """Whether this is a list of patterns that can each match a path. One that never can would leave its rule doing nothing."""
    return isinstance(paths, list) and bool(paths) and all(isinstance(p, str) and p and not re.search(r"[?\[{]|^\.?/|/$", p) for p in paths)


def _rule(raw: Any) -> Rule:
    if not isinstance(raw, dict) or set(raw) - RULE_KEYS:
        raise ValueError(f"a rule takes only {', '.join(sorted(RULE_KEYS))}")
    purpose, paths, verdict, override = raw.get("purpose"), raw.get("paths"), raw.get("verdict"), raw.get("override")
    if not isinstance(purpose, str) or not purpose:
        raise ValueError("every rule needs a purpose")
    if not only_globs(paths):
        raise ValueError(f"{purpose}: paths is a list of globs from the repo's root, with `*` and `**` only")
    if verdict not in VERDICTS:
        raise ValueError(f"{purpose}: verdict is {' or '.join(VERDICTS)}")
    if override is None:
        return Rule(purpose, tuple(paths), verdict)
    if not isinstance(override, dict) or not override or set(override) - {"percentile", "confidence"}:
        raise ValueError(f"{purpose}: override takes percentile, confidence or both")
    percentile, confidence = override.get("percentile"), override.get("confidence")
    if percentile is not None and (type(percentile) not in (int, float) or not 0 <= percentile <= 100):
        raise ValueError(f"{purpose}: percentile is a number from 0 to 100")
    if confidence is not None and (type(confidence) is not int or not 1 <= confidence <= 10):
        raise ValueError(f"{purpose}: confidence is a whole number from 1 to 10")
    return Rule(purpose, tuple(paths), verdict, percentile, confidence)


def load_policy(file: Path | None) -> Policy:
    """The built-in rules, plus your file's. Every matching rule applies and the strictest wins, so a file can only tighten."""
    if file is None:
        return Policy()
    try:
        raw = tomllib.loads(file.read_text(encoding="utf-8"))
        if set(raw) - {"rules"} or not isinstance(raw.get("rules", []), list):
            raise ValueError("it takes only [[rules]] tables")
        return Policy((*BUILT_IN, *(_rule(rule) for rule in raw.get("rules", []))))
    except (OSError, ValueError) as failed:
        return Policy(error=f"{file} didn't load: {failed}")


def is_test(path: str) -> bool:
    *folders, name = path.split("/")
    return bool(TEST_FOLDERS & {folder.lower() for folder in folders} or TEST_NAME.match(name))


def score(files: Files, policy: Policy) -> int:
    """Bigger is riskier: lines changed plus a charge per file, quartered when it's all tests or all docs."""
    points = sum(BINARY if added is None else added + (deleted or 0) for _, added, deleted in files) + PER_FILE * len(files)
    paths = [path for path, _, _ in files]
    if paths and (all(map(is_test, paths)) or all(path.lower().endswith(DOCS) for path in paths)):
        points = math.ceil(points / 4)
    return points + (NEVER if any(map(policy.never_auto, paths)) else 0)


def percentile(value: int, past: list[int]) -> float | None:
    """The share of past scores at or below this one, so ties count against it."""
    return 100 * sum(p <= value for p in past) / len(past) if len(past) >= LEAST_PAST else None


def claims(events: list[dict[str, Any]]) -> dict[tuple[str, str], list[list[dict[str, Any]]]]:
    """Each run's events, split at every claim, as a restart is a new attempt."""
    found: dict[tuple[str, str], list[list[dict[str, Any]]]] = {}
    for e in events:
        attempts = found.setdefault((e["repo"], e["key"]), [[]])
        if e["type"] == "claimed" and attempts[-1]:
            attempts.append([])
        attempts[-1].append(e)
    return found


def past_scores(events: list[dict[str, Any]], repo: str, key: str) -> list[int]:
    """The score at each earlier claim's first handover in this repo. A run that touched a never_auto path is left out, as its score would make ordinary runs look safer."""
    firsts = (
        next((e for e in attempt if e["type"] == "shadow" and e["step"] == "handover" and "score" in e), None)
        for (where, name), attempts in claims(events).items()
        if where == repo
        for attempt in (attempts[:-1] if name == key else attempts)  # the last is this run's own
    )
    return [first["score"] for first in firsts if first and not first.get("never_auto")]


def at_gate(source: str) -> tuple[str, list[str]]:
    """There's no diff at a gate, so only the source speaks."""
    return ("asks", ["it's your work item, and there's no diff to judge yet"]) if source == "ticket" else ("passes", [])


def decide(policy: Policy, files: Files, ranked: float | None, source: str, reviewer: dict[str, Any] | None, size: str = "") -> tuple[str, list[str]]:
    """passes or asks, with every reason it asks, so another bar can be replayed from the log."""
    why = [policy.error] if policy.error else []
    if not files:
        why.append("the diff shows no changed files")
    if size in ("M", "L"):  # none says nothing, so a work item never sized is judged on the rest
        why.append(f"it's sized {size}, and only S is a candidate")
    bar, confidence = float(SWEEP_BARS.get(source, BAR)), CONFIDENCE
    for path, _, _ in files:
        rules = policy.matching(path)
        if not rules:
            why.append(f"no rule covers {path}")
        if never := policy.never_auto(path):
            why.append(f"never_auto: {path} ({', '.join(never)})")
        bar = min([bar, *(r.percentile for r in rules if r.percentile is not None)])
        confidence = max([confidence, *(r.confidence for r in rules if r.confidence is not None)])
    if ranked is None:
        why.append(f"fewer than {LEAST_PAST} past runs here, so no percentile")
    elif ranked > bar:
        why.append(f"percentile {ranked:.1f} is over the bar of {bar:g}")
    if reviewer is None:
        why.append("the reviewer gave no risk rating")
    else:
        if reviewer["risk"] != "low":
            why.append(f"the reviewer rated the risk {reviewer['risk']}")
        if not reviewer["safe"]:
            why.append("the reviewer says part of it falls outside the safe categories")
        if reviewer["confidence"] < confidence:
            why.append(f"the reviewer's confidence is {reviewer['confidence']}, under {confidence}")
    return "asks" if why else "passes", why
