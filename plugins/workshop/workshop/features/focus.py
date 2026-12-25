"""What the Principal is neglecting, worst first, read from the runs, the logs and GitHub. It changes nothing but the top item. See focus.md."""

import json
import os
import re
from collections.abc import Callable, Generator, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from functools import cached_property
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .. import saved_names, transcripts, updates
from ..backlog import github_repo, slug_of
from ..basewatch import BASE_RED
from ..boardview import change_of, moved_at
from ..engine import Engine
from ..engine_base import STOPS, VERDICTS, _sorts_findings, ci_state, delivers, pr_key
from ..events import came_back
from ..launch import being_prepared, prepare_source, running
from ..merging import MERGING, saved_landing
from ..open_prs import FOCUS_AGE, shared
from ..pipeline import whole
from ..review import findings
from ..settle import SETTLED, SNOOZED, asleep
from ..shell import ToolError, run as sh
from ..sources import needs_labels
from ..store import SNAPSHOT, Run, read_jsonl, run_from, stamp
from ..tools import owner_repo
from ..without_me import UNREVIEWED
from . import Command, install
from .asks import held_up
from .plan_clash import merged

TOP = "top.json"  # {"item": "repo/key"}. focus.json is the board's
# Minutes, but for the counts `send_backs`, `rework` and `growing`
DEFAULTS = {"send_backs": 2, "quiet": 15, "held": 10, "stopped": 10, "top_item": 10, "slow_step": 30, "ready": 5, "rework": 6, "growing": 6}
MOVES = ("claimed", "step", "sent_to", "overridden", "answered", "approved", "finished", "intervened")
STEERS = ("answer", "retry", "override", "reject", "over-cap", "talk")
BUSY = ("working", "wait")
BROKEN = (*STOPS, TypeError, AttributeError)  # the last two are a file of the wrong shape


def check_settings(table: Any) -> str:
    if not isinstance(table, dict):
        return "[focus] must be a table"
    bad = next((key for key, value in table.items() if key not in DEFAULTS or not whole(value, 0)), "")
    return f"focus.{bad} must be one of {', '.join(DEFAULTS)}, as a whole number of 0 or more" if bad else ""


def ref(run: Run) -> str:
    return f"{run.repo}/{run.key}"


def sound(source: object, build: Callable[[], Any]) -> Any:
    """What `build` makes of a source, or a failure that names it."""
    try:
        return build()
    except BROKEN as failed:
        raise ToolError(f"{source} can't be read: {failed}") from failed


def loaded(path: Path, shape: Callable[[Any], Any] = lambda found: dict(found.items())) -> Any:
    """A JSON file in the shape asked for. An object by default."""
    return sound(path, lambda: shape(saved_names.reader(path.name)(json.loads(path.read_text(encoding="utf-8")))))


def if_written(path: Path, shape: Callable[[Any], Any] = lambda found: dict(found.items())) -> Any:
    """As `loaded`, for a file that is only written once needed. A missing one is empty."""
    return loaded(path, shape) if path.exists() else {}


def put_aside(look: "Look", name: str) -> Generator[ToolError, None, dict[str, Any]]:
    """A file of what was snoozed or settled. A check that can't read it still prints what it finds."""
    try:
        return if_written(look.engine.store.root / name)
    except ToolError as failed:
        yield failed
        return {}


def step_of(run: Run) -> dict[str, Any]:
    return run.current or {"id": "", "kind": ""}


