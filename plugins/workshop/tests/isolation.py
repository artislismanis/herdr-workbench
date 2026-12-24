"""Imported first by every test module, so the run is isolated whichever module or file runs first."""

import atexit
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # Ahead of an installed workshop on PYTHONPATH.

DAY = 24 * 60 * 60


def unseal_and_remove(root):
    """Removes a root even where a folder in it is sealed, as rmtree reports a folder it can't open and moves on. Modes change only on real folders inside the root, never on a link or on the root's own parent."""
    tried = set()

    def onexc(func, path, exc):
        if isinstance(exc, FileNotFoundError):  # Another worktree's sweep got there first.
            return
        if path in tried:
            raise exc
        tried.add(path)
        if path != root:
            os.chmod(os.path.dirname(path), 0o700)  # Needed to unlink a child of a folder that is not writable.
        if stat.S_ISDIR(os.lstat(path).st_mode):
            os.chmod(path, 0o700)
            shutil.rmtree(path, onexc=onexc)
        else:
            func(path)

    shutil.rmtree(root, onexc=onexc)


def sweep(folder, now=None):
    """Removes the roots a killed run left, as atexit never runs on SIGKILL. A day old or more: a fresher one may be another worktree's run in progress. A root that can't be removed is named on stderr, and never stops the rest."""
    now = time.time() if now is None else now
    for old in Path(folder).glob("workshop-tests-*"):
        try:
            if old.is_symlink() or not old.is_dir() or now - old.stat().st_mtime < DAY:
                continue
            unseal_and_remove(str(old))
        except FileNotFoundError:
            continue
        except (OSError, RecursionError) as exc:  # A deep chain of sealed folders nests the retries until Python's limit.
            print(f"workshop tests: could not remove {old}: {exc}", file=sys.stderr)


sweep(tempfile.gettempdir())
# Every temp folder a test makes lands under one root, which goes when the run ends, so tests leave nothing in /tmp.
ROOT = tempfile.mkdtemp(prefix="workshop-tests-")
os.environ["TMPDIR"] = tempfile.tempdir = ROOT
atexit.register(shutil.rmtree, ROOT, ignore_errors=True)

# Keeps the tests off your real config and run state. WORKSHOP_CONFIG and CLAUDE_CONFIG_DIR bypass HOME, so they are dropped.
REAL_ENV = dict(os.environ)
HOME = os.path.join(ROOT, "home")
os.makedirs(HOME, exist_ok=True)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_STATE_HOME=os.path.join(HOME, ".local", "state"))
for name in ("WORKSHOP_CONFIG", "CLAUDE_CONFIG_DIR"):
    os.environ.pop(name, None)

# An agent that runs the tests is sent to a stand-in for gh, by its PATH and these. Its own session must not reach a test either.
for name in ("GH_TOKEN", "GITHUB_TOKEN", "GH_CONFIG_DIR", "WORKSHOP_NEW_SESSION", "CLAUDE_CODE_SESSION_ID", *(name for name in os.environ if name.startswith("GIT_CONFIG_"))):
    os.environ.pop(name, None)
os.environ["PATH"] = os.pathsep.join(folder for folder in os.environ.get("PATH", os.defpath).split(os.pathsep) if Path(folder).name not in ("agent-bin", "lead-bin"))

# Keeps the tests off your own ~/.config/workshop pipelines and prompts, for every repo or one, which would otherwise replace the shipped ones under test.
for name in ("WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS", "WORKSHOP_REPOS"):
    os.environ[name] = tempfile.mkdtemp()

# Keeps the tests off GitHub, as each real call uses up your own hourly limit.
os.environ["PATH"] = os.pathsep.join((str(Path(__file__).resolve().parent / "stand-ins"), os.environ.get("PATH", os.defpath)))
