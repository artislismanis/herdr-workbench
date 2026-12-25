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

from ..boardview import APPLY, digest_of, edit_card, edit_digest, edit_hooks, visible
from ..engine import Engine
from ..engine_base import REFUSED_EDIT, STOPS, Park
from ..events import ID, Event, Field
from ..review import with_own_lines
from ..store import Run, read_state, stamp
from . import Command, pre_existing

YES = "A person said yes, and workshop"
APPLIED = "Workshop applied the diff in `protected-edit.md` to the worktree. Commit that change, as it is, with your work."
NOT_APPLIED = "The diff in `protected-edit.md` was not applied, and no file changed. It is in `{path}`."
PARTLY = "A person said yes to the diff in `protected-edit.md`, but workshop was cut off and never finished it. {left} may hold part of that change. Don't commit or edit that yourself. To finish it or undo it, send a new diff against the files as they are. The old one is in `{path}`."
STUCK = "The diff you said yes to may be only partly applied, and workshop can't finish it: {why}. Clear that and run `workshop apply-edit` again, or send a note."
CHANGED = "The diff changed after the run stopped, so it is not shown. A yes has workshop check the new one, and applies nothing."
UNSHOWN = "The diff can't be shown, so it takes no yes and the run waits: {why}. Clear that, then run the command again. A note still works."
NO_TERMINAL = "Workshop found no terminal width here, so it takes no yes. Run the command in a terminal of your own."
NARROW = "This terminal is {width} columns wide, and the diff needs at least {least}. Make it wider, then run the command again."
RESIZED = "The width changed after the diff printed, so its rows may have moved. Open the diff again and read from line 1."
LEAST_WIDTH = 40
RECHECK = "recheck"  # in place of a digest, by a person who wasn't shown the diff: checks it again and applies nothing
TWO_ASKS = "You also left `ask.md`. Ask one thing at a time."
YESES = ("yes", APPLY)
WIDE = re.compile("[\u00a1-\U0010ffff]")  # may take two columns. Terminals disagree on which do, so a row allows two for each: see protected_edit.md
TAB = "<U+0009>"
LISTED = "protected-files.json"  # by PR, what its description still lacks
LINE = re.compile(r"[-*+] `([^`]+)`(?:: .*|)")
REASON = re.compile(r"[-*] `([^`]+)`:\s*(\S.*)")


class Bad(Exception):
    """Why a diff can't be shown to a person, in words for its agent."""


class Edit(NamedTuple):
    digest: str  # of the file the agent wrote
    reasons: dict[str, str]  # by path
    files: dict[str, list[list[Any]]]  # those paths, and the old name of each rename or copy: each file as it is and as the diff leaves it, as `_contents` gives them
    lines: tuple[int, int]  # added and taken out, a copy or a rename counted in full


def protected(path: str) -> bool:
    *folders, name = path.split("/")
    if {"", ".", "..", ".git"} & {*folders, name}:
        return False
    return (name == ".mcp.json" or ".claude" in folders) and "/.claude/settings.local.json/" not in f"/{path}/"