class Look:
    """What the checks share. A read that fails raises again in every check that asks for it."""

    def __init__(self, engine: Engine, cfg: dict[str, Any], pool: ThreadPoolExecutor) -> None:
        self.engine, self.cfg, self.pool, self.now = engine, cfg, pool, engine.clock()
        self.limits = DEFAULTS | cfg.get("focus", {})
        self.cap = cfg.get("max_active", 2)

    def past(self, since: float, limit: str) -> int:
        """The whole minutes since then, once over the limit, else 0."""
        minutes = int((self.now - since) / 60)
        return minutes if minutes > self.limits[limit] else 0

    @cached_property
    def runs(self) -> list[Run]:
        return [sound(path, lambda: run_from(path.read_text(encoding="utf-8"), path)) for path in sorted((self.engine.store.root / "runs").glob("*.json"))]

    @cached_property
    def going(self) -> list[Run]:
        self.runs  # names a damaged run file, which `running` would not
        return running(self.engine)

    @cached_property
    def events(self) -> list[dict[str, Any]]:
        path = self.engine.store.root / "events.jsonl"

        def build() -> list[dict[str, Any]]:
            saved = any((self.engine.store.root / "runs").glob("*.json"))
            if not saved and not (path.exists() and path.read_text(encoding="utf-8").strip()):
                return []  # a new install has logged nothing yet
            found = read_jsonl(path)  # skips a torn line
            if not found or not all(isinstance(e, dict) and "type" in e and "at" in e for e in found):
                raise ValueError("it holds no events, or a line that isn't one")
            return found

        return sound(path, build)

    def of(self, run: Run, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e.get("held_as", e["type"]) == kind and (e["repo"], e["key"]) == (run.repo, run.key) and stamp(e["at"]) >= int(run.begun)]

    def backs(self, run: Run) -> list[dict[str, Any]]:
        return sorted(filter(None, map(came_back, self.of(run, "sent_back") + self.of(run, "sent_to"))), key=lambda e: e["at"])

    @cached_property
    def snapshot(self) -> dict[str, Any]:
        def polled(found: Any) -> dict[str, Any]:
            return {"error": found["error"], "items": list(found["items"])}

        return loaded(self.engine.store.root / SNAPSHOT, lambda found: {"repos": {name: polled(found["repos"][name]) for name in self.cfg["repos"]}, "prs": polled(found["prs"])})

    def items(self) -> Iterator[tuple[str, dict[str, Any]]]:
        """Each open work item of a repo in the config, from the last poll."""
        for name, polled in self.snapshot["repos"].items():
            if polled["error"]:
                raise ToolError(f"the last poll of {name} failed: {polled['error']}")
            yield from ((name, item) for item in polled["items"])

    def queued(self) -> list[tuple[str, str]]:
        self.runs
        return [(name, item["key"]) for name, item in self.items() if item["column"] == "queued" and not self.engine.store.exists(name, item["key"]) and not being_prepared(self.engine, name, item["key"])]

    @cached_property
    def slugs(self) -> dict[str, str]:
        """owner/name of each repo in the config that has a GitHub checkout, by its name."""
        found = {}
        for name, repo in self.cfg["repos"].items():
            if not repo.get("path"):
                continue
            path = Path(repo["path"]).expanduser()
            if slug := github_repo(path):
                found[name] = slug
            elif "origin" in sound(path, lambda: sh("git", "remote", cwd=path)).split():  # a checkout with no origin is not on GitHub
                raise ToolError(f"{path} can't be read: its origin")
        return found

    def polled_prs(self) -> list[dict[str, Any]]:
        polled = self.snapshot["prs"]
        if polled["error"]:
            raise ToolError(f"the last poll of pull requests failed: {polled['error']}")
        return polled["items"]

    @cached_property
    def merged_prs(self) -> set[str]:
        return {run.pr for run in self.runs if run.pr and merged(run)}

    def has_merged(self, run: Run) -> bool:
        """A helper has no `merged_by` of its own, so its PR counts too."""
        return merged(run) or run.pr in self.merged_prs

    @cached_property
    def prs(self) -> dict[str, str]:
        """Your open PRs and those of unlanded runs, by URL, each with its repo's name in the config."""
        items = self.polled_prs()
        found = {run.pr: run.repo for run in self.runs if run.pr and delivers(run) and not (run.landed or run.merged_by)}
        names = {slug: name for name, slug in self.slugs.items()}
        for item in items:
            if item.get("mine") and item.get("move") != "done" and (name := names.get(owner_repo(item["url"]))):  # [prs] search can reach past your config
                found.setdefault(item["url"], name)
        return found

    @cached_property
    def healths(self) -> dict[str, Future]:
        """The health of each PR once it is read: one shared read for them all, and one of its own for each PR that lacks."""
        if not self.prs:
            return {}
        saved = self.pool.submit(shared, self.engine.store.root, self.cfg, self.engine.clock, FOCUS_AGE)  # first in the pool, as the rest wait for it
        return {url: self.pool.submit(lambda url: saved.result().get(url) or self.engine.tools.health(url), url) for url in self.prs}

    def open_prs(self) -> Iterator[tuple[str, str, dict[str, Any]]]:
        """Each open PR's URL, repo and health."""
        for url, name in self.prs.items():
            if (health := self.healths[url].result())["state"] == "OPEN":
                yield url, name, health

    def on(self, url: str) -> list[Run]:
        return [run for run in self.runs if run.pr == url]

    def passed(self, url: str, name: str, head: str) -> float:
        """When the latest second AI review of the PR passed this very commit, else 0."""
        keys = {(name, f"rev-{url.rstrip('/').rsplit('/', 1)[-1]}"), *((name, f"check-{run.key}") for run in self.on(url) if delivers(run))}
        latest = next((e for e in reversed(self.events) if e["type"] == "independent_verdict" and (e["repo"], e["key"]) in keys), None)
        return stamp(latest["at"]) if latest and (latest["verdict"], latest["head"]) == ("PASS", head) else 0.0

    def checking(self, url: str) -> bool:
        """Whether a review or a fix of the PR still runs, the run's own rework among them."""
        built = {(run.repo, run.key) for run in self.on(url) if delivers(run)}
        if any(run.stands == "working" and (run.repo, run.check_of) in built for run in self.runs):
            return True
        return any(run.stands == "working" and (run.independent or run.reviewing or run.replying or run.fixing or run.resolving or delivers(run) and step_of(run)["kind"] not in ("ci", "copilot")) for run in self.on(url))


