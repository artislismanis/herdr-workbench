"""Once an hour, ends each stopped run whose work item is closed, and clears its worktree and the test copies of agents that have ended. leftovers.md has the rules."""

import json
import os
import re
import sys
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..engine import STOPS, Engine
from ..events import Event, Field
from ..session_token import ID
from ..shell import ToolError, run as shell
from ..sources import make_source
from ..store import Run, Store, write_json
from ..tools import skipped_edits, slug, submodules
from ..transcripts import maker_ended
from . import Command

STATE = "leftovers.json"  # when the last look was, and why each test copy stayed
EVERY = 3600
COMMAND = "test-copy"
MADE = "Made the test copy"
USAGE = f"{COMMAND} <repo>/<key> <commit> <your name>"
NOTE = ("agent", "session", "repo", "ticket")
MOUNTS = Path("/proc/self/mountinfo")


def folder() -> Path:
    return Path("~/.herdr/worktrees/test-copies").expanduser()


def note_of(copy: Path) -> Path:
    return copy.with_name(f"{copy.name}.json")


def _git_folder(work: Path) -> Path:
    return Path(shell("git", "rev-parse", "--path-format=absolute", "--git-common-dir", cwd=work).strip()).resolve()


def make(cfg: dict[str, Any], argv: list[str]) -> Path:
    """A worktree at a commit, on no branch, with a file beside it that says whose it is."""
    (repo, _, key), commit, agent = argv[1].partition("/"), argv[2], " ".join(argv[3:]).strip()
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if repo not in cfg["repos"] or not key or key.startswith("-") or commit.startswith("-") or not agent:
        raise ToolError(f"Say `workshop {USAGE}`, with a repo from the config.")
    if not re.fullmatch(ID, session):
        raise ToolError("Only a Claude session can make a test copy, as workshop removes it once that session has ended.")
    main = Path(cfg["repos"][repo]["path"]).expanduser()
    try:
        here = Path.cwd() if _git_folder(Path.cwd()) == _git_folder(main) else main  # so HEAD is the caller's own
    except ToolError:  # not in a repo
        here = main
    copy = folder() / f"{slug(f'{repo}-{key}')}-{uuid.uuid4().hex[:8]}"
    copy.parent.mkdir(parents=True, exist_ok=True)
    write_json(note_of(copy), dict(zip(NOTE, (agent, session, repo, key))))  # first, or a tick can take the copy for a person's
    try:
        shell("git", "worktree", "add", "-q", "--detach", str(copy), commit, cwd=here)
    except STOPS:
        if not copy.exists():  # a hook of the repo can fail once the copy is there, and the tick then clears it
            note_of(copy).unlink()
        raise
    return copy


def copy_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    copy = make(cfg, argv)
    print(copy)
    print(f"{MADE} {copy}", file=sys.stderr)  # seen in the transcript even where the shell keeps stdout


def consult(engine: Engine, cfg: dict[str, Any]) -> dict[str, Any]:
    """The look, outside the lock as it reads work items. It clears the test copies, and returns the runs whose work item is closed. Only a run or a copy that still has its folder costs a read."""
    if not cfg.get("repos") or engine.clock() - engine.store.read(STATE).get("looked", 0) < EVERY:
        return {}
    looked = engine.clock()
    engine.store.write(STATE, engine.store.read(STATE) | {"looked": looked})  # first, so a failure isn't tried again every tick
    runs = {(run.repo, run.key): run for run in engine.store.all() if run.repo in cfg["repos"]}
    asked: dict[tuple[str, str], bool | None] = {}

    def closed(repo: str, key: str) -> bool | None:
        """None where the work item can't be read."""
        if (repo, key) not in asked:
            try:
                run = runs.get((repo, key))
                asked[repo, key] = (engine.source_for(run) if run else make_source(repo, cfg["repos"][repo], cfg.get("jira", {}))).closed(key)
            except STOPS as failed:
                asked[repo, key] = None
                engine.store.note(repo, key, "check_failed", reason=f"leftovers: {failed}")
        return asked[repo, key]

    over = [[run.repo, run.key] for run in runs.values() if run.stands != "working" and run.worktree and Path(run.worktree).is_dir() and closed(run.repo, run.key)]
    stays = {}
    for copy in sorted(folder().glob("*")):
        try:
            if copy.is_dir():
                _clear(engine, cfg, copy, runs, closed)
            elif copy.suffix == ".json" and not copy.with_suffix("").exists() and looked - copy.stat().st_mtime > EVERY and _read_note(copy.with_suffix("")):  # its agent removed the copy
                copy.unlink()
        except STOPS as why:
            if copy.is_dir():
                stays[str(copy)] = " ".join(str(why).encode(errors="backslashreplace").decode().split())
    engine.store.write(STATE, {"looked": looked, "stays": stays})
    return {"closed": over} if over else {}