def _git(folder: str, *args: str, stdin: bytes = b"") -> str:
    """Git in a throwaway folder, out of reach of the repo's objects and of every config: see protected_edit.md."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env |= {"HOME": folder, "XDG_CONFIG_HOME": folder, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_ATTR_NOSYSTEM": "1"}
    done = subprocess.run(["git", *args], cwd=folder, input=stdin, capture_output=True, env=env)
    if done.returncode:
        raise Bad(f"git can't apply it: {done.stderr.decode(errors='replace').strip()}")
    return os.fsdecode(done.stdout)


def _tree(folder: str, files: dict[str, list[list[Any]]], side: int) -> str:
    """The git tree of the files as they are, with 0, or as the diff leaves them, with 1. It stays in the index."""
    held = [f"{_mode(sides[side])} {_git(folder, 'hash-object', '-w', '--no-filters', '--stdin', stdin=base64.b64decode(sides[side][1])).strip()}\t{path}\0" for path, sides in files.items() if sides[side]]
    _git(folder, "read-tree", "--empty")
    _git(folder, "update-index", "-z", "--index-info", stdin=os.fsencode("".join(held)))
    return _git(folder, "write-tree").strip()


def _linked(work: Path, path: str) -> bool:
    return any(part.is_symlink() for part in (work / path, *(work / parent for parent in Path(path).parents)))


def _named(paths: list[str]) -> str:
    return ", ".join(f"`{visible(path)}`" for path in paths)


def check(work: Path, raw: bytes) -> Edit:
    """The edit, where every file in it is protected, has a reason and fits the worktree. Raises Bad otherwise. Changes nothing."""
    with tempfile.TemporaryDirectory() as folder:
        _git(folder, "init", "-q", "--template=")
        return _checked(work, raw, folder)


def _checked(work: Path, raw: bytes, folder: str) -> Edit:
    try:
        text = raw.decode()
    except UnicodeDecodeError as bad:
        raise Bad("It isn't UTF-8 text.") from bad
    if "\0" in text:
        raise Bad("It holds binary content.")
    found = re.search(r"^(?:diff --git |--- )", text, re.MULTILINE)
    if found is None:
        raise Bad("It holds no diff.")
    reasons = {match[1]: " ".join(visible(match[2]).replace("\t", TAB).split()) for line in text[: found.start()].splitlines() if (match := REASON.fullmatch(line))}
    # Backwards, git gives the old name of a rename or a copy: see protected_edit.md.
    rows, back = ([row.split("\t", 2) for row in _git(folder, "apply", "--numstat", "-z", *way, stdin=raw).split("\0") if row] for way in ((), ("-R",)))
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
    before = _tree(folder, files, 0)
    _git(folder, "apply", "--cached", stdin=raw)
    after = _git(folder, "write-tree").strip()
    changed = _git(folder, "diff-tree", "-r", "-z", "--no-renames", before, after).split("\0")
    if not changed[0]:
        raise Bad("It changes nothing.")
    for header, path in zip(changed[::2], changed[1::2]):
        _, mode, _, blob, _ = header.split()
        if mode in ("120000", "160000"):
            raise Bad("It makes a link.")
        old = files[path][0]
        new = [] if mode == "000000" else [old[0] if old and _mode(old) == mode else int(mode[-3:], 8), base64.b64encode(os.fsencode(_git(folder, "cat-file", "blob", blob))).decode()]
        files[path] = [old, new]
    stays = [path for path, (_, new) in files.items() if new]
    in_way = {found.relative_to(work).as_posix() for path in stays for found in (*(work / path).rglob("*"), *(work / path).parents) if found.is_file()}
    taken = {name.as_posix() for path in touched for name in (Path(path), *Path(path).parents)}
    spares = {spare for path in touched if (spare := _spare(path)) in taken or os.path.lexists(work / spare)}  # a write removes them
    if in_way := sorted(in_way - (files.keys() - stays) | spares):
        raise Bad(f"{_named(in_way)} is in the way.")
    counts = [row.split("\t")[:2] for row in _git(folder, "diff-tree", "-r", "--numstat", "--text", "--no-renames", before, after).splitlines()]
    return Edit(digest_of(raw), {path: reasons[path] for path in paths}, files, (sum(int(added) for added, _ in counts), sum(int(gone) for _, gone in counts)))


def _shown(files: dict[str, list[list[Any]]]) -> str:
    with tempfile.TemporaryDirectory() as folder:
        _git(folder, "init", "-q", "--template=")
        return visible(_git(folder, "diff-tree", "-p", "--text", "--no-renames", _tree(folder, files, 0), _tree(folder, files, 1)))


def edit_text(run: Run, path: Path) -> str:
    """The diff that waits for a yes, made from the bytes a yes writes and never from what the agent wrote. Raises Bad or OSError where it can't be made, and no yes counts then."""
    if edit_digest(run.edit_shown) != run.edit_digest or not run.edit_write and not (path.exists() and digest_of(path.read_bytes()) == run.edit_shown["diff"]):
        return CHANGED
    return _shown(run.edit_shown["files"])