def waits_on_person(run: Run, own: Run) -> bool:
    """At a gate or a question, in an open turn, or a helper's draft. The work item's own finished PR is for person_may_merge."""
    return run.stands == "wait" or run.stands == "working" and run.your_turn or run is not own and run.with_you


def tier(run: Run, own: Run) -> int:
    """Which run of the top item speaks for it, lowest first: one at work, a stopped one, one that waits on the person, any other."""
    if run.stands == "working" and not run.your_turn:
        return 0
    if run.stands == "stop":
        return 1
    return 2 if waits_on_person(run, own) else 3


def top_of(look: Look) -> tuple[str, Run | None, Run | None, int | None]:
    """The top item, its own run, the run that speaks for it and the minutes since that one last moved."""
    path = look.engine.store.root / TOP
    item = if_written(path).get("item", "")
    name, _, key = item.partition("/")
    own = next((run for k in (key, f"prep-{key}") for run in look.runs if (run.repo, run.key) == (name, k)), None)
    if not own:
        return item, None, None, None
    helpers = [r for r in look.runs if r.repo == name and r is not own and not r.landed and (r.check_of == key or r.on_a_pr and own.pr and r.pr == own.pr)]

    def moved(run: Run) -> float:
        return max((stamp(e["at"]) for e in look.events if e["type"] in MOVES and (e["repo"], e["key"]) == (run.repo, run.key)), default=0.0)

    speaks, last = min(((r, moved(r)) for r in [own, *(r for r in helpers if tier(r, own) < 3)]), key=lambda found: (tier(found[0], own), -found[1]))
    return item, own, speaks, int((look.now - last) / 60) if last else None


def person_may_merge(look: Look, run: Run) -> bool:
    """Whether the finished PR is open, green and left to the person. False where unsure."""
    if not run.pr or run.pr not in look.prs:
        return False
    health = look.healths[run.pr].result()
    if health["state"] != "OPEN" or health["mergeable"] == "CONFLICTING" or ci_state(health["checks"]) != "passed":
        return False
    landing = saved_landing(look.engine.store, look.cfg, lambda file: if_written(look.engine.store.root / file))
    if landing.waits_for(run.pr, run, moved_at(look.events).get((run.repo, run.key), ""), look.now):
        return False
    return run.with_you or any(pr["url"] == run.pr and pr["state"] in ("approved", "ready to merge") for pr in look.snapshot["prs"]["items"])


def built_outside(look: Look, name: str, key: str) -> bool:
    """Whether an open PR that no building run holds names the work item in its title."""
    if not (slug := look.slugs.get(name)):
        return False
    held = {pr_key(run.pr) for run in look.runs if delivers(run) and run.pr}
    word = rf"(?<![\w-])(?<!\d\.){re.escape(key.partition(':')[2] or key)}(?![\w-])(?!\.\d)"
    return any(
        pr.get("move") != "done" and owner_repo(pr["url"]) == slug and pr_key(pr["url"]) not in held and re.search(word, str(pr.get("title", "")))
        for pr in look.polled_prs()
    )