def settle(engine: Engine, found: dict[str, Any]) -> None:
    for repo, key in found["closed"]:
        if engine.store.exists(repo, key):
            run = engine.store.load(repo, key)
            try:
                engine.tidy_closed(run)
            except STOPS as failed:  # its worktree has gone, so `workshop drop` or a retry takes it from there
                engine.store.event(run, "check_failed", reason=f"leftovers: {failed}")


def _read_note(copy: Path) -> dict[str, str]:
    try:
        note = json.loads(note_of(copy).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ToolError("a person made it, as no file beside it names an agent") from None
    except (OSError, ValueError) as bad:
        raise ToolError(f"the file beside it can't be read: {bad}") from bad
    if not isinstance(note, dict) or not all(isinstance(note.get(name), str) and note[name] for name in NOTE) or not re.fullmatch(ID, note["session"]) or note["ticket"].startswith("-"):
        raise ToolError("the file beside it doesn't say which agent, session, repo and work item it is for")
    return note


def _check_files(copy: Path) -> None:
    """Raises where a forced removal would reach into a mount, or take edits or new files with no test merge to explain them."""
    def unread(error: OSError) -> None:
        if not isinstance(error, (FileNotFoundError, NotADirectoryError)):  # no folder there, so nothing to lose
            raise error

    for line in MOUNTS.read_text(encoding="utf-8", errors="replace").splitlines():
        place = re.sub(r"\\([0-7]{3})", lambda code: chr(int(code[1], 8)), line.split(" ")[4])
        if Path(place).is_relative_to(copy.resolve()):
            raise ToolError(f"something is mounted in it, at {place}")
    if edited := skipped_edits(copy):
        raise ToolError(f"it has an edit to {edited[0]}, which is marked assume-unchanged or skip-worktree")
    merging = (copy / shell("git", "rev-parse", "--git-path", "MERGE_HEAD", cwd=copy).strip()).is_file() and shell("git", "diff", "--cached", "--name-only", "HEAD", cwd=copy)  # leftovers.md, "What keeps a test copy"
    if not merging and (left := shell("git", "--no-optional-locks", "status", "--porcelain", "--untracked-files=all", cwd=copy).splitlines()):
        raise ToolError(f"it has work with no commit and no test merge: {left[0][3:]}")
    for path in submodules(copy):
        for place, folders, files in os.walk(copy / path, onerror=unread):
            if held := files + [name for name in folders if os.path.islink(os.path.join(place, name))]:
                raise ToolError(f"it has {os.path.join(place, held[0])}, in a submodule folder git can't see into")


def _clear(engine: Engine, cfg: dict[str, Any], copy: Path, runs: dict[tuple[str, str], Run], closed: Callable[[str, str], bool | None]) -> None:
    """Removes a test copy whose agent and work item are done. Raises with why it stays."""
    note = _read_note(copy)
    repo, key = note["repo"], note["ticket"]
    if repo not in cfg["repos"] or copy.is_symlink() or not (copy / ".git").is_file() or _git_folder(copy) != _git_folder(main := Path(cfg["repos"][repo]["path"]).expanduser()):
        raise ToolError("it isn't a worktree of the repo that the file beside it names")
    work_item = runs.get((repo, key))
    if not (work_item and (work_item.merged_by or work_item.landed == "merged")) and not (over := closed(repo, key)):
        raise ToolError(f"{repo}/{key} {'is still open' if over is False else 'could not be read'}")
    ended = maker_ended(note["session"], COMMAND, f"{MADE} {copy}")
    if not ended:
        raise ToolError(f"workshop can't tell whether {note['agent']} has ended" if ended is None else f"{note['agent']} is still at work")
    url, tools = work_item.pr if work_item else "", engine.tools
    if held := tools.processes_in(copy):
        raise ToolError(f"a process still runs in it: {held[0]}")
    if why := tools.submodule_repo(copy):
        raise ToolError(why)
    if inner := next(copy.glob("*/**/.git"), None):  # git ignores what it holds, and a forced removal takes it
        raise ToolError(f"it has another repo in it, at {inner.parent}")
    if (lone := tools.lone_commit(copy)) and url:
        lone = tools.lone_commit(copy, url, tools.pr_state(url, fresh=True)["headRefOid"])
    if lone:
        raise ToolError(f"it has {lone[:12]}, a commit found nowhere else")
    _check_files(copy)  # last, so an edit made during the other checks counts: leftovers.md, "What keeps a test copy"
    shell("git", "worktree", "remove", "--force", str(copy), cwd=main)
    note_of(copy).unlink(missing_ok=True)
    engine.store.note(repo, key, "copy_removed", path=str(copy), agent=note["agent"])


def kept(store: Store) -> dict[str, str]:
    """Why each folder of test copies stayed at the last look, less those that have gone since."""
    return {path: why for path, why in store.read(STATE).get("stays", {}).items() if Path(path).is_dir()}


COMMANDS = {COMMAND: Command(USAGE, 3, copy_command, reads=True)}

EVENTS = {
    "copy_removed": Event(
        "2026-12-23",
        "A test copy was removed, as its agent had ended and its work item was merged or closed.",
        {"path": Field("the folder that went"), "agent": Field("the name its agent gave")},
    )
}
