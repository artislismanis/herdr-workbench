"""An agent's diff to a protected file: checked, shown to a person whole, and applied only on their yes. See protected_edit.md."""

import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from ..boardview import APPLY, digest_of, edit_card, edit_text, visible
from ..engine import Engine
from ..engine_base import REFUSED_EDIT, STOPS, Park
from ..events import Event, Field
from ..store import Run
from . import Command

YES = "A person said yes, and workshop"
APPLIED = "Workshop applied the diff in `protected-edit.md` to the worktree. Commit that change, as it is, with your work."
NOT_APPLIED = "The diff in `protected-edit.md` was not applied, and no file changed. It is in `{path}`."
REASON = re.compile(r"[-*] `([^`]+)`:\s*(\S.*)")
MOVED_FROM = re.compile(r"(?:rename|copy) (?:from|to) (.*)")
# The person's own git config must not alter what is applied: see protected_edit.md.
PLAIN = ("-c", "apply.whitespace=nowarn", "-c", "apply.ignoreWhitespace=no", "-c", "core.autocrlf=false", "-c", "core.safecrlf=false", "-c", "core.attributesFile=/dev/null")


class Bad(Exception):
    """Why a diff can't be shown to a person, in words for its agent."""


class Edit(NamedTuple):
    digest: str
    reasons: dict[str, str]  # by path


def protected(path: str) -> bool:
    *folders, name = path.split("/")
    return name == ".mcp.json" or ".claude" in folders and not f"/{path}".endswith("/.claude/settings.local.json")


def _git(work: Path, *args: str, stdin: bytes = b"", index: str = "") -> str:
    done = subprocess.run(["git", *PLAIN, *args], cwd=work, input=stdin, capture_output=True, env=os.environ | ({"GIT_INDEX_FILE": index} if index else {}))
    if done.returncode:
        raise Bad(f"git can't apply it: {done.stderr.decode(errors='replace').strip()}")
    return os.fsdecode(done.stdout)


def _name(written: str) -> str:
    """A path from a diff's header, where git quotes an odd one."""
    written = written.rstrip("\r")
    if not written.startswith('"'):
        return written
    return os.fsdecode(written.strip('"').encode("latin-1", "backslashreplace").decode("unicode_escape").encode("latin-1", "replace"))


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
    rows = [row.split("\t", 2) for row in _git(work, "apply", "--numstat", "-z", stdin=raw).split("\0") if row]
    paths = sorted({path for _, _, path in rows})
    # numstat gives only the new name of a rename or a copy, so the headers give the old one.
    touched = sorted({*paths, *(_name(match[1]) for line in text[found.start() :].split("\n") if (match := MOVED_FROM.fullmatch(line)))})
    if outside := [path for path in touched if not protected(path)]:
        raise Bad(f"It touches {', '.join(f'`{path}`' for path in outside)}. It may only change files named `.mcp.json` or files in a `.claude` folder, and never `.claude/settings.local.json`.")
    if any(added == "-" for added, _, _ in rows):
        raise Bad("It holds binary content.")
    for path in touched:
        if any(part.is_symlink() for part in (work / path, *(work / parent for parent in Path(path).parents))):
            raise Bad(f"`{path}` is a link or sits in a linked folder.")
    if missing := [path for path in paths if path not in reasons]:
        raise Bad(f"It has no reason for {', '.join(f'`{path}`' for path in missing)}. Write one line for each file above the diff: - `path`: reason.")
    _git(work, "apply", "--check", stdin=raw)
    with tempfile.TemporaryDirectory() as folder:  # git works out the result in an index of its own, so its modes can be read before a file changes
        index = f"{folder}/index"
        _git(work, "update-index", "--add", "-z", "--stdin", stdin=b"\0".join(os.fsencode(path) for path in touched if (work / path).is_file()), index=index)
        before = _git(work, "write-tree", index=index).strip()
        _git(work, "apply", "--cached", stdin=raw, index=index)
        after = _git(work, "write-tree", index=index).strip()
    changed = [part.split() for part in _git(work, "diff-tree", "-r", "-z", "--no-renames", before, after).split("\0") if part.startswith(":")]
    if not changed:
        raise Bad("It changes nothing.")
    if any(mode in ("120000", "160000") for _, mode, *_ in changed):
        raise Bad("It makes a link.")
    return Edit(digest_of(raw), {path: reasons[path] for path in paths})


