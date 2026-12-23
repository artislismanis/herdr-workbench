"""What the Lead is neglecting, worst first, read from the runs, the logs and GitHub. It changes nothing but the top item. See focus.md."""

import json
import os
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from functools import cached_property
from pathlib import Path
from typing import Any

from .. import transcripts, updates
from ..backlog import github_repo
from ..basewatch import BASE_RED
from ..boardview import change_of
from ..engine import Engine
from ..engine_base import STOPS, _sorts_findings, bare, ci_state, delivers, files_of, shared
from ..launch import being_prepared, prepare_source, running
from ..pipeline import whole
from ..review import findings
from ..settle import asleep, load
from ..shell import ToolError, run as sh
from ..sources import needs_labels
from ..store import SNAPSHOT, Run, stamp
from ..tools import owner_repo
from . import Command

TOP = "top.json"  # {"item": "repo/key"}. focus.json is the board's
# Minutes, but for the counts `send_backs`, `rework` and `growing`, and `small_diff` in changed lines
DEFAULTS = {"send_backs": 2, "quiet": 15, "held": 10, "stopped": 10, "top_item": 10, "slow_step": 30, "ready": 5, "rework": 6, "growing": 6, "small_diff": 20}
MOVES = ("claimed", "step", "sent_back", "passed", "answered", "approved", "finished", "intervened")
STEERS = ("answer", "retry", "pass", "reject", "override", "talk")
BUSY = ("running", "waiting")


def check_settings(table: Any) -> str:
    if not isinstance(table, dict):
        return "[focus] must be a table"
    bad = next((key for key, value in table.items() if key not in DEFAULTS or not whole(value, 0)), "")
    return f"focus.{bad} must be one of {', '.join(DEFAULTS)}, as a whole number of 0 or more" if bad else ""


def ref(run: Run) -> str:
    return f"{run.repo}/{run.key}"


def step_of(run: Run) -> dict[str, Any]:
    return run.current or {"id": "", "kind": ""}


