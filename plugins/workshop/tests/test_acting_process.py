"""`workshop` refuses a command that acts by the processes it runs under, so how the command is written makes no difference. Each case starts real processes under a stand-in for Claude Code."""

import isolation  # noqa: F401
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from workshop import features, transcripts  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import ACTING  # noqa: E402

SESSION = "0a1b2c3d-run"
WORKSHOP = str(PLUGIN / "bin" / "workshop")
CAUSE = f'"{WORKSHOP}" cause K-1 the spec was wrong'
# Writes its own session file, as Claude Code does, then runs the script as its child.
AGENT = """
import json, os, subprocess, sys
from pathlib import Path
session, script = sys.argv[1:]
started = Path(f"/proc/{os.getpid()}/stat").read_text().rpartition(")")[2].split()[19]
folder = Path.home() / ".claude" / "sessions"
folder.mkdir(parents=True, exist_ok=True)
(folder / f"{os.getpid()}.json").write_text(json.dumps({"sessionId": session, "cwd": os.getcwd(), "procStart": started}))
sys.exit(subprocess.run(["sh", "-c", script]).returncode)
"""


class Stand(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.state = self.home / ".local" / "state" / "workshop"
        self.work = self.home / ".herdr" / "worktrees" / "r" / "k-1"
        self.work.mkdir(parents=True)
        self.config()
        self.store = Store(self.state)
        run = Run(repo="r", key="K-1", repo_path=str(self.home), pipeline={"name": "ticket", "steps": []}, worktree=str(self.work), branch="workshop/K-1", base="main")
        self.store.save(run)
        for _ in range(3):  # send-backs for `cause` to file, so it succeeds where nothing refuses it
            self.store.event(run, "rework")
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "XDG_STATE_HOME": str(self.home / ".local" / "state"), "XDG_CONFIG_HOME": str(self.home / ".config")}

    def config(self, more=""):
        path = self.home / ".config" / "workshop" / "config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'[repos.r]\npath = "{self.home}"\nsource = "github"\nlabel = "ai"\n{more}')

    def record(self, role="run", grant=(), state=None):
        path = (state or self.state) / "agent-settings" / "sessions" / f"{SESSION}.guard"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"role": role, "grant": list(grant)}))
        return path

    def person(self, script, cwd=None, **env):
        return subprocess.run(["sh", "-c", script], cwd=cwd or self.home, env=self.env | env, capture_output=True, text=True, timeout=120)

    def agent(self, script, cwd=None, **env):
        return subprocess.run([sys.executable, "-c", AGENT, SESSION, script], cwd=cwd or self.work, env=self.env | {"CLAUDE_CODE_SESSION_ID": SESSION} | env, capture_output=True, text=True, timeout=120)

    def saved(self):
        return self.store.path("r", "K-1").read_text()

    def assert_refused(self, done):
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("didn't run", done.stderr)
        self.assertIn(SESSION, done.stderr)

    def assert_not_refused(self, done):
        self.assertNotIn("didn't run", done.stderr)


class RunAgent(Stand):
    def setUp(self):
        super().setUp()
        self.record()

    def test_a_run_agent_changes_nothing(self):
        before = self.saved()
        self.assert_refused(self.agent(CAUSE))
        self.assertEqual(self.saved(), before)

    def test_it_is_refused_however_the_command_is_started(self):
        script = self.home / "go.sh"
        script.write_text(f'"{WORKSHOP}" approve K-1\n')
        for started in (
            f'"{WORKSHOP}" approve K-1',
            f"sh {script}",
            f'w="{WORKSHOP}"; v=approve; $w $v K-1',
            f'PYTHONPATH="{PLUGIN}" {sys.executable} -m workshop approve K-1',
            f"""sh -c 'bash -c "{WORKSHOP} approve K-1"'""",
            f'env -i HOME="$HOME" PATH="$PATH" "{WORKSHOP}" approve K-1',
            f'WORKSHOP_VIA=board "{WORKSHOP}" approve K-1',
            f'cd /tmp && "{WORKSHOP}" approve K-1',
        ):
            with self.subTest(started=started):
                before = self.saved()
                self.assert_refused(self.agent(started))
                self.assertEqual(self.saved(), before)

    def test_one_that_left_its_parent_is_refused_by_its_session_id(self):
        out, code = self.home / "out", self.home / "code"
        self.agent(f"""setsid -f sh -c '"{WORKSHOP}" approve K-1 2>{out}; echo $? >{code}'""")
        deadline = time.time() + 60
        while not (code.exists() and code.read_text().endswith("\n")):
            self.assertLess(time.time(), deadline, "the detached command never ended")
            time.sleep(0.05)
        self.assertEqual(code.read_text().strip(), "2", out.read_text())
        self.assertIn(SESSION, out.read_text())

    def test_every_command_that_acts_is_refused(self):
        lines = [[name, *tail.replace("*", "x").split()] for name, tails in ACTING.items() for tail in ([tails] if isinstance(tails, str) else tails)]
        added = features.gather("COMMANDS", {}, "")
        lines += [[name] for name, one in added.items() if not one.reads and name not in ACTING]
        lines += [["reset-auto", "r", "cell"], ["cause", "K-1", "--json"], ["follow-ups", "--json", "file", "1"]]
        reading = [[name] for name in ("decisions", "digest", "reconcile", "follow-ups", "answers", "status", "advance", "tick")]
        reading += [["follow-up", "K-1", "say ; workshop approve K-1 | */workshop approve K-1"]]
        ask = f'import json, sys; sys.path.insert(0, {str(PLUGIN)!r}); from workshop import acting; print(json.dumps([bool(acting.refusal(w)) for w in json.loads(sys.argv[1])]))'
        (self.home / "ask.py").write_text(ask)
        done = self.agent(f"{sys.executable} {self.home / 'ask.py'} \"$WORDS\"", WORDS=json.dumps(lines + reading))
        self.assertEqual(done.returncode, 0, done.stderr)
        answers = json.loads(done.stdout)
        self.assertEqual([line for line, refused in zip(lines, answers) if not refused], [])
        self.assertEqual([line for line, refused in zip(reading, answers[len(lines):]) if refused], [])

    def test_what_its_step_grants_or_the_config_allows_runs(self):
        self.record(grant=["start"])
        self.assert_not_refused(self.agent(f'"{WORKSHOP}" start r K-2'))
        self.assert_refused(self.agent(f'"{WORKSHOP}" approve K-1'))
        self.config('[agents]\nallow = ["workshop approve"]\n')
        self.assert_not_refused(self.agent(f'"{WORKSHOP}" approve K-1'))
        self.assert_not_refused(self.agent(f'"{WORKSHOP}" follow-up K-1 missing.md'))

    def test_a_live_check_reads_the_record_in_the_outer_state(self):
        inner = self.home / "check"
        self.assert_refused(self.agent(CAUSE, XDG_STATE_HOME=str(inner), WORKSHOP_OUTER_STATE_ROOT=str(self.state)))
        self.record(grant=["cause"])
        self.assert_not_refused(self.agent(CAUSE, XDG_STATE_HOME=str(inner), WORKSHOP_OUTER_STATE_ROOT=str(self.state)))


