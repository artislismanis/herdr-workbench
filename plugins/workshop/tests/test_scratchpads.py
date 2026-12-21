import isolation  # noqa: F401
import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import transcripts  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools, to_draft  # noqa: E402

URL = "https://example.test/o/r/pull/9"


class Scratchpads(unittest.TestCase):
    """A run's agents' scratchpads go when it ends, found from the transcripts, and nothing else does."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.temp = self.root / "tmp"
        self.sessions = self.temp / f"claude-{os.getuid()}" / "s"
        patch = mock.patch.dict(os.environ, {"CLAUDE_CODE_TMPDIR": str(self.temp)})
        patch.start()
        self.addCleanup(patch.stop)
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)
        self.tools.work.mkdir()

    def files(self, key="7"):
        return self.engine.store.root / "runs" / f"r--{key}"

    def session(self, name, given=(), work=None, later=None):
        """A transcript in the checkout's folder, and the scratchpad its environment note names. `later` is a second note, as a resume writes."""
        pad = self.sessions / name / "scratchpad"
        pad.mkdir(parents=True)
        (pad / "node_modules").mkdir()
        notes = [{"additionalWorkingDirectories": [str(g) for g in given], "scratchpadDirectory": str(pad)}]
        if later is not None:
            notes.append(later(pad))
        folder = transcripts.transcripts(work or self.tools.work)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.jsonl").write_text("\n".join(json.dumps({"type": "attachment", "attachment": {"type": "environment", "snapshot": note}}) for note in notes) + "\n", encoding="utf-8")
        return pad

    def run_of(self, key="7", **fields):
        run = Run(repo="r", key=key, repo_path=str(self.root), base="main", pipeline=to_draft(), step=5, pr=URL, opened=True, worktree=str(self.tools.work), **{"status": "done", **fields})
        self.engine.store.save(run)
        self.files(key).mkdir(exist_ok=True)
        return run

    def gone(self, *pads):
        return [not pad.exists() for pad in pads]

    def land(self, state="MERGED", **fields):
        self.tools.pr = {"state": state, "isDraft": False, "reviewDecision": "", "headRefOid": "one", "baseRefName": "main", "body": "", "mergeCommit": {"oid": "abc"}}
        return self.engine.land(self.run_of(**fields))

    def test_a_merged_run_loses_each_agents_scratchpad_and_nobody_elses(self):
        mine = self.files()
        first, second = self.session("a", [mine]), self.session("b", [mine])
        yours = self.session("c")  # started by hand, so no run folder
        other = self.session("d", [self.files("8")])
        self.land()
        self.assertEqual((self.gone(first, second, yours, other), self.tools.removed), ([True, True, False, False], [self.tools.work]))

    def test_a_closed_run_loses_its_scratchpads_too(self):
        pad = self.session("a", [self.files()])
        self.land("CLOSED")
        self.assertTrue(self.gone(pad)[0])

    def test_a_resumed_session_loses_the_scratchpad_its_resume_made_as_well(self):
        later = self.sessions / "a2" / "scratchpad"
        later.mkdir(parents=True)
        first = self.session("a", [self.files()], later=lambda pad: {"additionalWorkingDirectories": [], "scratchpadDirectory": str(later)})
        self.land()
        self.assertEqual(self.gone(first, later), [True, True])

    def test_a_run_dropped_keeps_its_worktree_and_loses_its_scratchpads(self):
        pad = self.session("a", [self.files()])
        run = self.engine.drop(self.run_of(state="held", reason="other", landed=""), "no longer needed")
        self.assertEqual((self.gone(pad), run.worktree, self.tools.removed), ([True], str(self.tools.work), []))

    def test_a_kept_worktree_still_loses_its_scratchpads(self):
        pad = self.session("a", [self.files()])
        self.tools.remove_fails = True
        run = self.land()
        self.assertEqual((self.gone(pad), run.worktree), ([True], str(self.tools.work)))

    def test_a_run_sharing_a_checkout_takes_only_its_own_sessions(self):
        mine, delivery = self.files("fix-7"), self.files("7")
        fix_pad, delivery_pad = self.session("a", [mine]), self.session("b", [delivery])
        self.engine.store.save(self.run_of("7", landed=""))
        self.files("fix-7").mkdir(exist_ok=True)
        self.engine._release(replace(self.run_of("fix-7"), landed="merged"))
        self.assertEqual(self.gone(fix_pad, delivery_pad), [True, False])

    def test_the_after_merge_checkout_is_swept_as_well(self):
        after = self.root / "after"
        after.mkdir()
        pad = self.session("a", [self.files()], work=after)
        self.engine._tidy(replace(self.run_of(), worktree=str(after), branch="workshop/7-after-merge"))
        self.assertTrue(self.gone(pad)[0])

    def test_a_path_outside_the_scratchpads_survives_what_a_transcript_names(self):
        checkout, home, aside = self.tools.work / "file.txt", Path.home() / "keep.txt", self.root / "aside"
        checkout.write_text("x")
        home.write_text("x")
        aside.mkdir()
        (aside / "keep.txt").write_text("x")
        (self.sessions / "link").mkdir(parents=True)
        (self.sessions / "link" / "scratchpad").symlink_to(aside)
        other_user = self.temp / f"claude-{os.getuid() + 1}" / "s" / "x"
        other_user.mkdir(parents=True)
        for where in (str(checkout), str(home), str(Path.home()), str(self.tools.work), str(self.sessions / "link" / "scratchpad"), str(self.sessions), str(self.sessions.parent), str(self.temp), "/", str(other_user), "relative/path"):
            with self.subTest(where), self.assertRaises(ToolError):
                Tools().remove_scratchpad(where)
        self.assertTrue(all(path.exists() for path in (checkout, home, aside / "keep.txt", other_user)))

    def test_a_removal_that_fails_is_logged_and_the_run_still_ends(self):
        pad = self.session("a", [self.files()])
        with mock.patch.object(self.tools, "remove_scratchpad", side_effect=ToolError("busy")):
            run = self.land()
        logged = [e for e in self.engine.store.history() if e["type"] == "check_failed"]
        self.assertEqual((run.landed, run.worktree, [e["reason"] for e in logged], pad.exists()), ("merged", "", ["scratchpad stays: busy"], True))

    def test_a_transcript_that_can_not_be_read_is_logged_and_the_run_still_ends(self):
        self.session("a", [self.files()])
        with mock.patch.object(self.tools, "scratchpads", side_effect=OSError("denied")):
            run = self.land()
        reasons = [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]
        self.assertEqual((run.landed, reasons), ("merged", ["scratchpads not looked for, so they stay: denied"]))

    def test_a_scratchpad_is_deleted_in_the_background_after_it_is_moved_aside(self):
        pad = self.session("a")
        process = Tools().remove_scratchpad(str(pad))
        self.assertFalse(pad.exists())  # at once, whatever the delete has done
        process.wait()
        self.assertEqual(list(pad.parent.iterdir()), [])
        self.assertIsNone(Tools().remove_scratchpad(str(pad)))  # already gone is no error

    def record(self, name, session, work=None, pid=None, began=None, **gone):
        """Claude Code's record of a session: a running process, the transcript's name and where it ran. `began` gives the start time /proc has for the pid unless a test says otherwise."""
        pid = os.getpid() if pid is None else pid
        folder = self.root / "claude-config" / "sessions"
        folder.mkdir(parents=True, exist_ok=True)
        found = {"pid": pid, "procStart": Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19] if began is None else began, "sessionId": session, "cwd": str(work or self.tools.work)}
        (folder / f"{name}.json").write_text(json.dumps({k: v for k, v in found.items() if k not in gone}), encoding="utf-8")

    def setUp_config(self):
        patch = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root / "claude-config")})
        patch.start()
        self.addCleanup(patch.stop)

    def reasons(self):
        return [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]

    def test_a_folder_given_through_a_link_is_the_run_folder_in_either_direction(self):
        real = self.files()
        real.mkdir(parents=True)
        link = self.root / "link"
        link.symlink_to(real)
        by_link, by_path = self.session("a", [link]), self.session("b", [real])
        for files in (real, link):  # the run's folder spelled either way, whichever the transcripts hold
            with self.subTest(files=files):
                self.assertEqual(sorted(transcripts.scratchpads(transcripts.transcripts(self.tools.work), files)), sorted([str(by_link), str(by_path)]))

    def test_another_live_sessions_scratchpad_stays_when_a_stray_transcript_names_it(self):
        self.setUp_config()
        theirs = self.session("theirs")  # its own transcript doesn't list this run's folder
        stray = self.session("stray", [self.files()], later=lambda pad: {"additionalWorkingDirectories": [], "scratchpadDirectory": str(theirs)})
        self.record("1", "theirs")
        self.land()
        self.assertEqual((self.gone(theirs, stray), self.reasons()), ([False, True], [f"scratchpad stays: {theirs} belongs to a session running now that wasn't given this run's folder"]))

    def test_the_runs_own_open_session_loses_its_scratchpad(self):
        self.setUp_config()
        mine = self.session("mine", [self.files()])
        self.record("1", "mine")
        self.land()
        self.assertEqual((self.gone(mine), self.reasons()), ([True], []))

    def test_a_record_of_a_process_that_ended_or_whose_pid_was_reused_protects_nothing(self):
        self.setUp_config()
        ended, reused = self.session("ended"), self.session("reused")
        stray = self.session("stray", [self.files()], later=lambda pad: {"additionalWorkingDirectories": [], "scratchpadDirectory": str(ended)})
        self.session("stray2", [self.files()], later=lambda pad: {"additionalWorkingDirectories": [], "scratchpadDirectory": str(reused)})
        self.record("1", "ended", pid=2**22 + 7, began="5")  # past the highest pid
        self.record("2", "reused", began="1")  # a live pid, started at another time
        self.land()
        self.assertEqual((self.gone(stray, ended, reused), self.reasons()), ([True, True, True], []))

    def test_an_incomplete_record_of_an_ended_process_stops_no_cleanup(self):
        self.setUp_config()
        for field in ("procStart", "cwd"):
            with self.subTest(field=field):
                pad = self.session(field, [self.files()])
                self.record("1", "x", pid=2**22 + 7, began="5", **{field: None})  # past the highest pid, and lacking a field
                self.land()
                self.assertEqual((self.gone(pad), self.reasons()), ([True], []))

    def test_a_record_without_a_pid_leaves_every_scratchpad(self):
        self.setUp_config()
        pad = self.session("a", [self.files()])
        self.record("1", "x")
        path = self.root / "claude-config" / "sessions" / "1.json"
        path.write_text(json.dumps({k: v for k, v in json.loads(path.read_text()).items() if k != "pid"}), encoding="utf-8")
        self.land()
        self.assertEqual((self.gone(pad), [r.split(":")[0] for r in self.reasons()]), ([False], ["scratchpads not looked for, so they stay"]))

    def test_a_record_that_cannot_be_read_leaves_every_scratchpad_and_the_run_still_ends(self):
        self.setUp_config()
        pad = self.session("a", [self.files()])
        (self.root / "claude-config" / "sessions").mkdir(parents=True)
        (self.root / "claude-config" / "sessions" / "1.json").write_text("{half", encoding="utf-8")
        run = self.land()
        self.assertEqual((self.gone(pad), run.landed, [r.split(":")[0] for r in self.reasons()]), ([False], "merged", ["scratchpads not looked for, so they stay"]))

    def test_a_session_with_no_transcript_protects_nothing_and_stops_nothing(self):
        self.setUp_config()
        pad = self.session("a", [self.files()])
        self.record("1", "nowhere")
        self.land()
        self.assertEqual(self.gone(pad), [True])


if __name__ == "__main__":
    unittest.main()