def top(look: Look) -> Iterator[str]:
    item, own, run, minutes = top_of(look)
    if not item:
        if any(r.stands in BUSY for r in look.runs) or look.queued():
            yield "No top item is set: `workshop focus --top <repo>/<key>`"
        return
    if own and (own.landed == "merged" or own.merged_by):
        yield f"Top item {item} has landed. Set the next: `workshop focus --top <repo>/<key>`"
        return
    if own and not own.landed:
        if waits_on_person(run, own):
            return
        if run.stands == "working":
            if minutes is not None and minutes > look.limits["top_item"]:
                yield f"Top item {item} is at {step_of(run)['id'] or run.label} and last moved {minutes} minutes ago"
            return
        if run is own and own.stands == "finished" and person_may_merge(look, own):
            return
    if built_outside(look, *item.partition("/")[::2]):
        return
    yield f"Top item {item} has no live run: {' at '.join(filter(None, (own.label, step_of(own)['id']))) if own else 'none started'}"


def red_base(look: Look) -> Iterator[str]:
    bases = {name: look.cfg["repos"][name].get("base", "main") for name in look.slugs}
    reads = {name: look.pool.submit(look.engine.tools.commit_checks, look.slugs[name], base, stored=True) for name, base in bases.items()}
    for name, base in bases.items():
        if red := sorted({c["name"] for c in reads[name].result() if c["state"] in BASE_RED}):
            yield f"{name}: `{base}` is red: {', '.join(red)}"


def snoozed(look: Look, run: Run | None, url: str, held: dict[str, dict[str, Any]]) -> bool:
    """The board snoozes a PR, with its run or without, under its URL, and any other run under its own name."""
    if run and (key := ref(run)) in held and asleep(held[key], change_of(run), look.now):
        return True
    if url not in held:
        return False
    pr = next((item for item in look.snapshot["prs"]["items"] if item["url"] == url), {})
    change = f"{pr.get('state')}|{pr.get('head')}" + (f"|{change_of(run)}" if run else "")
    return asleep(held[url], change, look.now)


def stopped(look: Look) -> Iterator[str | ToolError]:
    aside = yield from put_aside(look, SNOOZED)
    settled = yield from put_aside(look, SETTLED)
    asked = held_up(look.engine.store)
    for run in look.runs:
        key = ref(run)
        if run.stands != "stop" or run.landed or run.on_data or run.hold_reason or key in asked or key in settled or snoozed(look, run, run.pr, aside):
            continue
        since = max((stamp(e["at"]) for e in look.of(run, "stop")), default=run.begun)
        if minutes := look.past(since, "stopped"):
            yield f'{key} has been stopped for {minutes} minutes: `workshop explain {key}`, then `workshop retry {key} "<note>"`'


def working(look: Look) -> Iterator[Run]:
    """The going runs that workshop isn't holding for a usage limit."""
    return (run for run in look.going if not run.resumes_at)


def quiet(look: Look) -> Iterator[str | ToolError]:
    for run in working(look):
        step = step_of(run)
        if step["kind"] != "agent" or step.get("interactive") or run.your_turn or not (run.phase and run.worktree and look.past(run.started_at, "quiet")):
            continue
        folder = transcripts.transcripts(Path(run.worktree))
        logs = list(folder.rglob("*.jsonl"))  # rglob: helpers write under subagents/
        newer = [log for log in logs if log.stat().st_mtime > run.started_at]
        times = sound(folder, lambda: [at for log in newer for entry in transcripts.entries(log) if (at := transcripts.when(entry))])
        if not logs or newer and not times:
            yield ToolError(f"{folder} can't be read: no transcript with a time in it")
        elif minutes := look.past(max([run.started_at, *times]), "quiet"):
            yield f"{ref(run)} has been quiet for {minutes} minutes at {step['id']}: read pane {run.step_pane or run.pane}"


