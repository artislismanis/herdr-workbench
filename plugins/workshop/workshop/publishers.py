"""Publishers post an approved analysis report somewhere other than its work item, and each gives back one link. They are `[[publishers]]` tables in config, each with a name and a command, an agent or `lead = true`."""

import json
import os
import re
import shutil
from pathlib import Path
from collections.abc import Callable
from typing import Any

from .engine_base import PLACES
from .pipeline import contract_text, state_root
from .shell import ToolError, run
from .tools import CHAT_TIMEOUT

KEYS = {"name", "command", "agent", "lead", "tools", "model", "max_usd"}
WAYS = ("command", "agent", "lead")
MODEL = "claude-sonnet-5-5"
MAX_USD = 1.0
COMMAND_SECONDS = 120
LINKS = "links.json"  # in the run folder: each place a report went, with its publisher and link
PAGE = "page"  # in the run folder: the page a lead publisher puts out, with its index.html
ADDRESS = re.compile(r"https?://\S+")
DELETES = re.compile(r"delete|remove|archive|trash|destroy|purge", re.IGNORECASE)  # tool names a publisher has no use for


def publishers(cfg: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """The publishers that can run, by name, and why each of the others can't."""
    listed = cfg.get("publishers", [])
    if not isinstance(listed, list):
        return {}, {"publishers": "write each one as a [[publishers]] table"}
    found: dict[str, dict[str, Any]] = {}
    bad: dict[str, str] = {}
    for number, raw in enumerate(listed, 1):
        name = raw.get("name") if isinstance(raw, dict) else None
        why = _wrong(raw) if isinstance(name, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) else "needs a name of lower-case letters, digits and hyphens"
        if not why and name in found:
            why = "another publisher has its name"
        if why:
            bad[name if isinstance(name, str) and name else f"#{number}"] = why
        else:
            found[name] = raw
    return found, bad


def _wrong(raw: dict[str, Any]) -> str:
    if unknown := sorted(set(raw) - KEYS):
        return f"unknown keys {unknown}"
    if sum(way in raw for way in WAYS) != 1:
        return "needs one of command, agent and lead = true, and only one"
    if "lead" in raw:
        return "" if raw["lead"] is True else "lead is true, or left out"
    if "command" in raw:
        command = raw["command"]
        if not (isinstance(command, list) and command and all(isinstance(part, str) for part in command) and command[0].startswith(("/", "~"))):
            return "command is a list, a full or ~ path first"
        return ""
    if not isinstance(raw["agent"], str) or not raw["agent"].strip():
        return "agent is what it does, as text"
    tools = raw.get("tools")
    if not (isinstance(tools, list) and tools and all(isinstance(t, str) and t for t in tools)):
        return "an agent needs tools, a list of tool names"
    return ""


def warnings(publisher: dict[str, Any], state: Path | None = None) -> str:
    """What doctor says of a publisher set up right: a command it can't run, an agent with tools that can delete, or no Principal to publish from."""
    if "lead" in publisher:
        ready = ((state or state_root()) / "lead" / "CLAUDE.md").exists()  # written as the tab opens
        return "" if ready else f"warning: {publisher['name']} publishes from the Principal, which has never been opened here. Run `workshop lead`"
    if "command" in publisher:
        path = Path(publisher["command"][0]).expanduser()
        return "" if os.access(path, os.X_OK) else f"{path} isn't there, or can't run"
    if risky := [tool for tool in publisher["tools"] if DELETES.search(tool)]:
        return f"warning: its tools can delete: {', '.join(risky)}. A publisher needs only to create"
    return "" if shutil.which("claude") else "claude isn't on PATH"


def link_in(text: str) -> str:
    found = [line.strip() for line in text.splitlines() if line.strip()]
    if not found or not ADDRESS.fullmatch(found[-1]):
        raise ToolError(f"gave no link: {text.strip()[-200:]!r}")
    return found[-1]


def name_of(place: str) -> str:
    return place.partition(":")[0].strip()


def links_of(files: Path) -> list[dict[str, str]]:
    kept = files / LINKS
    return json.loads(kept.read_text(encoding="utf-8")) if kept.exists() else []


def add_link(files: Path, place: str, link: str) -> None:
    (files / LINKS).write_text(json.dumps([*links_of(files), {"place": place, "publisher": name_of(place), "link": link}], indent=2), encoding="utf-8")


def unposted(files: Path) -> list[str]:
    """The places you confirmed that have no link yet, in order."""
    places = (files / PLACES).read_text(encoding="utf-8").splitlines() if (files / PLACES).exists() else []
    posted = [found["place"] for found in links_of(files)]
    return [place for place in places if place.strip() and place not in posted]


def for_lead(places: list[str], known: dict[str, dict[str, Any]]) -> list[str]:
    return [place for place in places if known.get(name_of(place), {}).get("lead")]


def forget_lead_links(files: Path, known: dict[str, dict[str, Any]]) -> None:
    """A new report has a new page, so the link to the old one goes."""
    links = links_of(files)
    kept = [found for found in links if not for_lead([found["place"]], known)]
    if kept != links:
        (files / LINKS).write_text(json.dumps(kept, indent=2), encoding="utf-8")


def publish(tools: Any, publisher: dict[str, Any], report: Path, where: str, spent: Callable[[dict[str, Any]], None], tags: dict[str, str] | None = None) -> str:
    """Posts the report to one place, and returns its link. An agent's spend goes to spent as soon as it ends, as a missing link loses none of it."""
    if "command" in publisher:
        argv = [str(Path(publisher["command"][0]).expanduser()), *publisher["command"][1:]]
        return link_in(run(*argv, stdin=f"{report}\n", env=os.environ | {"WORKSHOP_PLACE": where}, timeout=COMMAND_SECONDS))
    # The report goes in the prompt, as a call with no folder to read can't open the run's.
    prompt = contract_text("publish.md").format(task=publisher["agent"].strip(), where=where or "where the task says", report=report.read_text(encoding="utf-8"))
    reply = tools.claude(prompt, publisher.get("model", MODEL), publisher["tools"], timeout=CHAT_TIMEOUT * 5, max_usd=publisher.get("max_usd", MAX_USD), writes=True, tags=tags)
    spent(reply)
    return link_in(reply["result"])