class NoRecord(Stand):
    def test_a_session_that_lost_its_record_in_a_run_worktree_is_refused(self):
        self.assert_refused(self.agent(CAUSE))
        self.assert_refused(self.agent(f"cd /tmp && {CAUSE}"))

    def test_one_in_a_folder_of_a_run_worktree_is_refused(self):
        inner = self.work / "inner"
        inner.mkdir()
        self.assert_refused(self.agent(CAUSE, cwd=inner))

    def test_a_run_with_no_worktree_makes_no_folder_a_run_worktree(self):
        self.store.save(Run(repo="r", key="K-2", repo_path=str(self.home), pipeline={"name": "ticket", "steps": []}, worktree="", branch="workshop/K-2", base="main"))
        mine = self.work.parent / "mine"
        mine.mkdir()
        self.assert_not_refused(self.agent(CAUSE, cwd=mine))

    def test_a_run_that_merged_leaves_its_folder_and_one_at_work_keeps_its_own(self):
        mine = self.work.parent / "mine"
        mine.mkdir()
        self.store.save(Run(repo="r", key="K-2", repo_path=str(self.home), pipeline={"name": "ticket", "steps": []}, worktree=str(mine), branch="workshop/K-2", base="main", landed="merged"))
        self.assert_not_refused(self.agent(CAUSE, cwd=mine))
        self.assert_refused(self.agent(CAUSE))

    def test_a_run_file_that_cant_be_read_is_refused_under_the_worktrees_alone(self):
        self.store.path("r", "K-2").write_text("{")
        self.assert_refused(self.agent(CAUSE))
        self.assert_not_refused(self.agent(CAUSE, cwd=self.home))

    def test_a_cd_into_a_run_worktree_refuses_no_other_session(self):
        done = self.agent(f"cd {self.work} && {CAUSE}", cwd=self.home)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_dead_sessions_file_gives_no_folder_in_either_order(self):
        folder = self.home / ".claude" / "sessions"
        folder.mkdir(parents=True)
        dead = subprocess.Popen(["true"])
        dead.wait()
        live = subprocess.Popen(["sleep", "300"])
        self.addCleanup(live.wait)
        self.addCleanup(live.kill)
        for pid, started, cwd in ((dead.pid, "1", self.work), (live.pid, transcripts.started(live.pid), self.home)):
            (folder / f"{pid}.json").write_text(json.dumps({"sessionId": SESSION, "cwd": str(cwd), "procStart": started}))
        ask = self.home / "ask.py"
        ask.write_text(f"""import sys
from pathlib import Path
sys.path.insert(0, {str(PLUGIN)!r})
from workshop import acting
glob = Path.glob
Path.glob = lambda path, pattern: sorted(glob(path, pattern), key=lambda one: (one.stem == "{dead.pid}") != (sys.argv[1] == "first"))
print(acting.refusal(["approve", "K-1"]))
""")
        for order in ("first", "last"):
            with self.subTest(dead=order):
                done = self.person(f"{sys.executable} {ask} {order}", CLAUDE_CODE_SESSION_ID=SESSION)
                self.assertEqual((done.returncode, done.stdout.strip()), (0, ""), done.stderr)

    def test_a_record_that_cant_be_read_is_refused(self):
        record = self.record()
        record.write_text("{")
        self.assert_refused(self.agent(CAUSE, cwd=self.home))

    def test_the_lead_tab_and_a_workstream_lead_are_not(self):
        for cwd in (self.home, self.state):
            with self.subTest(cwd=cwd):
                done = self.agent(CAUSE, cwd=cwd)
                self.assert_not_refused(done)
                self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_talk_is_not(self):
        self.record(role="talk")
        done = self.agent(CAUSE)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_person_the_board_and_the_timer_are_not(self):
        for env in ({}, {"WORKSHOP_VIA": "board"}):
            with self.subTest(env=env):
                done = self.person(CAUSE, cwd=self.work, **env)
                self.assertEqual(done.returncode, 0, done.stderr)
        self.assert_not_refused(self.person(f'"{WORKSHOP}" advance', cwd=self.work))


if __name__ == "__main__":
    unittest.main()
