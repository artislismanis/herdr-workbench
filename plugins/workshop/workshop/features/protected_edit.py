"""An agent's diff to a protected file: checked, shown to a person whole, and applied only on their yes. See protected_edit.md."""

import base64
import hashlib
import os
import re
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from ..boardview import APPLY, digest_of, edit_card, edit_text, visible
from ..engine import Engine
from ..engine_base import REFUSED_EDIT, Park, hooks_of
from ..events import Event, Field
from ..store import Run
from ..tools import SHARED_SETTINGS
from . import Command

YES = "A person said yes, and workshop"
APPLIED = "Workshop applied the diff in `protected-edit.md` to the worktree. Commit that change, as it is, with your work."
NOT_APPLIED = "The diff in `protected-edit.md` was not applied, and no file changed. It is in `{path}`."
TWO_ASKS = "You also left `ask.md`. Ask one thing at a time."
REASON = re.compile(r"[-*] `([^`]+)`:\s*(\S.*)")
# The person's own git config must not alter what is applied: see protected_edit.md.
PLAIN = ("-c", "apply.whitespace=nowarn", "-c", "apply.ignoreWhitespace=no")


class Bad(Exception):
    """Why a diff can't be shown to a person, in words for its agent."""


class Edit(NamedTuple):
    digest: str
    reasons: dict[str, str]  # by path
    files: dict[str, list[list[Any]]]  # those paths, and the old name of each rename or copy: each file as it is and as the diff leaves it, as `_contents` gives them


def protected(path: str) -> bool:
    *folders, name = path.split("/")
    return name == ".mcp.json" or ".claude" in folders and not f"/{path}".endswith("/.claude/settings.local.json")


def _git(work: Path, *args: str, stdin: bytes = b"", index: str = "") -> str:
    done = subprocess.run(["git", *PLAIN, *args], cwd=work, input=stdin, capture_output=True, env=os.environ | ({"GIT_INDEX_FILE": index} if index else {}))
    if done.returncode:
        raise Bad(f"git can't apply it: {done.stderr.decode(errors='replace').strip()}")
    return os.fsdecode(done.stdout)


def _linked(work: Path, path: str) -> bool:
    return any(part.is_symlink() for part in (work / path, *(work / parent for parent in Path(path).parents)))


def _named(paths: list[str]) -> str:
    return ", ".join(f"`{visible(path)}`" for path in paths)


def check(work: Path, raw: bytes) -> Edit:
    """The edit, where every file in it is protected, has a reason and fits the worktree. Raises Bad otherwise. Changes nothing."""
    try:
        text = raw.decode()
    except UnicodeDecodeError as bad:
        raise Bad("It isn't UTF-8 text.") from bad
    if "\0" in text:
        raise Bad("It holds binary content.")
    found = re.search(r"^(?:diff --git |--- )", text, re.MULTILINE)
    if found is None:
        raise Bad("It holds no diff.")
    reasons = {match[1]: visible(match[2].strip()) for line in text[: found.start()].splitlines() if (match := REASON.fullmatch(line))}
    # Backwards, git gives the old name of a rename or a copy: see protected_edit.md.
    rows, back = ([row.split("\t", 2) for row in _git(work, "apply", "--numstat", "-z", *way, stdin=raw).split("\0") if row] for way in ((), ("-R",)))
    paths = sorted({path for _, _, path in rows})
    touched = sorted({*paths, *(path for _, _, path in back)})
    if outside := [path for path in touched if not protected(path)]:
        raise Bad(f"It touches {_named(outside)}. It may only change files named `.mcp.json` or files in a `.claude` folder, and never `.claude/settings.local.json`.")
    if any(added == "-" for added, _, _ in rows):
        raise Bad("It holds binary content.")
    for path in touched:
        if _linked(work, path):
            raise Bad(f"{_named([path])} is a link or sits in a linked folder.")
    if missing := [path for path in paths if path not in reasons]:
        raise Bad(f"It has no reason for {_named(missing)}. Write one line for each file above the diff: - `path`: reason.")
    files = {path: [_contents(work / path)] * 2 for path in touched}
    with tempfile.TemporaryDirectory() as folder:  # git works out the result in an index of its own, from the bytes as they are: see protected_edit.md
        index = f"{folder}/index"
        held = [f"{_mode(old)} {_git(work, 'hash-object', '-w', '--no-filters', '--stdin', stdin=base64.b64decode(old[1])).strip()}\t{path}\0" for path, (old, _) in files.items() if old]
        _git(work, "update-index", "-z", "--index-info", stdin=os.fsencode("".join(held)), index=index)
        before = _git(work, "write-tree", index=index).strip()
        _git(work, "apply", "--cached", stdin=raw, index=index)
        after = _git(work, "write-tree", index=index).strip()
    changed = _git(work, "diff-tree", "-r", "-z", "--no-renames", before, after).split("\0")
    if not changed[0]:
        raise Bad("It changes nothing.")
    for header, path in zip(changed[::2], changed[1::2]):
        _, mode, _, blob, _ = header.split()
        if mode in ("120000", "160000"):
            raise Bad("It makes a link.")
        old = files[path][0]
        new = [] if mode == "000000" else [old[0] if old and _mode(old) == mode else int(mode[-3:], 8), base64.b64encode(os.fsencode(_git(work, "cat-file", "blob", blob))).decode()]
        files[path] = [old, new]
    stays = [path for path, (_, new) in files.items() if new]
    in_way = {found.relative_to(work).as_posix() for path in stays for found in (*(work / path).rglob("*"), *(work / path).parents) if found.is_file()}
    if in_way := sorted(in_way - (files.keys() - stays)):
        raise Bad(f"{_named(in_way)} is in the way.")
    return Edit(digest_of(raw), {path: reasons[path] for path in paths}, files)