def double(look: Look) -> Iterator[str]:
    live: dict[str, list[str]] = {}
    for run in look.runs:
        if run.pr and run.stands == "working":
            live.setdefault(run.pr, []).append(ref(run))
    for url, names in live.items():
        if len(names) > 1:
            yield f"{' and '.join(names)} both run on {url}, so they may share a worktree"


def clash(look: Look) -> Iterator[str | ToolError]:
    aside = yield from put_aside(look, SNOOZED)
    for url, _, health in look.open_prs():
        runs = look.on(url)
        writing = any(not run.landed and (run.replying and not run.replied or run.stands in BUSY and (run.fixing or delivers(run))) for run in runs)
        if health["mergeable"] != "CONFLICTING" or writing or any(run.stands == "stop" for run in runs):
            continue
        if not any(snoozed(look, run, url, aside) for run in [*runs, None]):
            yield f"{url} clashes with its base: `workshop fix-conflict {url}`"


def held(look: Look) -> Iterator[str]:
    for run in look.runs:
        if run.on_hold and (minutes := look.past(run.held_since, "held")):
            yield f'{ref(run)} has been held for {minutes} minutes on {run.waits_on}: `workshop override {ref(run)} "<note>"` if they share little'


def not_asked(look: Look) -> Iterator[str]:
    for run in look.runs:
        if run.on_hold and step_of(run)["kind"] == "gate":
            yield f"{ref(run)} has a plan for you that is held for {run.waits_on}, so it isn't on your list"


def send_backs(look: Look) -> Iterator[str]:
    for run in look.runs:
        if run.stands == "working" and not look.has_merged(run) and (count := len(look.backs(run))) >= max(look.limits["send_backs"], 1):
            yield f"{ref(run)} was sent back {count} times: ship it, change the design or drop it"


def growing(look: Look) -> Iterator[str | ToolError]:
    for run in look.runs:
        if run.landed or look.has_merged(run) or not (sent := look.backs(run)):
            continue
        by, at = sent[-1]["by"], sent[-1]["at"]
        if sent[-1].get("verdict") == "REJECTED":  # a steer sent it back: focus.md
            continue
        step = next((s for s in run.pipeline["steps"] if s["id"] == by), None)
        if not (step and _sorts_findings(step)) or any(e["what"] in STEERS and e["at"] >= at for e in look.of(run, "intervened")):
            continue
        report = look.engine._report(run, step)
        earlier = look.engine._numbered(report)
        if earlier and (step_of(run)["id"] == by or not report.exists()):  # a new round is writing over it
            report = earlier[max(earlier)]
        found = findings(report.read_text(encoding="utf-8", errors="replace")) if report.exists() else None
        if found is None:
            yield ToolError(f"{ref(run)}, as {report.name} has no findings to read")
        elif (count := sum(f["kind"] in ("blocking", "needs you") for f in found)) >= max(look.limits["growing"], 1):
            yield f"{ref(run)}: {by} sent it back with {count} blocking faults. Change the design, don't patch each one"


def rework(look: Look) -> Iterator[str]:
    count = sum(bool(came_back(e)) and look.now - stamp(e["at"]) <= 3600 for e in look.events)
    if count > look.limits["rework"]:
        yield f"{count} send-backs in the last hour: find what they share before you start more"


def slow_step(look: Look) -> Iterator[str]:
    for run in working(look):
        step = step_of(run)
        if step["kind"] == "agent" and not (step.get("read_only") or step.get("interactive")) and run.phase and (minutes := look.past(run.started_at, "slow_step")):
            yield f"{ref(run)} has been at {step['id']} for {minutes} minutes: check what it is stuck on"


def cap(look: Look) -> Iterator[str]:
    if len(look.going) > look.cap:
        yield f"{len(look.going)} runs are going, over max_active of {look.cap}"


def load_high(look: Look) -> Iterator[str]:
    if (now := os.getloadavg()[0]) > (cores := os.cpu_count() or 1):
        yield f"Load is {now:.1f} on {cores} cores: start nothing more"


def early(look: Look) -> Iterator[str]:
    for url, name, health in look.open_prs():
        if look.passed(url, name, health["head"]) and look.checking(url):
            yield f"{url} has a pass, but another review or fix of it still runs: wait before you ask or merge"


