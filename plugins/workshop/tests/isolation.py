"""Imported first by every test module, so the run is isolated whichever module or file runs first."""

import atexit
import os
from pathlib import Path
import shutil
import tempfile
import time

DAY = 24 * 60 * 60


def sweep(folder, now=None):
    """Removes the roots a killed run left, as atexit never runs on SIGKILL. A day old or more: a fresher one may be another worktree's run in progress."""
    now = time.time() if now is None else now
    for old in [p for p in Path(folder).glob("workshop-tests-*") if p.is_dir() and not p.is_symlink() and now - p.stat().st_mtime >= DAY]:
        shutil.rmtree(old, ignore_errors=True)


sweep(tempfile.gettempdir())
# Every temp folder a test makes lands under one root, which goes when the run ends, so tests leave nothing in /tmp.
ROOT = tempfile.mkdtemp(prefix="workshop-tests-")
os.environ["TMPDIR"] = tempfile.tempdir = ROOT
atexit.register(shutil.rmtree, ROOT, ignore_errors=True)

# Keeps the tests off your real config and run state. WORKSHOP_CONFIG and CLAUDE_CONFIG_DIR bypass HOME, so they are dropped.
REAL_ENV = dict(os.environ)
HOME = os.path.join(ROOT, "home")
os.mkdir(HOME)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_STATE_HOME=os.path.join(HOME, ".local", "state"))
for name in ("WORKSHOP_CONFIG", "CLAUDE_CONFIG_DIR"):
    os.environ.pop(name, None)

# Keeps the tests off your own ~/.config/workshop pipelines and prompts, for every repo or one, which would otherwise replace the shipped ones under test.
for name in ("WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS", "WORKSHOP_REPOS"):
    os.environ[name] = tempfile.mkdtemp()