def asked(engine: Engine, run: Run, step: dict[str, Any]) -> None:
    """The agent's turn ended with a diff. A good one stops the run for a person, and a bad one goes back until its rounds run out."""
    path = engine._edit_file(run)
    run.started_at = engine.clock()  # the cost so far is logged
    try:
        if step.get("read_only"):
            raise Bad("This step changes no files.")
        if engine._ask_file(run).exists():
            raise Bad("You also left `ask.md`. Ask one thing at a time.")
        edit = check(Path(run.worktree), path.read_bytes())
    except (Bad, OSError) as bad:
        told = f"{NOT_APPLIED.format(path=_set_aside(engine, run))} Why: {bad} Put that right and write `{path}` again, or finish the step without it."
        used = run.loops[f"{step['id']}="] = run.loops.get(f"{step['id']}=", 0) + 1
        if used > run.edit_rounds:
            run.edit_told = told
            raise Park(f"{step['id']} sent {used} bad diffs for protected files. The last one: {bad}") from bad
        engine.tools.prompt(run.step_agent or run.agent, told)
        return
    run.edit_digest = edit.digest
    engine._wait(run, "\n".join([f"{step['id']} asks to change {len(edit.reasons)} protected file{'s' * (len(edit.reasons) != 1)}.", *(f"- `{visible(name)}`: {why}" for name, why in edit.reasons.items())]))
    engine._block(run)


def _set_aside(engine: Engine, run: Run) -> Path:
    path = engine._edit_file(run)
    return path.replace(path.with_name(REFUSED_EDIT)) if path.exists() else path.with_name(REFUSED_EDIT)


def leave(engine: Engine, run: Run) -> str:
    """The run moves on with its diff unapplied. Returns what the next agent is told, or nothing where there was no diff."""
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
    step, work, path = run.current, Path(run.worktree), engine._edit_file(run)
    try:
        raw = path.read_bytes()
        edit = check(work, raw)
        if edit.digest != digest:
            run.edit_digest = ""
            run.loops.pop(f"{step['id']}=", None)
            asked(engine, run, step)
            engine.save(run)
            return "The diff changed after you saw it, so nothing was applied. Read the new one."
        hooked = engine._hooks_in_doubt(run)  # asked first, so a yes never covers hooks a script wrote
        _git(work, "apply", stdin=raw)
    except (Bad, OSError) as bad:
        leave(engine, run)
        engine.answer(run, f"Nothing was applied: {bad} {run.edit_told}", who=YES, guided=False, where="with workshop apply-edit")
        return f"Nothing was applied, and the agent was told why: {bad}"
    engine._keep_earlier(path)
    run.edit_digest, run.edit_told = "", APPLIED
    engine.store.event(run, "protected_edit_applied", step=step["id"], files=list(edit.reasons), digest=digest)
    if not hooked:
        _trust_hooks(engine, run)
    engine.save(run)  # before the agent hears, so a crash can't ask again for what is in the worktree
    engine.answer(run, APPLIED, who=YES, guided=False, where="with workshop apply-edit")
    return ""


def _trust_hooks(engine: Engine, run: Run) -> None:
    try:
        added = list(engine._untrusted_hooks(run))
    except STOPS:
        return  # the guard says why when the next agent starts
    if added:
        run.hooks_accepted += added
        engine.store.event(run, "hooks_accepted", hooks=added)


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