def ready(look: Look) -> Iterator[str]:
    for url, name, health in look.open_prs():
        at = look.passed(url, name, health["head"])
        if at and health["mergeable"] != "CONFLICTING" and not look.checking(url) and ci_state(health["checks"]) == "passed" and look.past(max(at, health["checks_done"] if "checks_done" in health else look.engine.tools.checks_done(url)), "ready"):
            yield f"{url} is checked and green but not merged: `workshop merge {url} {health['head']}`"


def unreviewed(look: Look) -> Iterator[str | ToolError]:
    aside = yield from put_aside(look, SNOOZED)
    judged = if_written(look.engine.store.root / VERDICTS, lambda found: dict(found["prs"].items()))
    for url, verdict in judged.items():
        runs = look.on(url)
        landed = not any(delivers(run) and not (run.landed or run.merged_by) for run in runs)
        if verdict["kind"] != "leave" or verdict["why"] not in UNREVIEWED or landed:
            continue
        if not any(snoozed(look, run, url, aside) for run in [*runs, None]):
            yield f"{url} is left to you, as {verdict['why']}: read it, then `workshop merge {url}`"


def not_installed(look: Look) -> Iterator[str]:
    if titles := updates.missing(updates.CHECKOUT, updates.since(look.engine.store, updates.CHECKOUT)):
        why = install.reason(look.engine.store, look.cfg)
        yield f"{len(titles)} merged commits of workshop aren't installed: `workshop update`{f'. {why}' if why else ''}"


def version(text: Any) -> tuple[int, ...]:
    """Empty for what isn't a version, such as a commit id."""
    parts = str(text or "").split(".")
    return tuple(map(int, parts)) if len(parts) > 1 and all(part.isdigit() for part in parts) else ()


def host_of(url: str) -> str | None:
    """The host of a git URL, the `git@host:owner/name` form too."""
    return urlparse(url if "://" in url else "ssh://" + url.replace(":", "/", 1)).hostname


def old_plugins(look: Look) -> Iterator[str]:
    home = transcripts.claude_config() / "plugins"
    installed_at, markets_at = home / "installed_plugins.json", home / "known_marketplaces.json"
    installed = if_written(installed_at, lambda found: dict(found["plugins"].items()))
    markets = (loaded if installed else if_written)(markets_at, lambda found: {market: dict(entry["source"].items()) for market, entry in found.items()})
    for name, slug in look.slugs.items():
        repo = look.cfg["repos"][name]
        path = Path(repo["path"]).expanduser()
        ours = [market for market, source in markets.items() if source.get("repo") == slug or source.get("path") == str(path) or host_of(url := source.get("url", "")) in ("github.com", "www.github.com", "ssh.github.com") and slug_of(url) == slug]
        if not ours:
            continue
        base = repo.get("base", "main")
        sh("git", "fetch", "--quiet", "origin", base, cwd=path, timeout=60)

        def read(file: str) -> dict[str, Any]:
            there = sh("git", "ls-tree", "--name-only", f"origin/{base}", file, cwd=path).strip()
            return json.loads(sh("git", "show", f"origin/{base}:{file}", cwd=path)) if there else {}

        for plugin in sound(f"{path}: origin/{base}", lambda: read(".claude-plugin/marketplace.json")["plugins"]):
            source = plugin.get("source")
            manifest = read(f"{source.removeprefix('./').rstrip('/')}/.claude-plugin/plugin.json".lstrip("/")) if isinstance(source, str) else {}
            latest = manifest.get("version") or plugin.get("version")
            for market in ours:
                for entry in installed.get(f"{plugin['name']}@{market}", []):
                    if version(entry.get("version")) and version(latest) > version(entry["version"]):
                        yield f"Plugin {plugin['name']} {latest} is merged, and {entry['version']} is installed: `claude plugin update {plugin['name']}@{market}`"


def unlabelled(look: Look) -> Iterator[str]:
    for name, key in look.queued():
        if needs_labels(look.cfg["repos"][name], key) and (why := prepare_source(look.cfg, name).lacks(key)):
            yield f"{name}/{key} is queued but {why}"


def queue(look: Look) -> Iterator[str]:
    waiting = len(look.queued())
    if waiting and waiting + len(look.going) > look.cap:
        yield f"{waiting} queued work items start by themselves: with {len(look.going)} runs going, over max_active of {look.cap}"


