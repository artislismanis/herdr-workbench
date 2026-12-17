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

from workshop import cost  # noqa: E402
from workshop.doctor import temp_space  # noqa: E402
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
        folder = cost.transcripts(work or self.tools.work)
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
        run = self.engine.drop(self.run_of(status="parked", landed=""), "no longer needed")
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


class Doctor(unittest.TestCase):
    def test_a_transcript_without_the_scratchpad_field_is_a_gap(self):
        folder = Path(tempfile.mkdtemp())
        reply = {"type": "assistant", "message": {"id": "m", "model": "x", "usage": {}}}
        (folder / "s.jsonl").write_text(json.dumps(reply) + "\n", encoding="utf-8")
        missing, _ = cost.unread(folder, 0)
        self.assertIn("attachment.snapshot.scratchpadDirectory", missing)
        note = {"type": "attachment", "attachment": {"type": "environment", "snapshot": {"scratchpadDirectory": "/t/claude-1/s/a/scratchpad"}}}
        (folder / "s.jsonl").write_text("\n".join(json.dumps(e) for e in (reply, note)) + "\n", encoding="utf-8")
        self.assertNotIn("attachment.snapshot.scratchpadDirectory", cost.unread(folder, 0)[0])

    def space(self, files, ffree, blocks=1000, bfree=900):
        return temp_space(Path("/tmp"), lambda folder: mock.Mock(f_files=files, f_ffree=ffree, f_blocks=blocks, f_bfree=bfree))

    def test_over_on_inodes_warns_with_both_figures(self):
        found = self.space(1_000_000, 50_000)
        self.assertEqual(found.ok, True)
        self.assertTrue(found.note.startswith("warning:"))
        self.assertIn("inodes 95% used and space 10% used", found.note)

    def test_over_on_space_warns(self):
        found = self.space(1_000_000, 900_000, bfree=100)
        self.assertTrue(found.note.startswith("warning:"))
        self.assertIn("inodes 10% used and space 90% used", found.note)

    def test_under_both_says_nothing(self):
        self.assertEqual(self.space(1_000_000, 900_000).note, "")

    def test_a_filesystem_with_no_inode_count_gives_no_warning_and_no_error(self):
        found = self.space(0, 0)
        self.assertEqual((found.ok, found.note), (True, ""))
        self.assertIn("space 90% used", self.space(0, 0, bfree=100).note)

    def test_a_folder_that_cannot_be_read_is_skipped(self):
        def refuse(folder):
            raise OSError("no such folder")
        self.assertTrue(temp_space(Path("/nope"), refuse).skipped)


if __name__ == "__main__":
    unittest.main()
