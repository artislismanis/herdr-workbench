"""Run external tools. Every tool workshop drives goes through run()."""

import json
import os
import re
import signal
import socket
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


OFFLINE = re.compile(r"error connecting to|no such host|connection refused|TLS handshake timeout|dial tcp.*(i/o timeout|connection timed out)")  # before the request leaves, so a retry can't post twice
GH_TRIES = 3  # a few seconds in all, as a tick holds the lock while it waits
GITHUB_HOST = "api.github.com"
RESOLV = Path("/etc/resolv.conf")


class ToolError(RuntimeError):
    pass


class Offline(ToolError):
    """gh couldn't reach GitHub, which passes. An answer from GitHub, such as a 4xx, is a plain ToolError."""


def jira_host(jira: dict[str, Any]) -> str:
    try:
        return urlparse(jira.get("base_url", "")).hostname or ""
    except ValueError:  # such as an unclosed [. There's no host to check, and the Jira source reports the URL
        return ""


def hosts(cfg: dict[str, Any]) -> list[str]:
    """What has to resolve before a source can be read."""
    jira = jira_host(cfg.get("jira", {}))
    return [GITHUB_HOST, *([jira] if jira else [])]


def unresolved(hosts: list[str]) -> list[str]:
    missing = []
    for host in hosts:
        try:
            socket.getaddrinfo(host, 443)
        except (OSError, ValueError):  # socket.gaierror, and UnicodeError for a name such as x..test
            missing.append(host)
    return missing


def nameservers(path: Path | None = None) -> list[str]:
    try:
        text = (path or RESOLV).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [words[1] for words in map(str.split, text.splitlines()) if len(words) > 1 and words[0] == "nameserver"]


def dns_failure(missing: list[str], path: Path | None = None) -> str:
    """The one sentence doctor and tick both say."""
    found, path = nameservers(path), path or RESOLV
    servers = f"nameservers in {path}: {', '.join(found)}" if found else f"nameservers: none listed in {path}"
    return f"DNS can't resolve {', '.join(missing)} ({servers})"


def write_private(path: Path, text: str) -> None:
    """A file only you can read from the moment it exists, as it can hold the agent token."""
    path.unlink(missing_ok=True)  # an old file would keep its mode, and a link would be written through
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        out.write(text)


def _run_bounded(argv: tuple[str, ...], cwd: Path | str | None, stdin: str | None, env: dict[str, str] | None, timeout: float) -> subprocess.CompletedProcess[str]:
    """subprocess.run with a limit that also kills what the command started, as a timeout alone kills only the command."""
    with subprocess.Popen(argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, start_new_session=True) as process:
        try:
            out, err = process.communicate(stdin, timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise
        return subprocess.CompletedProcess(argv, process.returncode, out, err)


def run(*argv: str, cwd: Path | str | None = None, stdin: str | None = None, env: dict[str, str] | None = None, timeout: float | None = None) -> str:
    for tried in range(1, GH_TRIES + 1):
        try:
            if timeout is None:
                done = subprocess.run(argv, cwd=cwd, input=stdin, capture_output=True, text=True, env=env)
            else:
                done = _run_bounded(argv, cwd, stdin, env, timeout)
        except subprocess.TimeoutExpired:
            raise ToolError(f"{argv[0]} {argv[1] if len(argv) > 1 else ''} ran past {timeout:g} seconds") from None
        offline = done.returncode != 0 and argv[0] == "gh" and bool(OFFLINE.search(done.stderr))
        if not offline or tried == GH_TRIES:
            break
        time.sleep(tried)
    if done.returncode != 0:
        raise (Offline if offline else ToolError)(f"{argv[0]} {argv[1] if len(argv) > 1 else ''} failed: {done.stderr.strip()}")
    return done.stdout


def run_json(*argv: str, cwd: Path | str | None = None) -> Any:
    return json.loads(run(*argv, cwd=cwd))