class Look:
    """What the checks share, each read once. A read that fails raises again in every check that asks for it."""

    def __init__(self, engine: Engine, cfg: dict[str, Any], pool: ThreadPoolExecutor) -> None:
        self.engine, self.cfg, self.pool, self.now = engine, cfg, pool, engine.clock()
        self.limits = DEFAULTS | cfg.get("focus", {})
        self.cap = cfg.get("max_active", 2)
        self._health: dict[str, Future] = {}

    def past(self, since: float, limit: str) -> int:
        """The whole minutes since then, once over the limit, else 0."""
        minutes = int((self.now - since) / 60)
        return minutes if minutes > self.limits[limit] else 0

    @cached_property
    def runs(self) -> list[Run]:
        return self.engine.store.all()

    @cached_property
    def going(self) -> list[Run]:
        return running(self.engine)

    @cached_property
    def events(self) -> list[dict[str, Any]]:
        return self.engine.store.history()

    def of(self, run: Run, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["type"] == kind and (e["repo"], e["key"]) == (run.repo, run.key) and stamp(e["at"]) >= int(run.begun)]

    @cached_property
    def snapshot(self) -> dict[str, Any]:
        return self.engine.store.read(SNAPSHOT)

    def items(self) -> Iterator[tuple[str, dict[str, Any]]]:
        """Each open ticket of a repo in the config, from the last poll."""
        for name in self.cfg["repos"]:
            polled = self.snapshot.get("repos", {}).get(name, {})
            if polled.get("error"):
                raise ToolError(f"the last poll of {name} failed: {polled['error']}")
            yield from ((name, item) for item in polled.get("items", []))

    def queued(self) -> list[tuple[str, str]]:
        return [(name, item["key"]) for name, item in self.items() if item["column"] == "queued" and not self.engine.store.exists(name, item["key"]) and not being_prepared(self.engine, name, item["key"])]

    @cached_property
    def slugs(self) -> dict[str, str]:
        """owner/name of each repo in the config that has a GitHub checkout, by its name."""
        found = {name: github_repo(Path(repo["path"]).expanduser()) for name, repo in self.cfg["repos"].items() if repo.get("path")}
        return {name: slug for name, slug in found.items() if slug}

    @cached_property
    def prs(self) -> dict[str, str]:
        """Your open PRs and those of unlanded runs, by URL, each with its repo's name in the config."""
        polled = self.snapshot.get("prs", {})
        if polled.get("error"):
            raise ToolError(f"the last poll of pull requests failed: {polled['error']}")
        found = {run.pr: run.repo for run in self.runs if run.pr and delivers(run) and not (run.landed or run.merged_by)}
        names = {slug: name for name, slug in self.slugs.items()}
        for item in polled.get("items", []):
            if item.get("mine") and item.get("move") != "done" and (name := names.get(owner_repo(item["url"]))):  # [prs] search can reach past your config
                found.setdefault(item["url"], name)
        return found

    def open_prs(self) -> Iterator[tuple[str, str, dict[str, Any]]]:
        """Each open PR's URL, repo and health, read side by side."""
        for url in self.prs:
            if url not in self._health:
                self._health[url] = self.pool.submit(self.engine.tools.health, url)
        for url, name in self.prs.items():
            if (health := self._health[url].result())["state"] == "OPEN":
                yield url, name, health

    def on(self, url: str) -> list[Run]:
        return [run for run in self.runs if run.pr == url]

    def passed(self, url: str, name: str, head: str) -> float:
        """When the latest independent review of the PR passed this very commit, else 0."""
        key = f"rev-{url.rstrip('/').rsplit('/', 1)[-1]}"
        latest = next((e for e in reversed(self.events) if e["type"] == "independent_verdict" and (e["repo"], e["key"]) == (name, key)), None)
        return stamp(latest["at"]) if latest and (latest["verdict"], latest["head"]) == ("PASS", head) else 0.0

    def checking(self, url: str) -> bool:
        """Whether a review or a fix of the PR still runs, the run's own rework among them."""
        return any(run.status == "running" and (run.independent or run.reviewing or run.replying or run.fixing or run.resolving or delivers(run) and step_of(run)["kind"] not in ("ci", "copilot")) for run in self.on(url))


def top_of(look: Look) -> tuple[str, Run | None, int | None]:
    """The top item, its run and the minutes since it last moved."""
    item = look.engine.store.read(TOP).get("item", "")
    name, _, key = item.partition("/")
    found = next((run for k in (key, f"prep-{key}") for run in look.runs if (run.repo, run.key) == (name, k)), None)
    moved = max((stamp(e["at"]) for e in look.events if found and e["type"] in MOVES and (e["repo"], e["key"]) == (found.repo, found.key)), default=0.0)
    return item, found, int((look.now - moved) / 60) if moved else None


def top(look: Look) -> Iterator[str]:
    item, run, minutes = top_of(look)
    if not item:
        if any(r.status == "running" for r in look.runs) or look.queued():
            yield "No top item is set: `workshop focus --top <repo>/<key>`"
    elif run and (run.landed == "merged" or run.merged_by):
        yield f"Top item {item} has landed. Set the next: `workshop focus --top <repo>/<key>`"
    elif not run or run.status not in BUSY or run.landed:
        yield f"Top item {item} has no live run: {f'{run.label} at {step_of(run)['id']}' if run else 'none started'}"
    elif minutes is not None and minutes > look.limits["top_item"]:
        yield f"Top item {item} is at {step_of(run)['id'] or run.label} and last moved {minutes} minutes ago"


def red_base(look: Look) -> Iterator[str]:
    bases = {name: look.cfg["repos"][name].get("base", "main") for name in look.slugs}
    reads = {name: look.pool.submit(look.engine.tools.commit_checks, look.slugs[name], base) for name, base in bases.items()}
    for name, base in bases.items():
        if red := sorted({c["name"] for c in reads[name].result() if c["state"] in BASE_RED}):
            yield f"{name}: `{base}` is red: {', '.join(red)}"


