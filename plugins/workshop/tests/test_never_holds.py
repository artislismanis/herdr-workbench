import isolation  # noqa: F401
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop import workstreams  # noqa: E402
from workshop.engine_base import HELD_CHECK, STOPPED_HOLDS, never_held  # noqa: E402
from workshop.launch import bad_queue, overlap_held  # noqa: E402
from workshop.pipeline import expand  # noqa: E402
from workshop.store import Run, Store  # noqa: E402


class Entries(unittest.TestCase):
    def test_what_an_entry_covers(self):
        for entry, path, covered in (
            ("store.py#Run", "a/store.py#Run", True),
            ("store.py#Run", "store.py#Run.pr", True),
            ("store.py#Run", "store.py#Running", False),
            ("store.py#Run", "store.py", False),
            ("store.py", "a/store.py#Run", True),
            ("store.py", "a/mystore.py", False),
            ("a/store.py", "a/store.py", True),
            ("a/store.py", "b/a/store.py", False),
            ("docs/**", "docs/a/b.md#c", True),
            ("./docs/**", "docs/a/b.md", True),
            ("docs/**", "docs/", True),
            ("docs/**", "src/docs/b.md", False),
            ("docs/", "docs/a/b.md", True),
            ("docs/*.md", "docs/a.md", True),
            ("docs/*.md", "docs/a/b.md", False),
            ("docs/**/a.md", "docs/a.md", True),
            ("*.md", "docs/a/b.md", True),
        ):
            with self.subTest(entry=entry, path=path):
                self.assertEqual(never_held(path, [entry]), covered)

    def test_a_wrong_type_is_refused_at_startup(self):
        for value in ("docs/**", [1], [""]):
            with self.subTest(value=value):
                self.assertIn("never_holds", bad_queue({"repos": {"r": {"never_holds": value}}}))
        self.assertEqual(bad_queue({"repos": {"r": {"never_holds": ["docs/**"]}}}), "")


