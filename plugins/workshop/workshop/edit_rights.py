"""What a diff to protected files does to the rights of an agent, by plain code. See features/protected_edit.md."""

import base64
import json
import re
import stat
from collections import Counter
from collections.abc import Callable, Iterator
from functools import partial
from itertools import zip_longest
from typing import Any

ADDS, MODE, LIMIT = "Adds a right:", "Changes the permission mode:", "Takes away a limit:"
NEW_HOOK, HOOK, NO_HOOK = "Adds a hook:", "Changes a hook:", "Takes away a hook:"
NEW_SERVER, SERVER, SERVER_ON = "Adds an MCP server:", "Changes an MCP server:", "Turns on an MCP server:"
RUNS, PLUGIN, TOP = "Sets a command that Claude Code runs:", "Turns on a plugin:", "Changes the top of a file:"
NEW_SCRIPT, SCRIPT, OTHER, UNREAD = "Adds a script:", "Changes a script:", "Changes another setting:", "Can't read:"
NONE = "Workshop found no change to an agent's rights."
GONE = ", which the diff takes out"
COMMANDS = ("apiKeyHelper", "awsAuthRefresh", "awsCredentialExport", "customHeadersHelper", "fileSuggestion", "gcpAuthRefresh", "otelHeadersHelper", "statusLine", "subagentStatusLine")
FIELDS = ("tools", "disallowedtools", "allowedtools", "permissionmode", "mcpservers", "hooks", "shell", "memory")  # as `_top` spells them. `memory` gives an agent Read, Write and Edit
DATA = (".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".png", ".jpg", ".svg", ".gitignore")
PLUGIN_FILES = ("plugin.json", "marketplace.json", "hooks.json", "monitors.json", ".lsp.json")
KEY = re.compile(r"([A-Za-z][\w-]*):(?: +(.*?))? *", re.ASCII)
VALUE = re.compile(r"""("(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|\[.*\]|\{.*\}|[^\s"'\[{&*!%@`#].*?|)(?:(?:^| +)#.*)?""")
EMPTY = re.compile(r"""(?:""|''|null|~|[|>][-+\d]*)?""", re.IGNORECASE)
SHELL = [re.compile(form, re.MULTILINE | re.DOTALL) for form in (r"(?<![^\s\ufeff])(?=!`([^`]+)`)", r"(?=```!(.*?)(?:```|\Z))", r"^(?=[ \t]*~~~+!(.*?)(?:^[ \t]*~~~|\Z))")]  # each match is empty, so no mark hides another
MARKS = ("!`", "```!")  # the marks of the first two forms

Found = Iterator[tuple[str, str, str]]  # a label, what changed, and words for after the file's name


class Unread(ValueError):
    """The file isn't in a form this reads."""


def rights(files: dict[str, list[list[Any]]]) -> list[tuple[str, str]]:
    """Each change as its label and its line. `files` holds each file before and after, as a yes writes it."""
    found = []
    for path, (old, new) in files.items():
        for part in _parts(path, old, new) if old != new else []:
            try:
                for label, what, tail in part():
                    found.append((label, f"{label} {what} in `{path}`{tail}" if what else f"{label} `{path}`{tail}"))
            except (ValueError, RecursionError):
                found.append((UNREAD, f"{UNREAD} `{path}`, so look for its rights in the diff"))
    return list(dict.fromkeys(found))


def counted(found: list[tuple[str, str]]) -> str:
    return " ".join(f"{label} {count}." for label, count in Counter(label for label, _ in found).items()) or NONE


def _parts(path: str, old: list[Any], new: list[Any]) -> list[Callable[[], Found]]:
    *folders, name = path.split("/")
    if name == ".mcp.json" or name == "settings.json" and folders[-1:] == [".claude"]:
        was, now = _settings(old), _settings(new)
        own = {"mcpServers": _servers} if name == ".mcp.json" else {"permissions": _permissions, "hooks": _hooks}
        return [partial(_unread, old, new), *(partial(own.get(key, partial(_setting, key)), was, now) for key in dict.fromkeys([*own, *was, *now]))]
    parts = [partial(_script, name, old, new)]
    if name.lower().endswith(".md") and ".claude" in folders:
        agent = "/.claude/agents/" in f"/{path}"
        command = name.lower() == "skill.md" or "/.claude/commands/" in f"/{path}"
        parts += [*([partial(_tops, old, new, agent)] if agent or command else []), partial(_shell, old, new, command)]
    return parts


def _text(side: list[Any]) -> str:
    return base64.b64decode(side[1]).decode() if side else ""


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len(found := dict(pairs)) != len(pairs):
        raise Unread
    return found


def _json(side: list[Any]) -> dict[str, Any]:
    return _is(json.loads(_text(side), object_pairs_hook=_once), dict) if side else {}


def _settings(side: list[Any]) -> dict[str, Any]:
    """Empty where it can't be read, which `_unread` says."""
    try:
        return _json(side)
    except (ValueError, RecursionError):
        return {}


def _unread(old: list[Any], new: list[Any]) -> Found:
    _json(old), _json(new)
    yield from ()


def _is(value: Any, kind: type) -> Any:
    if not isinstance(value, kind):
        raise Unread
    return value


def _said(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)


def _moved(was: dict[str, Any], now: dict[str, Any], key: str) -> tuple[list[str], list[str]]:
    """What a list lost and what it gained."""
    had, has = (dict.fromkeys(_is(one, str) for one in _is(side.get(key, []), list)) for side in (was, now))
    return [one for one in had if one not in has], [one for one in has if one not in had]


def _changed(was: dict[str, Any], now: dict[str, Any]) -> list[str]:
    """The keys that differ. As text, since `True == 1` in Python."""
    return [key for key in dict.fromkeys([*was, *now]) if (key in was, json.dumps(was.get(key), sort_keys=True)) != (key in now, json.dumps(now.get(key), sort_keys=True))]


def _other(name: str, now: dict[str, Any], key: str) -> tuple[str, str, str]:
    return OTHER, f"`{name}`", f", now `{_said(now[key])}`" if key in now else GONE


def _permissions(old: dict[str, Any], new: dict[str, Any]) -> Found:
    was, now = (_is(side.get("permissions", {}), dict) for side in (old, new))
    for key in _changed(was, now):
        name = f"`permissions.{key}`"
        if key == "defaultMode":
            yield MODE, " to ".join(f"`{_said(side[key])}`" if key in side else "not set" for side in (was, now)), ""
        elif key in ("allow", "additionalDirectories"):
            gone, came = _moved(was, now, key)
            yield from ((ADDS, f"`{one}`", ", as an extra folder" * (key != "allow")) for one in came)
            yield from ((OTHER, name, f", which loses `{one}`") for one in gone)
        elif key in ("deny", "ask"):
            gone, came = _moved(was, now, key)
            yield from ((LIMIT, f"`{one}`", f", from the `{key}` rules") for one in gone)
            yield from ((OTHER, name, f", which gains `{one}`") for one in came)
        else:
            yield _other(f"permissions.{key}", now, key)


def _plain(value: Any) -> bool:
    """Whether it's a command and nothing more, so the command alone says it all."""
    return isinstance(value, dict) and {**value, "command": ""} == {"type": "command", "command": ""} and isinstance(value.get("command"), str)


def _each_hook(settings: dict[str, Any]) -> dict[str, list[str]]:
    """By event, each hook in words. All of it as JSON where it has more than a command."""
    found: dict[str, list[str]] = {}
    for event, groups in _is(settings.get("hooks", {}), dict).items():
        for group in _is(groups, list):
            rest = {key: value for key, value in _is(group, dict).items() if key != "hooks"}
            on = f" on `{_said(rest['matcher'] if [*rest] == ['matcher'] else rest)}`" if rest else ""
            for hook in _is(group.get("hooks"), list):
                found.setdefault(event, []).append(f"`{event}`{on} runs `{_said(hook['command'] if _plain(_is(hook, dict)) else hook)}`")
    return found


def _hooks(old: dict[str, Any], new: dict[str, Any]) -> Found:
    was, now = _each_hook(old), _each_hook(new)
    for event in dict.fromkeys([*was, *now]):
        gone, came = list(was.get(event, [])), []
        for hook in now.get(event, []):
            gone.remove(hook) if hook in gone else came.append(hook)
        for before, after in zip_longest(gone, came):
            if before and after:
                yield HOOK, f"{before}, to {after}", ""
            elif after:
                yield NEW_HOOK, after, ""
            else:
                yield NO_HOOK, before, "" if now else ", which leaves it with no hook"


def _servers(old: dict[str, Any], new: dict[str, Any]) -> Found:
    was, now = (_is(side.get("mcpServers", {}), dict) for side in (old, new))
    for name in _changed(was, now):
        yield SERVER if name in was else NEW_SERVER, f"`{name}`", f", set to `{_said(now[name])}`" if name in now else GONE


def _setting(key: str, old: dict[str, Any], new: dict[str, Any]) -> Found:
    if key not in _changed(old, new):
        return
    value, by = new.get(key), f", by `{key}`"
    if key in new and key in COMMANDS:
        yield RUNS, f"`{_said(value['command'] if _plain(value) else value)}`", by
    elif key == "disableAllHooks" and value is True:
        yield NO_HOOK, "every hook", by
    elif key == "enableAllProjectMcpServers" and value is True:
        yield SERVER_ON, "every server in `.mcp.json`", by
    elif key in ("enabledMcpjsonServers", "disabledMcpjsonServers"):
        gone, came = _moved(old, new, key)
        on, off = (came, gone) if key.startswith("enabled") else (gone, came)
        yield from ((SERVER_ON, f"`{one}`", by) for one in on)
        if off:
            yield _other(key, new, key)
    elif key == "enabledPlugins":
        was, now = (_is(side.get(key, {}), dict) for side in (old, new))
        changed = _changed(was, now)
        on = [name for name in changed if now.get(name, False) is not False]
        yield from ((PLUGIN, f"`{name}`", "") for name in on)
        if on != changed:
            yield _other(key, new, key)
    else:
        yield _other(key, new, key)


def _script(name: str, old: list[Any], new: list[Any]) -> Found:
    if name in PLUGIN_FILES:
        raise Unread
    if any(side and (side[0] & stat.S_IXUSR or not name.lower().endswith(DATA) or base64.b64decode(side[1]).startswith(b"#!")) for side in (old, new)):
        yield SCRIPT if old else NEW_SCRIPT, "", ", which an agent may run" if new else GONE


def _shell(old: list[Any], new: list[Any], command: bool) -> Found:
    """The new commands. Unread where the file has more marks than that, so a form this doesn't know is never no change."""
    was, now = (Counter((form, match[1].strip()) for form in SHELL * command for match in form.finditer(_text(side))) for side in (old, new))
    came = now - was
    yield from ((RUNS, f"`{said}`", "") for _, said in came)
    if sum(_text(new).count(mark) for mark in MARKS) > sum(count for (form, _), count in came.items() if form in SHELL[:2]):
        raise Unread


def _top(text: str) -> dict[str, tuple[str, str]]:
    """The fields at the top of a Markdown file, by name in small letters with no dashes: each name as written, and its value as text. Only a plain form, as Python ships no YAML reader."""
    first, *lines = text.replace("\r\n", "\n").split("\n")
    if first.rstrip() != "---":
        if text.lstrip("\ufeff \t\r\n").startswith("---"):
            raise Unread
        return {}
    end = next((number for number, line in enumerate(lines) if line.rstrip() == "---"), None)
    if end is None or re.search("[\r\x85\u2028\u2029]", "".join(lines[:end])):
        raise Unread
    found: dict[str, tuple[str, str]] = {}
    key = ""
    for line in lines[:end]:
        if not line.strip() or line.lstrip(" ").startswith("#"):
            continue
        if line.startswith((" ", "- ")) and key:
            found[key] = found[key][0], f"{found[key][1]} {line.strip()}".strip()
            continue
        match = KEY.fullmatch(line)
        value = VALUE.fullmatch(match[2] or "") if match else None
        key = re.sub("[-_]", "", match[1]).lower() if match else ""
        if not match or not value or key in found:
            raise Unread
        found[key] = match[1], value[1]
    return {key: said for key, said in found.items() if not EMPTY.fullmatch(said[1])}


def _tops(old: list[Any], new: list[Any], agent: bool) -> Found:
    now, unread = _top(_text(new)), False
    try:
        was = _top(_text(old))
    except ValueError:
        was, unread = {}, True
    bare = agent and bool(new) and "tools" not in now and ("tools" in was or not old or unread)
    if bare:
        yield TOP, "`tools` isn't set", ", so this agent has every tool" + " bar those in `disallowedTools`" * ("disallowedtools" in now)
    for key in FIELDS:
        if was.get(key, ("", ""))[1] != now.get(key, ("", ""))[1] and not (bare and key == "tools"):
            yield TOP, f"`{(now.get(key) or was[key])[0]}`", f", now `{now[key][1]}`" if key in now else GONE
    if unread:
        raise Unread