def snoozed(look: Look, run: Run, held: dict[str, dict[str, Any]]) -> bool:
    """The board snoozes a run with a PR under the PR's URL, and any other under its own name."""
    if (key := ref(run)) in held and asleep(held[key], change_of(run), look.now):
        return True
    if run.pr not in held:
        return False
    pr = next((item for item in look.snapshot.get("prs", {}).get("items", []) if item["url"] == run.pr), {})
    return asleep(held[run.pr], f"{pr.get('state')}|{pr.get('head')}|{change_of(run)}", look.now)


def stopped(look: Look) -> Iterator[str]:
    hold = load(look.engine.store)
    for run in look.runs:
        key = ref(run)
        if run.status != "parked" or run.landed or run.on_data or key in hold.settled or snoozed(look, run, hold.snoozed):
            continue
        since = max((stamp(e["at"]) for e in look.of(run, "parked")), default=run.begun)
        if minutes := look.past(since, "stopped"):
            yield f'{key} has been stopped for {minutes} minutes: `workshop explain {key}`, then `workshop retry {key} "<note>"`'


def quiet(look: Look) -> Iterator[str]:
    for run in look.going:
        step = step_of(run)
        if step["kind"] != "agent" or step.get("interactive") or run.your_turn or not (run.phase and run.worktree):
            continue
        newest = run.started_at
        for log in transcripts.transcripts(Path(run.worktree)).rglob("*.jsonl"):  # rglob: helpers write under subagents/
            if log.stat().st_mtime > newest:
                newest = max([newest, *(at for entry in transcripts.entries(log) if (at := transcripts.when(entry)))])
        if minutes := look.past(newest, "quiet"):
            yield f"{ref(run)} has been quiet for {minutes} minutes at {step['id']}: read pane {run.step_pane or run.pane}"


def double(look: Look) -> Iterator[str]:
    live: dict[str, list[str]] = {}
    for run in look.runs:
        if run.pr and run.status == "running":
            live.setdefault(run.pr, []).append(ref(run))
    for url, names in live.items():
        if len(names) > 1:
            yield f"{' and '.join(names)} both run on {url}, so they may share a worktree"


def clash(look: Look) -> Iterator[str]:
    for url, _, health in look.open_prs():
        clearing = any(run.status in BUSY and (run.fixing or run.resolving or delivers(run) and (step_of(run)["kind"] == "ci" or step_of(run)["id"] in ("restack", "fix-conflict"))) for run in look.on(url))
        if health["mergeable"] == "CONFLICTING" and not clearing:
            yield f"{url} clashes with its base: `workshop fix-conflict {url}`"


def held(look: Look) -> Iterator[str]:
    for run in look.runs:
        if run.on_hold and (minutes := look.past(run.held_since, "held")):
            yield f'{ref(run)} has been held for {minutes} minutes on {run.waits_on}: `workshop pass {ref(run)} "<note>"` if they share little'


def not_asked(look: Look) -> Iterator[str]:
    for run in look.runs:
        if run.on_hold and step_of(run)["kind"] == "gate":
            yield f"{ref(run)} has a plan for you that is held for {run.waits_on}, so it isn't on your list"


def small_diff(look: Look) -> Iterator[str]:
    for run in look.runs:
        if not (run.on_hold and look.engine.store.exists(run.repo, run.waits_on)):
            continue
        other = look.engine.store.load(run.repo, run.waits_on)
        since = f"origin/{other.base}"
        if not other.worktree or not int(sh("git", "-C", other.worktree, "rev-list", "--count", f"{since}..HEAD")):
            continue
        changed = sh("git", "-C", other.worktree, "diff", "--name-only", f"{since}...HEAD").splitlines()
        # Not `sharing`, which saves what it reads, and only the tick holds the lock for that.
        if not (path := shared(files_of(look.engine.store, run), files_of(look.engine.store, other) + changed)):
            continue
        stats = sh("git", "-C", other.worktree, "diff", "--numstat", f"{since}...HEAD", "--", bare(path).split("#")[0]).splitlines()
        lines = sum(int(n) if n.isdigit() else look.limits["small_diff"] + 1 for row in stats for n in row.split("\t")[:2])
        if lines <= look.limits["small_diff"]:
            yield f"{ref(run)} is held for {path}, where {run.waits_on} has changed {lines} lines"


