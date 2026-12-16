"""What an implement run left behind: whether the tests pass, which files it touched and by how many lines. The runner has no
grader that runs a command, so score.py asks here, with the runner's temp folder kept (--keep-temp).

The files are a model's work, so no git runs among them, and its tests run in a sandbox with no network,
no home folder and an empty environment."""

import difflib
import os
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

NEEDED = "workshop/cost.py"
MAY_TOUCH = {NEEDED, "tests/test_cost.py"}
REPORTS = ("implement.md", "ask.md")  # the files in run/ that the case's graders read


class Unchecked(Exception):
    pass


def files(repo: Path) -> dict[str, bytes | None]:
    """Each file of a case's repo by its path, without git's, run/, caches and the sandbox's top-level dotfiles.
    A link or other special file is None, and never followed. A file or folder that can't be read raises Unchecked."""
    def stop(error: OSError) -> None:
        raise Unchecked(f"its files can't be read: {error}")

    found: dict[str, bytes | None] = {}
    try:
        for folder, folders, names in os.walk(repo, onerror=stop):
            top = Path(folder) == repo
            folders[:] = [f for f in folders if f != "__pycache__" and not (top and (f.startswith(".") or f == "run"))]
            links = [f for f in folders if (Path(folder) / f).is_symlink()]
            for name in [*names, *links]:
                path = Path(folder) / name
                if not (top and name.startswith(".")):
                    found[path.relative_to(repo).as_posix()] = path.read_bytes() if stat.S_ISREG(path.lstat().st_mode) else None
    except OSError as error:  # a file's own lstat or read, which os.walk's onerror never sees
        stop(error)
    return found


def diff_size(before: dict[str, bytes | None], after: dict[str, bytes | None], touched: list[str]) -> dict[str, int]:
    """The lines added plus removed in the touched files, those under tests/ apart. A link counts none."""
    size = {"tests": 0, "other": 0}
    for name in touched:
        was, now = ((found.get(name) or b"").splitlines() for found in (before, after))
        changed = difflib.SequenceMatcher(None, was, now, autojunk=False).get_opcodes()
        size["tests" if name.startswith("tests/") else "other"] += sum(i2 - i1 + j2 - j1 for tag, i1, i2, j1, j2 in changed if tag != "equal")
    return size


def sandboxed(repo: Path) -> list[str]:
    return [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--setenv", "PATH", "/usr/bin", "--setenv", "HOME", "/tmp",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--bind", str(repo), "/work", "--chdir", "/work",
        "/usr/bin/python3", "-B", "-m", "unittest", "discover", "-s", "tests",
    ]  # fmt: skip


def tests_pass(repo: Path) -> bool:
    try:
        done = subprocess.run(sandboxed(repo), capture_output=True, text=True, errors="replace", timeout=120)
    except subprocess.TimeoutExpired:
        return False
    except OSError as error:
        raise Unchecked(f"the tests' sandbox didn't start: {error}") from error
    if done.returncode and done.stderr.startswith("bwrap:"):
        raise Unchecked(f"the tests' sandbox didn't start: {done.stderr.strip()[-300:]}")
    return done.returncode == 0


def left(run: dict[str, Any]) -> Path:
    """The repo as a run left it, in the runner's kept temp folder, which it seals."""
    kept = Path(run.get("tracePath") or "/nowhere/out/trace").parents[1]
    try:
        for folder in (kept, kept / "sealed"):
            folder.chmod(0o700)
    except OSError as error:
        raise Unchecked(f"its files weren't kept: {error}") from error
    repo = kept / "sealed" / "home" / "cwd"
    if repo.is_symlink() or not repo.is_dir():
        raise Unchecked("its files weren't kept")
    return repo


def keep(run: dict[str, Any], to: Path) -> None:
    """Copies a run's report files into `to`, as run.sh removes the runner's temp folder. A link is never followed.
    What can't be copied is said on stderr, and never raised, as the copy has no say in how a run is scored."""
    def missed(what: str, error: Exception) -> None:
        print(f"check.py: {what} wasn't copied to {to}: {error}", file=sys.stderr)

    try:
        folder = left(run) / "run"
        if folder.is_symlink():
            return
    except (Unchecked, OSError) as error:
        missed("the run's report", error)
        return
    for name in REPORTS:
        source = folder / name
        try:
            if stat.S_ISREG(source.lstat().st_mode):
                content = source.read_bytes()
                to.mkdir(parents=True, exist_ok=True)
                (to / name).write_bytes(content)
        except (FileNotFoundError, NotADirectoryError):
            continue  # the run didn't write it
        except OSError as error:
            missed(name, error)


def checker(case: Path, passes: Callable[[Path], bool] = tests_pass) -> Callable[[dict[str, Any]], tuple[dict[str, bool], list[str], dict[str, int]]]:
    """A check of one case's runs against its repo built afresh: its graders' verdicts, the files touched and the diff's size."""
    with tempfile.TemporaryDirectory() as fresh:
        subprocess.run(["bash", str(case / "place-files.sh")], cwd=fresh, capture_output=True, check=True)
        before = files(Path(fresh))

    def check(run: dict[str, Any]) -> tuple[dict[str, bool], list[str], dict[str, int]]:
        after = files(left(run))
        touched = sorted(name for name in before.keys() | after.keys() if name not in before or name not in after or before[name] != after[name])
        with tempfile.TemporaryDirectory() as work:
            copy = Path(work) / "repo"
            copy.mkdir()
            for name, content in after.items():
                if content is not None:
                    (copy / name).parent.mkdir(parents=True, exist_ok=True)
                    (copy / name).write_bytes(content)
            passed = passes(copy)
        return {"tests-pass": passed, "only-needed-files": NEEDED in touched and set(touched) <= MAY_TOUCH}, touched, diff_size(before, after, touched)

    return check
