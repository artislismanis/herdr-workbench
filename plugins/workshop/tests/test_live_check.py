import isolation  # noqa: F401
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import livecheck  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tick import advance_all  # noqa: E402
from workshop.tools import Tools, own_folder_rules  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools, to_draft  # noqa: E402

LINE = "- Live check: `checks/split.md` on `scratch`, $2.50, with `stack = true`"
CONFIG = '[repos.scratch]\npath = "/x"\nscratch = true\ntoken = "secret"\nbase = "main"\n\n[repos.r]\npath = "/y"\n\n[github]\nagent_token_file = "~/a"\n'


class Parse(unittest.TestCase):
    def test_a_line_in_the_form_is_a_check_and_any_other_is_by_hand(self):
        checks, by_hand = livecheck.split([LINE, "- Refresh the data", "- Live check: `a.md` on `scratch`, $1", "- Live check: a.md on scratch, $1"])
        self.assertEqual([(c["recipe"], c["repo"], c["budget"], c["overlay"]) for c in checks], [("checks/split.md", "scratch", 2.5, ["stack = true"]), ("a.md", "scratch", 1.0, [])])
        self.assertEqual(by_hand, ["- Refresh the data", "- Live check: a.md on scratch, $1"])

    def test_an_overlay_key_that_runs_shell_or_loosens_the_guard_is_refused(self):
        for span in ("commands = 1", "token = \"x\"", "stack = 1", "max_active = true", "stack", "pipeline = \"a b\"", "stack = true\nscratch = true"):
            with self.subTest(span), self.assertRaises(ValueError):
                livecheck.overlay_of([span])


class Facts(unittest.TestCase):
    CHECK = {"recipe": "r.md", "repo": "scratch", "budget": 1.0, "overlay": []}
    CFG = {"repos": {"scratch": {"scratch": True}, "real": {}}}

    def test_each_fact_holds_at_its_limit_and_fails_past_it(self):
        self.assertEqual(livecheck.problem(self.CFG, self.CHECK, True), "")
        self.assertEqual(livecheck.problem(self.CFG, self.CHECK | {"budget": 10.0}, True), "")
        for check, found, cfg in (
            (self.CHECK | {"repo": "nope"}, True, self.CFG),
            (self.CHECK | {"repo": "real"}, True, self.CFG),
            (self.CHECK, False, self.CFG),
            (self.CHECK | {"budget": 0.0}, True, self.CFG),
            (self.CHECK | {"budget": 10.01}, True, self.CFG),
            (self.CHECK | {"overlay": ["commands = 1"]}, True, self.CFG),
            (self.CHECK | {"budget": 5.01}, True, self.CFG | {"live_check": {"max_usd": 5}}),
        ):
            self.assertTrue(livecheck.problem(cfg, check, found), check)


class Folder(unittest.TestCase):
    def test_the_config_has_one_table_no_token_and_mode_600(self):
        root = Path(tempfile.mkdtemp())
        table = {"path": "/x", "scratch": True, "token": "secret", "commands": {"test": "make"}, "sources": [{"kind": "md", "path": "a"}]}
        path = livecheck.write_config(root / "c", "scratch", table, {"stack": True})
        found = __import__("tomllib").loads(path.read_text())
        self.assertEqual(list(found["repos"]), ["scratch"])
        self.assertEqual(found["repos"]["scratch"], {"path": "/x", "commands": {"test": "make"}, "sources": [{"kind": "md", "path": "a"}], "pipeline": "ticket", "max_active": 1, "stack": True})
        self.assertNotIn("secret", path.read_text())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertTrue(found["live_check"]["inside"])

    def test_the_config_keeps_the_token_files_of_the_github_table_and_never_a_token(self):
        root = Path(tempfile.mkdtemp())
        github = {"agent_token_file": "~/a", "read_only_token_file": "~/r", "token": "secret"}
        path = livecheck.write_config(root / "c", "scratch", {"path": "/x"}, {}, github)
        found = __import__("tomllib").loads(path.read_text())
        self.assertEqual(found["github"], {"agent_token_file": "~/a", "read_only_token_file": "~/r"})
        self.assertNotIn("secret", path.read_text())

    def test_read_check_is_none_for_a_missing_or_unreadable_file(self):
        root = Path(tempfile.mkdtemp())
        self.assertIsNone(livecheck.read_check(root))
        (root / "check.json").write_text("{", encoding="utf-8")
        self.assertIsNone(livecheck.read_check(root))

    def test_agents_inside_a_check_still_cannot_edit_the_real_config_or_the_check_files(self):
        base = Path(os.path.abspath(tempfile.mkdtemp()))
        real_config, real_state = base / "cfg" / "config.toml", base / "state" / "workshop"
        where = real_state / "live-checks" / "r--7"
        with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(real_config), "XDG_STATE_HOME": str(base / "state"), "HOME": str(base / "home")}):
            outside = livecheck.env_of(where)
        with mock.patch.dict(os.environ, outside):
            rules = own_folder_rules()
        for rule in (f"Edit(/{real_config.parent}/**)", f"Edit(/{real_state}/live-checks/*/check.json)", f"Edit(/{real_state}/live-checks/*/over-budget)", f"Edit(/{real_state}/live-checks/*/config.toml)", f"Edit(/{real_state}/events.jsonl)", f"Edit(/{real_state}/*.json)", f"Edit(/{real_state}/lock)"):
            with self.subTest(rule=rule):
                self.assertIn(rule, rules)