def send_backs(look: Look) -> Iterator[str]:
    for run in look.runs:
        if run.status == "running" and (count := len(look.of(run, "sent_back"))) >= max(look.limits["send_backs"], 1):
            yield f"{ref(run)} was sent back {count} times: ship it, change the design or drop it"


def growing(look: Look) -> Iterator[str]:
    unread = []
    for run in look.runs:
        if run.landed or not (sent := look.of(run, "sent_back")):
            continue
        by, at = sent[-1]["by"], sent[-1]["at"]
        step = next((s for s in run.pipeline["steps"] if s["id"] == by), None)
        if not (step and _sorts_findings(step)) or any(e["what"] in STEERS and e["at"] >= at for e in look.of(run, "intervened")):
            continue
        report = look.engine._report(run, step)
        earlier = look.engine._numbered(report)
        if earlier and (step_of(run)["id"] == by or not report.exists()):  # a new round is writing over it
            report = earlier[max(earlier)]
        found = findings(report.read_text(encoding="utf-8", errors="replace")) if report.exists() else None
        if found is None:
            unread.append(f"{ref(run)}, as {report.name} has no findings to read")
        elif (count := sum(f["kind"] in ("blocking", "needs you") for f in found)) >= max(look.limits["growing"], 1):
            yield f"{ref(run)}: {by} sent it back with {count} blocking faults. Change the design, don't patch each one"
    if unread:
        raise ToolError("; ".join(unread))


def rework(look: Look) -> Iterator[str]:
    count = sum(e["type"] == "sent_back" and look.now - stamp(e["at"]) <= 3600 for e in look.events)
    if count > look.limits["rework"]:
        yield f"{count} send-backs in the last hour: find what they share before you start more"


def slow_step(look: Look) -> Iterator[str]:
    for run in look.going:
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
        if at and not look.checking(url) and ci_state(health["checks"]) == "passed" and look.past(max(at, look.engine.tools.checks_done(url)), "ready"):
            yield f"{url} is checked and green but not merged: `workshop merge {url}`"


def not_installed(look: Look) -> Iterator[str]:
    if titles := updates.missing(updates.CHECKOUT, updates.since(look.engine.store, updates.CHECKOUT)):
        yield f"{len(titles)} merged commits of workshop aren't installed: `workshop update`"


def version(text: Any) -> tuple[int, ...]:
    """Empty for what isn't a version, such as a commit id."""
    parts = str(text or "").split(".")
    return tuple(map(int, parts)) if len(parts) > 1 and all(part.isdigit() for part in parts) else ()


def old_plugins(look: Look) -> Iterator[str]:
    home = transcripts.claude_config() / "plugins"
    if not (home / "installed_plugins.json").exists():
        return
    installed = json.loads((home / "installed_plugins.json").read_text(encoding="utf-8"))["plugins"]
    markets = json.loads((home / "known_marketplaces.json").read_text(encoding="utf-8"))
    for name, slug in look.slugs.items():
        repo = look.cfg["repos"][name]
        path = Path(repo["path"]).expanduser()
        if not (ours := [market for market, found in markets.items() if found["source"].get("repo") == slug or found["source"].get("path") == str(path)]):
            continue
        base = repo.get("base", "main")
        sh("git", "fetch", "--quiet", "origin", base, cwd=path, timeout=60)

        def read(file: str) -> dict[str, Any]:
            there = sh("git", "ls-tree", "--name-only", f"origin/{base}", file, cwd=path).strip()
            return json.loads(sh("git", "show", f"origin/{base}:{file}", cwd=path)) if there else {}

        for plugin in read(".claude-plugin/marketplace.json").get("plugins", []):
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
        yield f"{waiting} queued tickets start by themselves: with {len(look.going)} runs going, over max_active of {look.cap}"