def _rows(text: str, gutter: str, more: str, width: int) -> list[str]:
    """One line cut to the width of the terminal. Its first row has one gutter and the rest another of the same width, so no text in it passes for a line of its own."""
    rows, used, room = [""], 0, width - len(gutter)
    for c in text:
        takes = 2 if WIDE.match(c) else 1
        if used + takes > room:
            rows.append("")
            used = 0
        rows[-1] += c
        used += takes
    return [f"{more if i else gutter}{row}" for i, row in enumerate(rows)]


def _width() -> int:
    """The columns of the terminal that the yes is typed in, whatever `COLUMNS` says, or 0 where there is no terminal."""
    try:
        return os.get_terminal_size(sys.stdin.fileno()).columns
    except OSError:
        return 0


def printed(engine: Engine, run: Run, text: str, width: int) -> list[str]:
    """What a person reads before their yes: the work item, the ask, then each line of the diff with its number."""
    work_item = engine.store.files(run) / "work-item.md"
    title = work_item.read_text(encoding="utf-8", errors="replace").partition("\n")[0].removeprefix("# ").removeprefix(f"{run.key}: ") if work_item.exists() else ""
    lines = text.removesuffix("\n").split("\n")
    wide = len(str(len(lines)))
    head = [f"{run.repo}/{run.key}  {title}".rstrip(), *edit_card(run, listed=text != CHANGED)]
    rows = [row for line in head for row in _rows(visible(line).replace("\n", " ").replace("\t", TAB), " " * (wide + 3), " " * (wide + 1) + "> ", width)]
    return [*rows, "", *(row for n, line in enumerate(lines, 1) for row in _rows(line.replace("\t", TAB), f"{n:>{wide}} | ", " " * (wide + 3), width))]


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
            raise Park(f"{step['id']} sent {used} bad diffs for protected files. The last one: {bad}", "rounds") from bad
        engine._new_turn(run, run.step_agent or run.agent, told)
        return
    _show(engine, run, step, _record(engine, run, edit), edit.lines)


def _record(engine: Engine, run: Run, edit: Edit) -> dict[str, Any]:
    """All that a yes covers. A yes never accepts the hooks of the diff where a script has changed the hooks already."""
    return {"diff": edit.digest, "reasons": edit.reasons, "files": edit.files, "accepts": bool(edit_hooks(edit.files)) and not engine._hooks_in_doubt(run)}


def _show(engine: Engine, run: Run, step: dict[str, Any], record: dict[str, Any], lines: tuple[int, int]) -> None:
    run.edit_shown, run.edit_digest, run.edit_write = record, edit_digest(record), False
    engine._wait(run, "\n".join([f"{step['id']} asks to change {len(record['reasons'])} protected file{'s' * (len(record['reasons']) != 1)}. Lines added: {lines[0]}. Lines taken out: {lines[1]}.", *(f"- `{visible(name)}`: {why}" for name, why in record['reasons'].items())]), "rule")
    engine._block(run)


def _set_aside(engine: Engine, run: Run) -> Path:
    path = engine._edit_file(run)
    return path.replace(path.with_name(REFUSED_EDIT)) if path.exists() else path.with_name(REFUSED_EDIT)


def _contents(file: Path) -> list[Any]:
    """The mode and the bytes of a file, or nothing where there is none."""
    return [stat.S_IMODE(file.stat().st_mode), base64.b64encode(file.read_bytes()).decode()] if file.is_file() else []


def _mode(contents: list[Any]) -> str:
    return "100755" if contents[0] & stat.S_IXUSR else "100644"


def _holds(work: Path, path: str, contents: list[Any]) -> bool:
    try:
        return not _linked(work, path) and _contents(work / path) == contents
    except OSError:
        return False


def _spare(path: str) -> str:
    """Where the new bytes of a file go first, so a stop leaves the old bytes or the new, and never a part."""
    return Path(path).with_name(f".{Path(path).name}.workshop").as_posix()


def _cleared(work: Path, path: str) -> bool:
    """Removes the spare a killed write left beside this file. False where it's still there."""
    spare = work / _spare(path)
    try:
        if protected(path) and not _linked(work, path):
            spare.unlink(missing_ok=True)
    except OSError:
        pass  # the answer below says so
    return not os.path.lexists(spare)


