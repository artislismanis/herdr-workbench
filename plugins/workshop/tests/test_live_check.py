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
from workshop.store import Run, Store  # noqa: E402
from workshop.tick import advance_all  # noqa: E402
from workshop.tools import Tools, own_folder_rules  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools, to_draft  # noqa: E402

LINE = "- Live check: `checks/split.md` on `scratch`, $2.50, with `stack = true`"
CONFIG = '[repos.scratch]\npath = "/x"\nscratch = true\ntoken = "secret"\nbase = "main"\n\n[repos.r]\npath = "/y"\n'


class Parse(unittest.TestCase):
    def test_a_line_in_the_form_is_a_check_and_any_other_is_by_hand(self):
        checks, by_hand = livecheck.split([LINE, "- Refresh the data", "- Live check: `a.md` on `scratch`, $1", "- Live check: a.md on scratch, $1"])
        self.assertEqual([(c["recipe"], c["repo"], c["budget"], c["overlay"]) for c in checks], [("checks/split.md", "scratch", 2.5, ["stack = true"]), ("a.md", "scratch", 1.0, [])])
        self.assertEqual(by_hand, ["- Refresh the data", "- Live check: a.md on scratch, $1"])

    def test_with_takes_several_spans(self):
        (check,), _ = livecheck.split(["- Live check: `a.md` on `s`, $1, with `stack = true`, `max_active = 2` and `pipeline = \"ticket\"`"])
        self.assertEqual(livecheck.overlay_of(check["overlay"]), {"stack": True, "max_active": 2, "pipeline": "ticket"})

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

    def test_agents_cannot_edit_the_folder_of_checks(self):
        state = Path(os.path.abspath(tempfile.mkdtemp()))
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(state)}):
            rules = own_folder_rules()
        self.assertIn(f"Edit(/{state / 'workshop' / 'live-checks'}/**)", rules)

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
        run = Run(repo="r", key="7", repo_path=str(self.root), base="main", pipeline=to_draft(), status="done", step=5, pr=self.URL, opened=True, worktree=str(self.tools.work))
        self.tools.work.mkdir(exist_ok=True)
        self.engine.store.save(run)
        self.tools.pr = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": "one", "baseRefName": "main", "body": f"## Release steps\n\n{body}\n", "mergeCommit": {"oid": "abc"}}
        return self.engine.land(run)

    def events(self, kind):
        return [e for e in self.engine.store.history() if e["type"] == kind]

    def test_a_live_check_runs_after_the_merge_and_logs_it(self):
        before = self.config.read_bytes()
        run = self.land(LINE)
        self.assertEqual((run.status, run.current["id"], run.deployed), ("running", "live-check", "prod"))
        self.assertEqual([(e["scratch"], e["recipe"], e["budget"]) for e in self.events("live_check")], [("scratch", "checks/split.md", 2.5)])
        self.assertEqual(self.config.read_bytes(), before)
        found = __import__("tomllib").loads((livecheck.folder(self.engine.store, "r", "7") / "config.toml").read_text())
        self.assertTrue(found["repos"]["scratch"]["stack"])

    def test_a_line_in_another_form_waits_for_a_person_as_before(self):
        run = self.land("- Live check on scratch")
        self.assertEqual((run.status, run.current["id"], self.events("live_check")), ("waiting", "release", []))

    def test_a_failed_fact_spends_nothing_and_says_why(self):
        for line, reason in ((LINE.replace("scratch`,", "r`,"), "scratch = true"), (LINE.replace("checks/split.md", "none.md"), "not in the repo"), (LINE.replace("$2.50", "$99"), "max_usd")):
            self.setUp()
            run = self.land(line)
            self.assertEqual((run.status, run.current["id"], self.events("live_check")), ("waiting", "release", []), line)
            self.assertIn(reason, (self.engine.store.files(run) / "release.md").read_text())

    def test_a_run_inside_a_check_keeps_its_live_check_by_hand(self):
        self.config.write_text(CONFIG + "\n[live_check]\ninside = true\n")
        run = self.land(LINE)
        self.assertEqual((run.status, run.current["id"]), ("waiting", "release"))

    def test_the_check_waits_while_the_installed_workshop_lacks_the_merge(self):
        with mock.patch.object(livecheck, "installed_behind", return_value=True):
            run = self.land(LINE)
        self.assertEqual((run.status, run.landed, self.events("live_check")), ("done", "", []))
        self.assertNotIn("live-check", [s["id"] for s in run.pipeline["steps"]])

    def inside(self, run):
        store = livecheck.inner(livecheck.folder(self.engine.store, "r", "7"))
        store.save(self.one("1", status="done", pr="https://example.test/s/pull/1"))
        return store

    def one(self, key, **fields):
        return Run(repo="scratch", key=key, repo_path="/x", base="main", pipeline=to_draft(), **fields)

    def test_a_tick_moves_the_runs_inside_and_a_pass_ends_the_ticket(self):
        run = self.land(LINE)
        self.inside(run)
        advance_all(self.engine)
        env, argv = self.tools.inner_calls[0]
        self.assertEqual(argv, ("tick",))
        self.assertEqual(env["WORKSHOP_CONFIG"], str(livecheck.folder(self.engine.store, "r", "7") / "config.toml"))
        run = self.engine.store.load("r", "7")
        report = (self.engine.store.files(run) / "live-check.md").read_text()
        self.assertEqual((run.status, run.landed, self.source.moves[-1]), ("done", "merged", "merged"))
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
        self.assertEqual((run.status, run.current["id"]), ("waiting", "release"))
        self.assertIn("Refresh the data", text)
        self.assertNotIn("Live check:", text)

    def test_a_run_inside_that_stopped_fails_the_check_and_keeps_the_gate(self):
        run = self.land(LINE)
        store = self.inside(run)
        store.save(self.one("2", status="parked", reason="CI red"))
        advance_all(self.engine)
        run = self.engine.store.load("r", "7")
        self.assertEqual((run.status, run.current["id"], run.landed), ("waiting", "release", ""))
        self.assertTrue((self.engine.store.files(run) / "live-check.md").read_text().endswith("VERDICT: FAILED\n"))
        self.assertIn("live-check.md", (self.engine.store.files(run) / "release.md").read_text())

    def test_the_budget_drops_each_run_inside_and_the_verdict_is_over_budget(self):
        run = self.land(LINE)
        store = self.inside(run)
        store.save(self.one("3", status="running"))
        store.note("scratch", "3", "spent", step="implement", turns=1, model="m", tokens_in=1, tokens_out=1, minutes=1, usd=2.5)
        advance_all(self.engine)
        self.assertEqual([argv for _, argv in self.tools.inner_calls], [("drop", "3")])
        run = self.engine.store.load("r", "7")
        self.assertTrue((self.engine.store.files(run) / "live-check.md").read_text().endswith("VERDICT: OVER_BUDGET\n"))
        self.assertEqual((run.status, run.current["id"]), ("waiting", "release"))

    def test_the_agent_spend_counts_against_the_budget_too(self):
        run = self.land(LINE)
        self.engine.store.note("r", "7", "spent", step="live-check", turns=1, model="m", tokens_in=1, tokens_out=1, minutes=1, usd=2.5)
        self.inside(run).save(self.one("3", status="running"))
        advance_all(self.engine)
        self.assertEqual(self.tools.inner_calls[0][1], ("drop", "3"))

    def test_nothing_moves_the_runs_inside_while_new_steps_are_held(self):
        run = self.land(LINE)
        self.inside(run).save(self.one("3", status="running"))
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