def free_slot(look: Look) -> Iterator[str]:
    if len(look.going) < look.cap and not look.queued() and os.getloadavg()[0] < 0.75 * (os.cpu_count() or 1):
        if any(item["column"] != "queued" and not look.engine.store.exists(name, item["key"]) for name, item in look.items()):
            yield "A slot is free and nothing is queued: compare what the next ticket changes with what is running, then start it"


# Worst first, which focus.md repeats. Each with what it can't tell when a read fails.
CHECKS: tuple[tuple[Callable[[Look], Iterator[str]], str], ...] = (
    (top, "where the top item is"), (red_base, "whether a base branch is red"), (stopped, "which runs are stopped"),
    (quiet, "which runs are quiet"), (double, "whether two runs share a PR"), (clash, "which PRs clash"),
    (held, "which runs are held"), (not_asked, "which plans are off your list"), (small_diff, "how much a held run really shares"),
    (send_backs, "which runs were sent back"), (growing, "whether a review's faults grow"), (rework, "how much rework there is"),
    (slow_step, "which steps are slow"), (cap, "how many runs are going"), (load_high, "how high the load is"),
    (early, "which passes came early"), (ready, "which PRs are ready to land"), (not_installed, "whether workshop is installed"),
    (old_plugins, "whether the plugins are installed"), (unlabelled, "which queued tickets lack labels"),
    (queue, "what starts by itself"), (free_slot, "whether a slot is free"),
)


def one(look: Look, check: Callable[[Look], Iterator[str]], cannot: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    try:
        for text in check(look):
            found.append({"check": check.__name__, "text": text, "unread": False})
    except STOPS as failed:
        found.append({"check": check.__name__, "text": f"Can't tell {cannot}: {failed}", "unread": True})
    return found


def report(engine: Engine, cfg: dict[str, Any]) -> dict[str, Any]:
    # A pool of its own for PR reads, as checks waiting on them would fill a shared one.
    with ThreadPoolExecutor(8) as reads, ThreadPoolExecutor(len(CHECKS)) as checks:
        look = Look(engine, cfg, reads)
        for shared in ("runs", "going", "events", "snapshot", "slugs"):  # once, not once in each thread that asks first
            with suppress(*STOPS):  # each check that asks for it reads again, and says it can't tell
                getattr(look, shared)
        lines = [line for found in checks.map(lambda pair: one(look, *pair), CHECKS) for line in found]
        try:
            item, run, minutes = top_of(look)
        except STOPS:  # the `top` check has said so
            item, run, minutes = "", None, None
    return {"top": {"item": item, "step": step_of(run)["id"] if run else "", "minutes": minutes} if item else None, "lines": lines}


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> int | None:
    words = argv[1:]
    if len(words) == 2 and words[0] == "--top":
        name, _, key = words[1].partition("/")
        if name not in cfg["repos"] or not key:
            raise ToolError(f"Name the ticket as <repo>/<key>, with a repo from {', '.join(cfg['repos'])}.")
        locked(lambda: (engine.store.write(TOP, {"item": words[1]}), print(f"The top item is {words[1]}.")))
    elif words in ([], ["--json"]):
        found = report(engine, cfg)
        print(json.dumps(found) if words else "\n".join(line["text"] for line in found["lines"]) or "Nothing neglected")
    else:
        raise ToolError("Usage: workshop focus [--json] | focus --top <repo>/<key>")
    return None


COMMANDS = {"focus": Command("focus [--json] [--top <repo>/<key>]", 0, command)}