def _write(work: Path, files: dict[str, list[list[Any]]], side: int) -> None:
    """Every file as it was, with 0, or as the diff leaves it, with 1. Safe to run again from any point."""
    if not work.is_dir():
        raise Bad("the worktree has gone")
    for path in files:
        if not protected(path):
            raise Bad(f"{_named([path])} isn't a protected file")
        if _linked(work, path):
            raise Bad(f"{_named([path])} is a link or sits in a linked folder")
    if stuck := [_spare(path) for path in files if not _cleared(work, path)]:
        raise Bad(f"{_named(stuck)} is in the way")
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
            spare = work / _spare(path)
            try:
                with spare.open("xb") as to:
                    to.write(base64.b64decode(want[1]))
                spare.chmod(want[0])
                spare.replace(file)
            finally:
                spare.unlink(missing_ok=True)
        if _contents(file)[1:] != want[1:]:
            raise Bad(f"{_named([path])} doesn't hold what was written")


def _settle(engine: Engine, run: Run, step: dict[str, Any]) -> str:
    """Writes the files of a yes, and returns what the agent is told. Safe to run again from any point. Raises Park where they can be neither written nor put back."""
    record, work = run.edit_shown, Path(run.worktree)
    if edit_digest(record) != run.edit_digest:
        raise Park(STUCK.format(why="its record of that diff has changed"), "broken")
    files = record["files"]
    if odd := [path for path, sides in files.items() if not any(_holds(work, path, side) for side in sides)]:
        raise Park(STUCK.format(why=f"{_named(odd)} holds neither the old text nor the new"), "broken")
    try:
        _write(work, files, 1)
    except (Bad, OSError) as failed:
        try:
            _write(work, files, 0)
        except (Bad, OSError) as stuck:
            raise Park(STUCK.format(why=stuck), "broken") from stuck
        _clear(run, NOT_APPLIED.format(path=_set_aside(engine, run)))
        return f"Nothing was applied: {failed}. {run.edit_told}"
    hooks = [hashlib.sha256(edit_hooks(files).encode()).hexdigest()] if record["accepts"] else []
    if not _logged(engine, run):
        if hooks:
            engine.store.event(run, "hooks_accepted", hooks=hooks)
        engine.store.event(run, "protected_edit_applied", step=step["id"], files=list(record["reasons"]), digest=record["diff"], reasons=list(record["reasons"].values()), pr=run.pr)
    engine._keep_earlier(engine._edit_file(run))
    run.hooks_accepted += hooks
    _clear(run, APPLIED)
    return APPLIED


def _clear(run: Run, told: str) -> None:
    run.edit_shown, run.edit_digest, run.edit_write, run.edit_told = {}, "", False, told


def _logged(engine: Engine, run: Run) -> bool:
    """Whether the log has this yes already, as it was cut off after that."""
    last = [event["type"] for event in engine.store.events(run) if event.get("held_as", event["type"]) in ("wait", "protected_edit_applied")][-1:]
    return last == ["protected_edit_applied"]


def _left(run: Run) -> str:
    """What a yes that was cut off may have changed, in words, or nothing where every file is as it was. Removes its spares first."""
    if edit_digest(run.edit_shown) != run.edit_digest:
        return "A protected file"
    work, files = Path(run.worktree), run.edit_shown["files"]
    spares = [_spare(path) for path in files if not _cleared(work, path)]
    return _named([*(path for path, (old, _) in files.items() if not _holds(work, path, old)), *spares])


def leave(engine: Engine, run: Run) -> str:
    """The run moves on without a yes to its diff, and no file of the diff is written. Returns what the next agent is told, or nothing where there was no diff."""
    if not run.edit_digest and not engine._edit_file(run).exists():
        return ""
    left = _left(run) if run.edit_digest and run.edit_write else ""
    _clear(run, (PARTLY if left else NOT_APPLIED).format(left=left, path=_set_aside(engine, run)))
    if left:
        engine.store.event(run, "check_failed", reason=f"Workshop was cut off as it applied a diff, and never finished it. {left} may hold part of that change.")
    return run.edit_told