class Holds(Case):
    def setUp(self):
        super().setUp()
        self.never: list[str] = []
        self.engine.never_holds_for = lambda run: self.never

    def other(self, *files, **fields):
        run = Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": []}, files_planned=list(files), files_at=500.0, begun=500.0, **fields)
        self.engine.store.save(run)
        return run

    def queued(self, *files):
        workstreams.keep_one(self.engine.store, "repo", "DE-1", list(files))
        left: list[dict[str, str]] = []
        cfg = {"repos": {"repo": {"never_holds": self.never}}}
        return overlap_held(self.engine, cfg, "repo", "DE-1", None, left), left

    def planned(self, files):
        run = self.engine.start("repo", "DE-1", self.root, "main", expand({"steps": ["tasks", "implement"]}, "gated"), self.source)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", f"FILES: {files}\nVERDICT: READY\n")

    def test_a_queued_ticket_starts_where_all_it_shares_is_listed(self):
        self.other("a/store.py#Run", "docs/x.md", "config.example.toml")
        for entry, file in (("store.py#Run", "a/store.py#Run"), ("config.example.toml", "config.example.toml"), ("docs/**", "docs/x.md")):
            self.never = [entry]
            with self.subTest(entry=entry):
                held, left = self.queued(file)
                self.assertEqual((held, left), ("", [{"run": "DE-0", "path": file, "why": "listed"}]))

    def test_a_listed_part_never_hides_an_unlisted_one(self):
        self.other("a/store.py#Run", "src/b.py")
        self.never = ["store.py#Run"]
        self.assertIn("`src/b.py`", self.queued("a/store.py#Run", "src/b.py")[0])

    def test_a_part_entry_holds_where_both_list_the_whole_file(self):
        self.other("a/store.py")
        self.never = ["store.py#Run"]
        self.assertIn("`a/store.py`", self.queued("a/store.py")[0])

    def test_a_run_past_tasks_goes_on_where_all_it_shares_is_listed(self):
        self.other("src/a.py")
        self.never = ["a.py"]
        run = self.planned("src/a.py")
        self.assertEqual((run.current["id"], run.waits_on), ("implement", ""))
        self.assertEqual(self.engine.facts(run)["left_out"], [{"run": "DE-0", "path": "src/a.py", "why": "listed"}])
        self.assertIn("Held nothing: `src/a.py`, shared with DE-0, as it is on `never_holds`.", self.engine.explain(run))

    def test_a_new_field_that_held_nothing_is_named_with_its_reason(self):
        self.other("store.py#Run.added+")
        run = self.planned("store.py#Run")
        self.assertEqual((run.current["id"], run.waits_on), ("implement", ""))
        self.assertEqual(self.engine.facts(run)["left_out"], [{"run": "DE-0", "path": "store.py#Run.added", "why": "new"}])
        self.assertIn("Held nothing: `store.py#Run.added`, shared with DE-0, as that run only adds it to a class or dict.", self.engine.explain(run))

    def test_the_list_is_emptied_once_no_other_run_can_hold(self):
        other = self.other("src/a.py")
        self.never = ["a.py"]
        run = self.planned("src/a.py")
        other.landed = "merged"
        self.engine.store.save(other)
        run.underway = ""  # a step that starts checks holds again
        self.engine._file_hold(run)
        self.assertEqual(run.left_out, [])

    def test_a_pass_covers_only_what_holds(self):
        self.other("src/a.py")
        self.engine.store.save(Run("repo", "DE-9", "/x", "main", {"name": "ticket", "steps": []}, files_planned=["src/b.py"], files_at=500.0, begun=500.0))
        self.never = ["b.py"]
        run = self.planned("src/a.py src/b.py")
        self.assertEqual(run.waits_on, "DE-0")
        run = self.engine.accept(run)
        self.assertEqual((run.files_passed, run.current["id"], run.waits_on), (["DE-0"], "implement", ""))

    def test_a_run_stopped_for_an_hour_holds_nobody(self):
        for status in ("parked", "waiting"):
            with self.subTest(status=status):
                self.other("src/a.py", status=status, stopped_at=self.now)
                self.now += STOPPED_HOLDS - 1
                self.assertIn("Waits for DE-0", self.queued("src/a.py")[0])
                self.now += 1
                self.assertEqual(self.queued("src/a.py"), ("", [{"run": "DE-0", "path": "src/a.py", "why": "stopped"}]))

    def test_a_run_that_runs_again_or_has_its_answer_queued_holds(self):
        for fields in ({"status": "running"}, {"status": "waiting", "queued_at": 1.0}):
            with self.subTest(fields):
                self.other("src/a.py", stopped_at=1.0, **fields)
                self.now = STOPPED_HOLDS * 2
                self.assertIn("Waits for DE-0", self.queued("src/a.py")[0])

    def test_a_started_run_goes_on_once_the_other_has_been_stopped_for_an_hour(self):
        other = self.other("src/a.py")
        run = self.planned("src/a.py")
        self.assertEqual(run.waits_on, "DE-0")
        self.engine._park(other, "stuck", "broken")
        self.engine.store.save(other)
        self.now += STOPPED_HOLDS
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], run.waits_on), ("implement", ""))
        self.assertIn("as that run was stopped for you for an hour.", self.engine.explain(run))
        self.assertEqual(self.engine.facts(run)["left_out"][0]["why"], "stopped")

    def test_a_gate_stamps_when_it_stopped(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", expand({"steps": ["tasks", "approve", "implement"]}, "gated"), self.source)
        self.now += HELD_CHECK
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.assertEqual((run.status, run.stopped_at), ("waiting", self.now))

    def test_a_retry_back_to_a_gate_stamps_when_it_stopped(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", expand({"steps": ["tasks", "approve", "implement"]}, "gated"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.engine._park(run, "stuck", "broken")
        self.engine.store.save(run)
        self.now += STOPPED_HOLDS
        run = self.engine.retry(run)
        self.assertEqual((run.status, run.stopped_at), ("waiting", self.now))

    def test_a_pass_leaves_a_priority_run_that_holds_nothing(self):
        self.source.labels = lambda key: ["priority"] if key == "DE-9" else []
        self.other("src/a.py")
        self.engine.store.save(Run("repo", "DE-9", "/x", "main", {"name": "ticket", "steps": []}, files_planned=["src/b.py"], files_at=500.0, begun=500.0))
        self.never = ["b.py"]
        run = self.engine.accept(self.planned("src/a.py src/b.py"))
        self.assertEqual((run.files_passed, run.waived), (["DE-0"], []))

    def test_a_run_parked_with_no_stopped_at_counts_from_blocked_at(self):
        self.other("src/a.py", status="parked", blocked_at=self.now)
        self.now += STOPPED_HOLDS
        self.assertEqual(self.queued("src/a.py"), ("", [{"run": "DE-0", "path": "src/a.py", "why": "stopped"}]))


class Wiring(unittest.TestCase):
    def test_a_run_reads_never_holds_from_the_table_of_its_repo(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = Path(tmp.name) / "config.toml"
        config.write_text("[repos.r]\npath = '/'\nnever_holds = ['docs/**']\n", encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        run = Run("r", "1", "/x", "main", {"name": "x", "steps": []})
        Store(cli.state_root()).save(run)
        read: list[list[str]] = []
        with mock.patch("workshop.engine.Engine.explain", autospec=True, side_effect=lambda engine, one: read.append(engine.never_holds_for(one)) or ""), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["explain", "r/1"]), 0)
        self.assertEqual(read, [["docs/**"]])


if __name__ == "__main__":
    unittest.main()