class Release(unittest.TestCase):
    URL = "https://example.test/o/r/pull/9"

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.config = self.root / "config.toml"
        self.config.write_text(CONFIG)
        self.env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.config)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.tools.files_at = {("abc", "checks/split.md"): "run one split"}
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)

    def land(self, body):
        run = Run(repo="r", key="7", repo_path=str(self.root), base="main", pipeline=to_draft(), stands="finished", step=5, pr=self.URL, opened=True, worktree=str(self.tools.work))
        self.tools.work.mkdir(exist_ok=True)
        self.engine.store.save(run)
        if "get" not in vars(self.source):
            self.source.get = lambda key: WorkItem(key, "Title", f"Body\n\n## Release steps\n\n{body}", description=f"Body\n\n## Release steps\n\n{body}")
        self.tools.pr = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": "one", "baseRefName": "main", "body": f"## Release steps\n\n{body}\n", "mergeCommit": {"oid": "abc"}}
        return self.engine.land(run)

    def events(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def test_a_live_check_runs_after_the_merge_and_logs_it(self):
        before = self.config.read_bytes()
        run = self.land(LINE)
        self.assertEqual((run.stands, run.current["id"], run.deployed), ("working", "live-check", "prod"))
        self.assertEqual([(e["scratch"], e["recipe"], e["budget"]) for e in self.events("live_check")], [("scratch", "checks/split.md", 2.5)])
        self.assertEqual(self.config.read_bytes(), before)
        found = __import__("tomllib").loads((livecheck.folder(self.engine.store, "r", "7") / "config.toml").read_text())
        self.assertTrue(found["repos"]["scratch"]["stack"])
        self.assertEqual(found["github"], {"agent_token_file": "~/a"})

    def test_a_live_check_line_in_a_comment_starts_nothing_and_waits_for_a_person(self):
        comment = f"mallory: hi\n\n## Release steps\n\n- Run the migration\n{LINE}"
        self.source.get = lambda key: WorkItem(key, "Title", f"Body\n\n{comment}", description="Body")
        run = self.land("- Check it by hand")
        self.assertEqual((run.stands, run.current["id"], self.events("live_check")), ("wait", "release", []))
        self.assertTrue(all(step in (self.engine.store.files(run) / "release.md").read_text() for step in ("- Run the migration", LINE)))

    def test_a_live_check_line_in_the_pr_body_starts_nothing_and_waits_for_a_person(self):
        self.source.get = lambda key: WorkItem(key, "Title", "Body", description="Body")
        run = self.land(LINE)
        self.assertEqual((run.stands, run.current["id"], self.events("live_check")), ("wait", "release", []))
        self.assertIn(LINE, (self.engine.store.files(run) / "release.md").read_text())

    def test_a_failed_fact_spends_nothing_and_says_why(self):
        for line, reason in ((LINE.replace("scratch`,", "r`,"), "scratch = true"), (LINE.replace("checks/split.md", "none.md"), "not in the repo"), (LINE.replace("$2.50", "$99"), "max_usd")):
            self.setUp()
            run = self.land(line)
            self.assertEqual((run.stands, run.current["id"], self.events("live_check")), ("wait", "release", []), line)
            self.assertIn(reason, (self.engine.store.files(run) / "release.md").read_text())

    def test_the_step_starts_its_agent_with_the_check_config_and_state_in_its_env(self):
        self.land(LINE)
        run = self.engine.store.load("r", "7")
        self.engine._start_agent(run, "a", "p", run.current)
        env = self.tools.launches["a"].settings["env"]
        where = livecheck.folder(self.engine.store, "r", "7")
        self.assertEqual((env["WORKSHOP_CONFIG"], env["XDG_STATE_HOME"]), (str(where / "config.toml"), str(where / "state")))

    def test_a_check_saved_before_the_grant_existed_still_may_start_runs(self):
        self.land(LINE)
        run = self.engine.store.load("r", "7")
        old = {k: v for k, v in run.current.items() if k != "workshop_commands"}
        self.engine._start_agent(run, "a", "p", old)
        self.assertEqual(self.tools.launches["a"].grant, ("start",))

    def test_a_check_with_no_readable_check_file_stops_no_other_run(self):
        run = self.land(LINE)
        (livecheck.folder(self.engine.store, "r", "7") / "check.json").write_text("{", encoding="utf-8")
        other = Run(repo="r", key="8", repo_path=str(self.root), base="main", pipeline=to_draft(), stands="working")
        self.engine.store.save(other)
        advance_all(self.engine)
        advance_all(self.engine)
        self.assertEqual(self.engine.store.load("r", "7").stands, "working")
        self.assertEqual(self.engine.store.load("r", "8").repo, "r")
        self.assertEqual(len([e for e in self.events("check_failed") if "check.json" in e["reason"]]), 1)

    def test_check_failed_is_logged_once_for_each_check_with_no_check_file(self):
        self.land(LINE)
        (livecheck.folder(self.engine.store, "r", "7") / "check.json").unlink()
        for _ in range(3):
            advance_all(self.engine)
        self.assertEqual(len([e for e in self.events("check_failed") if "check.json" in e["reason"]]), 1)

    def test_the_check_waits_while_the_installed_workshop_lacks_the_merge(self):
        with mock.patch.object(livecheck, "behind_reason", return_value="The installed workshop does not hold the merge commit `abc` yet."):
            run = self.land(LINE)
        self.assertEqual((run.stands, run.landed, self.events("live_check")), ("finished", "", []))
        self.assertIn("`abc`", run.reason)
        self.assertNotIn("live-check", [s["id"] for s in run.pipeline["steps"]])

    def inside(self, run):
        store = livecheck.inner(livecheck.folder(self.engine.store, "r", "7"))
        store.save(self.one("1", stands="finished", pr="https://example.test/s/pull/1"))
        return store

    def one(self, key, **fields):
        return Run(repo="scratch", key=key, repo_path="/x", base="main", pipeline=to_draft(), **fields)

    def test_a_tick_moves_the_runs_inside_and_a_pass_ends_the_work_item(self):
        run = self.land(LINE)
        self.inside(run)
        advance_all(self.engine)
        env, argv = self.tools.inner_calls[0]
        self.assertEqual(argv, ("tick",))
        self.assertEqual(env["WORKSHOP_CONFIG"], str(livecheck.folder(self.engine.store, "r", "7") / "config.toml"))
        run = self.engine.store.load("r", "7")
        report = (self.engine.store.files(run) / "live-check.md").read_text()
        self.assertEqual((run.stands, run.landed, self.source.moves[-1]), ("finished", "merged", "merged"))
        self.assertTrue(report.endswith("VERDICT: PASS\n"))
        self.assertIn("## Findings", report)
        self.assertIn("pull/1", report)
        self.assertTrue(any("PASS" in c and "pull/1" in c for c in self.source.reports))

    def test_a_pass_with_steps_by_hand_left_keeps_the_gate_for_those(self):
        run = self.land(f"{LINE}\n- Refresh the data")
        self.inside(run)
        advance_all(self.engine)
        run = self.engine.store.load("r", "7")
        text = (self.engine.store.files(run) / "release.md").read_text()
        self.assertEqual((run.stands, run.current["id"]), ("wait", "release"))
        self.assertIn("Refresh the data", text)
        self.assertNotIn("Live check:", text)

    def test_a_run_inside_that_stopped_fails_the_check_and_keeps_the_gate(self):
        run = self.land(LINE)
        store = self.inside(run)
        store.save(self.one("2", stands="stop", reason="CI red"))
        advance_all(self.engine)
        run = self.engine.store.load("r", "7")
        self.assertEqual((run.stands, run.current["id"], run.landed), ("wait", "release", ""))
        self.assertTrue((self.engine.store.files(run) / "live-check.md").read_text().endswith("VERDICT: FAILED\n"))
        self.assertIn("live-check.md", (self.engine.store.files(run) / "release.md").read_text())

    def test_the_budget_drops_each_run_inside_and_the_verdict_is_over_budget(self):
        run = self.land(LINE)
        store = self.inside(run)
        store.save(self.one("3", stands="working"))
        store.note("scratch", "3", "spent", step="build", turns=1, model="m", tokens_in=1, tokens_out=1, minutes=1, usd=2.5)
        advance_all(self.engine)
        self.assertEqual([argv for _, argv in self.tools.inner_calls], [("drop", "3")])
        run = self.engine.store.load("r", "7")
        self.assertTrue((self.engine.store.files(run) / "live-check.md").read_text().endswith("VERDICT: OVER_BUDGET\n"))
        self.assertEqual((run.stands, run.current["id"]), ("wait", "release"))

    def test_nothing_moves_the_runs_inside_while_new_steps_are_held(self):
        run = self.land(LINE)
        self.inside(run).save(self.one("3", stands="working"))
        self.engine.throttle.held = "held"
        advance_all(self.engine)
        self.assertEqual(getattr(self.tools, "inner_calls", []), [])


class Tick(unittest.TestCase):
    def test_workshop_runs_with_the_check_config_and_state(self):
        with mock.patch("workshop.tools.run", return_value="") as ran:
            Tools.live_workshop(mock.Mock(), {"WORKSHOP_CONFIG": "c"}, "tick")
        self.assertEqual(ran.call_args.kwargs["env"]["WORKSHOP_CONFIG"], "c")
        self.assertEqual(ran.call_args.args[1:], ("tick",))


if __name__ == "__main__":
    unittest.main()