def apply(engine: Engine, run: Run, digest: str) -> str:
    """Applies the diff a person said yes to. Returns why it didn't, or nothing."""
    if not engine.person:
        raise KeyError("only a person applies a diff to a protected file: from the board, or a terminal of their own")
    if run.stands != "wait" or not run.edit_digest or run.current is None:
        raise KeyError(f"{run.key} has no diff waiting for your yes")
    if digest not in (run.edit_digest, RECHECK):
        raise KeyError(f"that yes was for another diff, so nothing was applied. Read the one {run.key} waits on")
    step = run.current
    if run.edit_write and digest == RECHECK:
        return STUCK.format(why="its record of that diff has changed")
    if not run.edit_write:
        try:
            edit = check(Path(run.worktree), engine._edit_file(run).read_bytes())
            if (record := _record(engine, run, edit)) != run.edit_shown or edit_digest(record) != digest:
                if engine._ask_file(run).exists():
                    raise Bad(TWO_ASKS)
                run.loops.pop(f"{step['id']}=", None)
                _show(engine, run, step, record, edit.lines)
                engine.save(run)
                return "The diff or its files changed after you saw it, so nothing was applied. Read the new one."
        except (Bad, OSError) as bad:
            leave(engine, run)
            engine.answer(run, f"Nothing was applied: {bad} {run.edit_told}", who=YES, guided=False, where="with workshop apply-edit")
            return f"Nothing was applied, and the agent was told why: {bad}"
        engine._log_answer(run, "protected_edit_applied")
        run.edit_write = True
        engine.save(run)  # before any file changes, so the card can say so after a stop partway
    try:
        told = _settle(engine, run, step)
    except Park as stuck:
        if not run.reason.startswith(str(stuck)):
            run.reason = "\n".join([str(stuck), *run.reason.splitlines()[1:]])
            run.stopped_by(stuck.reason_code)
            engine.store.event(run, "check_failed", reason=str(stuck))
            engine.save(run)
        return str(stuck)
    engine.answer(run, told, who=YES, guided=False, where="with workshop apply-edit")
    return "" if told == APPLIED else told


def _approved(engine: Engine, run: Run) -> dict[str, list[str]]:
    """Each file a yes changed, in this run or another on its PR, with the reasons given."""
    began = {r.key: r.begun for r in engine.store.all() if run.pr and (r.repo, r.pr) == (run.repo, run.pr)} | {run.key: run.begun}
    found: dict[str, list[str]] = {}
    for event in engine.store.history():
        if event["type"] != "protected_edit_applied" or event["repo"] != run.repo:
            continue
        if run.pr and event.get("pr") == run.pr or event["key"] in began and stamp(event["at"]) >= int(began[event["key"]]):
            for path, why in zip(event["files"], event.get("reasons") or [""] * len(event["files"])):
                found.setdefault(path, []).append(why)
    return found


def _lines(engine: Engine, run: Run) -> dict[str, Any]:
    """The line of the PR text for each of those files the branch still changes, and every protected file it changes, then for each work item of an old fault. Nothing where there is neither."""
    work_items = {"tickets": found} if (found := pre_existing.lines(engine, run)) else {}
    if not (approved := _approved(engine, run)):
        return work_items
    branch = [path for path, _, _ in engine.tools.changed_lines(Path(run.worktree), run.base) if protected(path)]
    said = {path: "; ".join(why for why in dict.fromkeys(approved[path]) if why).replace("<", "&lt;") for path in branch if path in approved}
    return work_items | {"lines": {visible(path): f"- `{visible(path)}`: {why or 'the reason is missing'}" for path, why in said.items()}, "branch": [visible(path) for path in branch]}


def _put(text: str, found: dict[str, Any]) -> str:
    text = pre_existing.with_lines(text, found.get("tickets", {}))

    def stale(line: str) -> bool:
        path = match[1] if (match := LINE.fullmatch(line.strip())) else ""
        return protected(path) and (path in found["lines"] or path not in found["branch"])

    return with_own_lines(text, "Protected files", stale, list(found["lines"].values())) if "lines" in found else text


def with_files(engine: Engine, run: Run, body: str) -> str:
    """A PR text about to be sent, with its protected files. Workshop adds them, so none costs a round of `pr-text`."""
    text = _put(body, _lines(engine, run))
    _owe(engine, run.pr, {})
    return text