def asked(engine: Engine, run: Run, step: dict[str, Any]) -> None:
    """The agent's turn ended with a diff. A good one stops the run for a person, and a bad one goes back until its rounds run out."""
    path = engine._edit_file(run)
    run.started_at = engine.clock()  # the cost so far is logged
    try:
        if step.get("read_only"):
            raise Bad("This step changes no files.")
        if engine._ask_file(run).exists():
            raise Bad(TWO_ASKS)
        edit = check(Path(run.worktree), path.read_bytes())
    except (Bad, OSError) as bad:
        told = f"{NOT_APPLIED.format(path=_set_aside(engine, run))} Why: {bad} Put that right and write `{path}` again, or finish the step without it."
        used = run.loops[f"{step['id']}="] = run.loops.get(f"{step['id']}=", 0) + 1
        if used > run.edit_rounds:
            run.edit_told = told
            raise Park(f"{step['id']} sent {used} bad diffs for protected files. The last one: {bad}") from bad
        engine.tools.prompt(run.step_agent or run.agent, told)
        return
    _show(engine, run, step, edit)


def _show(engine: Engine, run: Run, step: dict[str, Any], edit: Edit) -> None:
    run.edit_digest = edit.digest
    engine._wait(run, "\n".join([f"{step['id']} asks to change {len(edit.reasons)} protected file{'s' * (len(edit.reasons) != 1)}.", *(f"- `{visible(name)}`: {why}" for name, why in edit.reasons.items())]))
    engine._block(run)


def _set_aside(engine: Engine, run: Run) -> Path:
    path = engine._edit_file(run)
    return path.replace(path.with_name(REFUSED_EDIT)) if path.exists() else path.with_name(REFUSED_EDIT)


def _contents(file: Path) -> list[Any]:
    """The mode and the bytes of a file, or nothing where there is none."""
    return [stat.S_IMODE(file.stat().st_mode), base64.b64encode(file.read_bytes()).decode()] if file.is_file() else []


def _mode(contents: list[Any]) -> str:
    return "100755" if contents[0] & stat.S_IXUSR else "100644"


def _write(work: Path, files: dict[str, list[list[Any]]], side: int) -> None:
    """Every file as it was, with 0, or as the diff leaves it, with 1. Safe to run again from any point."""
    if not work.is_dir():
        raise Bad("the worktree has gone")
    for path in files:
        if _linked(work, path):
            raise Bad(f"{_named([path])} is a link or sits in a linked folder")
    for file in (work / path for path, sides in files.items() if not sides[side]):  # first, as a file can take the place of a folder
        if file.is_file():
            file.unlink()
        for folder in file.parents:
            try:
                folder.rmdir()
            except FileNotFoundError:
                continue
            except OSError:  # it holds something
                break
    for path, sides in files.items():
        file, want = work / path, sides[side]
        if want and _contents(file) != want:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.unlink(missing_ok=True)
            file.write_bytes(base64.b64decode(want[1]))
            file.chmod(want[0])
        if _contents(file)[1:] != want[1:]:
            raise Bad(f"{_named([path])} doesn't hold what was written")


def _settle(engine: Engine, run: Run) -> str:
    """Writes the files of a yes from its record, and returns what the agent is told. Raises Park where they can be neither written nor put back."""
    record, work = run.edit_write, Path(run.worktree)
    try:
        _write(work, record["files"], 1)
    except (Bad, OSError) as failed:
        try:
            if work.is_dir():
                _write(work, record["files"], 0)
        except (Bad, OSError) as stuck:
            raise Park(f"The diff you said yes to is only partly applied, and workshop can neither finish it nor put the files back: {stuck}. Clear that, and it goes on by itself.") from stuck
        run.edit_digest, run.edit_write, run.edit_told = "", {}, NOT_APPLIED.format(path=_set_aside(engine, run))
        return f"Nothing was applied: {failed}. {run.edit_told}"
    if _logged(engine, run) == record["logged"]:
        if record["hooks"]:
            engine.store.event(run, "hooks_accepted", hooks=record["hooks"])
        engine.store.event(run, "protected_edit_applied", step=record["step"], files=record["named"], digest=record["digest"])
    engine._keep_earlier(engine._edit_file(run))
    run.hooks_accepted += record["hooks"]
    run.edit_digest, run.edit_write, run.edit_told = "", {}, APPLIED
    return APPLIED