def free_slot(look: Look) -> Iterator[str]:
    if len(look.going) < look.cap and not look.queued() and os.getloadavg()[0] < 0.75 * (os.cpu_count() or 1):
        if any(item["column"] != "queued" and not look.engine.store.exists(name, item["key"]) for name, item in look.items()):
            yield "A slot is free and nothing is queued: compare what the next work item changes with what is running, then start it"


# Worst first, which focus.md repeats. Each with what it can't tell when a read fails.
CHECKS: tuple[tuple[Callable[[Look], Iterator[str | ToolError]], str], ...] = (
    (top, "where the top item is"), (red_base, "whether a base branch is red"), (stopped, "which runs are stopped"),
    (quiet, "which runs are quiet"), (double, "whether two runs share a PR"), (clash, "which PRs clash"),
    (held, "which runs are held"), (not_asked, "which plans are off your list"),
    (send_backs, "which runs were sent back"), (growing, "whether a review's faults grow"), (rework, "how much rework there is"),
    (slow_step, "which steps are slow"), (cap, "how many runs are going"), (load_high, "how high the load is"),
    (early, "which passes came early"), (ready, "which PRs are ready to land"), (unreviewed, "which PRs lack a review"), (not_installed, "whether workshop is installed"),
    (old_plugins, "whether the plugins are installed"), (unlabelled, "which queued work items lack labels"),
    (queue, "what starts by itself"), (free_slot, "whether a slot is free"),
)


def one(look: Look, check: Callable[[Look], Iterator[str | ToolError]]) -> tuple[list[str], list[str]]:
    """What the check found, and why it couldn't tell the rest."""
    found: list[str] = []
    unread: list[str] = []
    try:
        for said in check(look):
            (unread if isinstance(said, ToolError) else found).append(str(said))
    except BROKEN as failed:
        unread.append(str(failed))
    return found, unread


def report(engine: Engine, cfg: dict[str, Any]) -> dict[str, Any]:
    # A pool of its own for PR reads, as checks waiting on them would fill a shared one.
    with ThreadPoolExecutor(8) as reads, ThreadPoolExecutor(len(CHECKS)) as checks:
        look = Look(engine, cfg, reads)
        for source in ("runs", "going", "events", "snapshot", "slugs", "healths"):  # once, not once in each thread that asks first
            with suppress(*BROKEN):  # each check that asks for it reads again, and says it can't tell
                getattr(look, source)
        lines: list[dict[str, Any]] = []
        unread: dict[str, dict[str, Any]] = {}  # one line for each failure, however many checks it cost
        for (check, cannot), (found, why) in zip(CHECKS, checks.map(lambda pair: one(look, pair[0]), CHECKS)):
            lines += [{"check": check.__name__, "text": text, "unread": False} for text in found]
            for reason in why:
                if reason not in unread:
                    lines.append(unread.setdefault(reason, {"check": check.__name__, "text": [], "unread": True}))
                unread[reason]["text"].append(cannot)
        for why, line in unread.items():
            line["text"] = f"Can't tell {', '.join(line['text'])}: {why}"
        try:
            item, _, run, minutes = top_of(look)
        except BROKEN:  # the `top` check has said so
            item, run, minutes = "", None, None
    return {"top": {"item": item, "step": step_of(run)["id"] if run else "", "minutes": minutes} if item else None, "lines": lines}


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> int | None:
    words = argv[1:]
    if len(words) == 2 and words[0] == "--top":
        name, _, key = words[1].partition("/")
        if name not in cfg["repos"] or not key:
            raise ToolError(f"Name the work item as <repo>/<key>, with a repo from {', '.join(cfg['repos'])}.")
        locked(lambda: (engine.store.write(TOP, {"item": words[1]}), print(f"The top item is {words[1]}.")))
    elif words in ([], ["--json"]):
        found = report(engine, cfg)
        print(json.dumps(found) if words else "\n".join(line["text"] for line in found["lines"]) or "Nothing neglected")
    else:
        raise ToolError("Usage: workshop focus [--json] | focus --top <repo>/<key>")
    return None


COMMANDS = {"focus": Command("focus [--json] [--top <repo>/<key>]", 0, command)}
