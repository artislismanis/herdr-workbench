"""Run external tools. Every tool workshop drives goes through run()."""

import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


OFFLINE = re.compile(r"error connecting to|no such host|connection refused|TLS handshake timeout|dial tcp.*(i/o timeout|connection timed out)")  # before the request leaves, so a retry can't post twice
RATE_LIMIT = re.compile(r"API rate limit (already )?exceeded")  # the hourly limit, not the secondary one
# What GitHub or the network gets over by itself, once the request has left. A post may have landed, so `run` retries none of these.
PASSING = re.compile(r"(?:Get|Post) \"https?:|HTTP 5\d\d|secondary rate limit|connection reset by peer|unexpected EOF|i/o timeout|Something went wrong while executing")
UNCHANGED = re.compile(r"^gh: .*\bHTTP 304\b", re.MULTILINE)
METER: Any = None  # holds calls and counts their points, set by features/github_limit.py
CALLER = "command"  # who the points of the next call go to
REFUSED_PAUSE = 5  # seconds. A refusal for the limit can be a one-off, so it gets one more try before any wait
GH_TRIES = 3  # a few seconds in all, as a tick holds the lock while it waits
GITHUB_HOST = "api.github.com"
RESOLV = Path("/etc/resolv.conf")


class ToolError(RuntimeError):
    reason_code = "broken"  # of a run it stops: reason_codes.py
    out = ""  # what the command printed before it failed


TRUST = "a folder-trust prompt"
AUTO_MODE = "the auto-mode settings dialog"
AUTO_MODE_OFFER = "the offer to teach auto mode"


def on_screen(text: str) -> str:
    """What kind of prompt a screen shows, by its wording."""
    lowered = text.lower()
    # A narrow pane splits phrases across rows, so match on the choices with the joins and spaces gone.
    squeezed = re.sub(r"\s|\|", "", lowered)
    if "startfresh" in squeezed and "addtothem" in squeezed:
        return AUTO_MODE
    if "automodeworksbetterwhenitknowsyourenvironment" in squeezed or ("notnow" in squeezed and "don'tshowagain" in squeezed):
        return AUTO_MODE_OFFER
    if any(words in squeezed for words in ("yes,itrustthis", "yes,trusteverylistedworktree", "no,startwithoutit")):
        return TRUST
    return "plan mode" if "plan mode" in lowered else "a prompt"


class Unanswered(ToolError):
    """A lookup that got no answer, which is not the same as the answer no. The run is left as it was, to ask again next tick."""


class Unchanged(ToolError):
    """GitHub said 304: the answer is still the one whose `ETag` the call sent. It takes no point, so none is counted."""


class Offline(ToolError):
    """gh couldn't reach GitHub, which passes. An answer from GitHub, such as a 4xx, is a plain ToolError."""


class Limited(Offline):
    """GitHub's hourly limit is used up, which passes. `until` is the latest it can last, or 0 where that isn't known."""

    reason_code = "github"

    until = 0.0
    posted = False  # a thread's reply went out before its resolve met the limit


def passes(failed: BaseException) -> bool:
    """Whether asking again later can get an answer."""
    return isinstance(failed, Offline) or isinstance(failed, ToolError) and bool(PASSING.search(str(failed)))


def limited_by(failed: BaseException | None) -> Limited | None:
    """The used-up limit behind a failure, however it was wrapped on its way up."""
    while failed and not isinstance(failed, Limited):
        failed = failed.__cause__ or failed.__context__
    return failed


def github_held() -> bool:
    return bool(METER and METER.held())


@contextlib.contextmanager
def calling(caller: str) -> Iterator[None]:
    global CALLER
    before, CALLER = CALLER, caller
    try:
        yield
    finally:
        CALLER = before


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


LIVE: set[subprocess.Popen[Any]] = set()  # commands in a session of their own, which Ctrl-C doesn't reach
LIVE_LOCK = threading.Lock()
HALT = threading.Event()  # set where Ctrl-C came to the main thread while others were running checks


def _kill_group(process: subprocess.Popen[Any]) -> None:
    if process.poll() is None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)