def _owe(engine: Engine, pr: str, entry: dict[str, Any]) -> None:
    """Keeps what this PR still lacks, or with nothing forgets it."""
    owed = read_state(engine.store, LISTED)
    if entry or pr in owed:
        engine.store.write(LISTED, {url: one for url, one in (owed | {pr: entry}).items() if one})


def list_files(engine: Engine, run: Run) -> None:
    """Puts them into the description of an open PR after a push. A failure holds nothing up."""
    try:
        if run.pr and (found := _lines(engine, run)):
            _owe(engine, run.pr, {"repo": run.repo, "key": run.key, "found": found})
            _send(engine, run.pr)
    except STOPS as failed:
        engine.store.event(run, "check_failed", reason=f"the protected files of {run.pr}: {failed}")


def _send(engine: Engine, pr: str) -> None:
    entry = read_state(engine.store, LISTED)[pr]
    if not engine.store.exists(entry["repo"], entry["key"]):
        _owe(engine, pr, {})
        return
    run = engine.store.load(entry["repo"], entry["key"])
    try:
        before = engine.tools.pr_state(pr, fresh=True).get("body") or ""  # as it is now, as others edit it too
        if (body := _put(before, entry["found"])) != before:
            engine.tools.edit_pr_body(Path(run.worktree or run.repo_path), pr, body)
    except STOPS as failed:
        if str(failed) != entry.get("failed"):  # said once, not on each tick
            engine.store.event(run, "check_failed", reason=f"adding the protected files to {pr}: {failed}")
        _owe(engine, pr, entry | {"failed": str(failed)})
        return
    _owe(engine, pr, {})


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    """Tries again what GitHub refused."""
    for pr in read_state(engine.store, LISTED):
        _send(engine, pr)


def prompt_added(engine: Engine, run: Run, step: dict[str, Any]) -> str:
    if step["id"] != "pr-text" or not (found := _lines(engine, run)) or not found.get("lines"):
        return ""
    return "Add a `## Protected files` section to the description, with each line below word for word:\n\n" + "\n".join(found["lines"].values())


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable[[Callable[[], Any]], Any]) -> int:
    run, digest = engine.store.find(argv[1]), argv[2] if len(argv) > 2 else ""
    if engine.person and run.edit_digest and (not digest or sys.stdin.isatty()):
        digest = digest or run.edit_digest
        if (width := _width()) < LEAST_WIDTH:
            print(f"{NARROW.format(width=width, least=LEAST_WIDTH) if width else NO_TERMINAL}\nNothing was applied.")
            return 1
        try:
            text = edit_text(run, engine._edit_file(run))
        except (Bad, OSError) as failed:
            print(f"{UNSHOWN.format(why=failed)}\nNothing was applied.")
            return 1
        digest = RECHECK if text == CHANGED else digest
        print("\n".join(printed(engine, run, text, width)))
        try:
            typed = input(f"\nThe diff has {len(text.splitlines())} lines. Type `yes` to apply it: " if text != CHANGED else "\nType `yes` to check the new diff: ")
        except (EOFError, KeyboardInterrupt):
            typed = ""
        if typed.strip().lower() not in YESES:
            print("Nothing was applied.")
            return 1
        if _width() != width:
            print(f"{RESIZED}\nNothing was applied.")
            return 1
    found: list[str] = []
    locked(lambda: found.append(apply(engine, engine.store.find(argv[1]), digest)))
    if found[0]:
        print(f"workshop: {found[0]}", file=sys.stderr)
        return 1
    return 0


COMMANDS = {"apply-edit": Command("apply-edit <[repo/]key> [<digest>]", 1, command, names_run=True)}
EVENTS = {
    "protected_edit_applied": Event(
        "2026-12-23",
        "You said yes to an agent's diff to a protected file, and workshop applied it.",
        {"step": Field("the step's id"), "files": Field("the paths it changed"), "digest": Field("the SHA-256 of the file that held the diff")},
        {"reasons": Field("the agent's reason for each of those paths, in the same order"), "pr": Field("the PR's URL, empty where none was open", mark=ID)},
    ),
}