def _logged(engine: Engine, run: Run) -> int:
    return sum(event["type"] == "protected_edit_applied" for event in engine.store.events(run))


def finish(engine: Engine, run: Run) -> str:
    """Does what is left of a yes, from its record alone. The record is cleared by the save after the agent hears. Returns why the diff isn't applied, or nothing."""
    try:
        told = _settle(engine, run)
    except Park as stuck:
        if run.reason != str(stuck):  # said once, however many looks find it so
            engine._wait(run, str(stuck))
            engine.save(run)
        return str(stuck)
    engine.answer(run, told, who=YES, guided=False, where="with workshop apply-edit")
    return "" if told == APPLIED else told


def leave(engine: Engine, run: Run) -> str:
    """The run moves on with its diff unapplied. Returns what the next agent is told, or nothing where there was no diff."""
    if run.edit_write:  # only a run that ends comes here in the middle of a yes
        try:
            return _settle(engine, run)
        except Park as stuck:
            engine.store.event(run, "check_failed", reason=str(stuck))
            run.edit_write = {}
    if not run.edit_digest and not engine._edit_file(run).exists():
        return ""
    run.edit_digest, run.edit_told = "", NOT_APPLIED.format(path=_set_aside(engine, run))
    return run.edit_told


def apply(engine: Engine, run: Run, digest: str) -> str:
    """Applies the diff a person said yes to. Returns why it didn't, or nothing."""
    if not engine.person:
        raise KeyError("only a person applies a diff to a protected file: from the board, or a terminal of their own")
    if run.status != "waiting" or not run.edit_digest or run.current is None:
        raise KeyError(f"{run.key} has no diff waiting for your yes")
    if digest != run.edit_digest:
        raise KeyError(f"that yes was for another diff, so nothing was applied. Read the one {run.key} waits on")
    if run.edit_write:
        return finish(engine, run)
    step = run.current
    try:
        edit = check(Path(run.worktree), engine._edit_file(run).read_bytes())
        if edit.digest != digest:
            if engine._ask_file(run).exists():
                raise Bad(TWO_ASKS)
            run.loops.pop(f"{step['id']}=", None)
            _show(engine, run, step, edit)
            engine.save(run)
            return "The diff changed after you saw it, so nothing was applied. Read the new one."
    except (Bad, OSError) as bad:
        leave(engine, run)
        engine.answer(run, f"Nothing was applied: {bad} {run.edit_told}", who=YES, guided=False, where="with workshop apply-edit")
        return f"Nothing was applied, and the agent was told why: {bad}"
    hooks = [] if engine._hooks_in_doubt(run) else _new_hooks(edit)  # a yes never covers hooks a script wrote
    run.edit_write = {"step": step["id"], "digest": digest, "named": list(edit.reasons), "files": edit.files, "hooks": hooks, "logged": _logged(engine, run)}
    engine.save(run)  # before any file changes, so a stop partway is finished from here
    return finish(engine, run)


def _new_hooks(edit: Edit) -> list[str]:
    """The fingerprint of the hooks the diff brings, as `_untrusted_hooks` gives it."""
    old, new = (hooks_of(base64.b64decode(side[1]).decode(errors="replace")) if side else "" for side in edit.files.get(SHARED_SETTINGS, [[], []]))
    return [hashlib.sha256(new.encode()).hexdigest()] if new and new != old else []


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable[[Callable[[], Any]], Any]) -> int:
    run, digest = engine.store.find(argv[1]), argv[2] if len(argv) > 2 else ""
    if engine.person and run.edit_digest and (not digest or sys.stdin.isatty() and sys.stdout.isatty()):  # the board has no terminal of its own, and sends the digest of its card
        digest = digest or run.edit_digest
        print("\n".join([*edit_card(run), "", edit_text(engine._edit_file(run), run.edit_digest)]))
        try:
            typed = input(f"\nType `{APPLY}` to apply it: ")
        except EOFError:
            typed = ""
        if typed.strip().lower() != APPLY:
            print("Nothing was applied.")
            return 1
    found: list[str] = []
    locked(lambda: found.append(apply(engine, engine.store.find(argv[1]), digest)))
    if found[0]:
        print(f"workshop: {found[0]}", file=sys.stderr)
        return 1
    return 0


COMMANDS = {"apply-edit": Command("apply-edit <[repo/]key> [<digest>]", 1, command)}
EVENTS = {
    "protected_edit_applied": Event(
        "2026-12-23",
        "You said yes to an agent's diff to a protected file, and workshop applied it.",
        {"step": Field("the step's id"), "files": Field("the paths it changed"), "digest": Field("the SHA-256 of the file that held the diff")},
    ),
}