@contextlib.contextmanager
def own_group(process: subprocess.Popen[Any]) -> Iterator[None]:
    """Kills a command started with start_new_session, and all it started, however the block ends. halt() kills it from another thread."""
    with LIVE_LOCK:
        LIVE.add(process)
        if HALT.is_set():
            _kill_group(process)
    try:
        yield
    finally:
        _kill_group(process)
        process.wait()
        with LIVE_LOCK:
            LIVE.discard(process)


def halt() -> None:
    HALT.set()
    with LIVE_LOCK:
        for process in LIVE:
            _kill_group(process)


def _run_bounded(argv: tuple[str, ...], cwd: Path | str | None, stdin: str | None, env: dict[str, str] | None, timeout: float) -> subprocess.CompletedProcess[str]:
    """subprocess.run with a limit that also kills what the command started, as a timeout alone kills only the command."""
    # Output goes to files, as a pipe would be held open by whatever the command leaves running, which would keep us waiting past the limit.
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as out, tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as err, tempfile.TemporaryFile("w+", encoding="utf-8") as given:
        given.write(stdin or "")
        given.seek(0)
        process = subprocess.Popen(argv, cwd=cwd, stdin=given, stdout=out, stderr=err, env=env, start_new_session=True)
        with own_group(process):
            process.wait(timeout=timeout)
        out.seek(0)
        err.seek(0)
        return subprocess.CompletedProcess(argv, process.returncode, out.read(), err.read())


SOCKET = ""  # the config's herdr_socket, set once at start


def herdr_socket() -> str:
    """The server workshop's runs live on: the config's herdr_socket, else the default server's. Never taken from the environment: a herdr started for a test would otherwise steer every call."""
    return str(Path(SOCKET).expanduser()) if SOCKET else str(Path.home() / ".config/herdr/herdr.sock")


def herdr_run(argv: Sequence[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
    """subprocess.run for a herdr command, pinned to herdr_socket()."""
    return subprocess.run(argv, **kwargs, env={**os.environ, "HERDR_SOCKET_PATH": herdr_socket()})


def run(*argv: str, cwd: Path | str | None = None, stdin: str | None = None, env: dict[str, str] | None = None, timeout: float | None = None) -> str:
    if argv[0] == "herdr":
        env = {**(os.environ if env is None else env), "HERDR_SOCKET_PATH": herdr_socket()}
    meter = METER if argv[0] == "gh" else None
    if meter:
        meter.hold(argv)
    for tried in range(1, GH_TRIES + 1):
        try:
            if timeout is None:
                done = subprocess.run(argv, cwd=cwd, input=stdin, capture_output=True, text=True, env=env)
            else:
                done = _run_bounded(argv, cwd, stdin, env, timeout)
        except subprocess.TimeoutExpired:
            raise ToolError(f"{argv[0]} {argv[1] if len(argv) > 1 else ''} ran past {timeout:g} seconds") from None
        offline = done.returncode != 0 and argv[0] == "gh" and bool(OFFLINE.search(done.stderr))
        refused = done.returncode != 0 and argv[0] == "gh" and bool(RATE_LIMIT.search(done.stderr))
        if not (offline or refused) or tried == (2 if refused else GH_TRIES):
            break
        time.sleep(REFUSED_PAUSE if refused else tried)
    if done.returncode != 0:
        said = f"{argv[0]} {argv[1] if len(argv) > 1 else ''} failed: {done.stderr.strip()}"
        if refused:
            limited = Limited(said)
            limited.until = meter.used_up(argv) if meter else 0.0
            raise limited
        failed = (Offline if offline else Unchanged if argv[0] == "gh" and UNCHANGED.search(done.stderr) else ToolError)(said)
        failed.out = done.stdout
        raise failed
    if meter:
        meter.answered(argv, done.stdout)
    return done.stdout


def run_json(*argv: str, cwd: Path | str | None = None, timeout: float | None = None) -> Any:
    return json.loads(run(*argv, cwd=cwd, timeout=timeout))
