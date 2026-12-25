import isolation  # noqa: F401
import contextlib
import io
import json
import os
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import tick  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_base import MERGING  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case, allow_merges  # noqa: E402

class Configured:
    """The engine the command line builds from a config whose `[lead]` table sets `act`, with this test's fakes swapped in for the real tools."""

    repo_name, repo_extra = "r", ""

    def config_text(self, act):
        """No room for new work items, so the tick only moves on what's there."""
        lead = f"[lead]\nact = {json.dumps(list(act))}\n" if act is not None else ""
        return f'max_active = 0\n{lead}[repos.{self.repo_name}]\npath = "{self.root}"\nmerge = "admin"\nwithout_me = {{ merge = ["S-low"], admin = ["S-low"] }}\n{self.repo_extra}'

    def run_main(self, argv, act=None, text=None):
        path = self.root / "config.toml"
        path.write_text(text if text is not None else self.config_text(act), encoding="utf-8")
        parts = self.engine

        def build(_tools, _store, _source_for, _throttle, *rest, **how):
            how.pop("clock", None)
            self.engine = Engine(parts.tools, parts.store, parts.source_for, parts.throttle, *rest, clock=lambda: self.now, **how)
            return self.engine

        out, err = io.StringIO(), io.StringIO()
        env = {"WORKSHOP_CONFIG": str(path), "XDG_STATE_HOME": str(self.root / "xdg"), "WORKSHOP_VIA": "board"}
        with mock.patch.dict(os.environ, env), cli_patch("Engine", side_effect=build), cli_patch("timed_tick", side_effect=lambda engine, cfg, root: tick.tick(engine, cfg)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def on_one_pr(self, repo, number):
        """Every look-up of the PR names this repo, and the source of a conflict fix says its base is main."""
        for name in ("workshop.merging.repo_of", "workshop.launch.repo_of", "workshop.tick.repo_of", "workshop.features.land.repo_of", "workshop.__main__.repo_of"):
            patcher = mock.patch(name, return_value=(repo, number))
            patcher.start()
            self.addCleanup(patcher.stop)
        self.source.details = lambda key: {"baseRefName": "main"}
        details = mock.patch("workshop.launch.CiSource", return_value=self.source)
        details.start()
        self.addCleanup(details.stop)


URL = "https://github.com/o/r/pull/9"
GREEN = [{"name": "ci", "state": "SUCCESS", "link": ""}]


class MergeActs(Configured, Case):
    """The work item case: a go on a PR behind and conflicting merges through ticks, with nothing asked."""

    repo_name = "repo"

    def setUp(self):
        super().setUp()
        allow_merges(self)
        self.merged = []
        self.tools.merge = self.merge
        self.tools.open_threads = lambda url: 0
        self.tools.took_base = lambda *args: False
        self.tools.approve = lambda url, body: None
        self.tools.heads, self.tools.ci, self.tools.ci_head = ["a1"], list(GREEN), "a1"
        self.on_one_pr("repo", "9")

    def merge(self, url, admin, sha):
        """GitHub merges it, and says so from then on."""
        self.merged.append((url, sha))
        self.tools.pr = (self.tools.pr or {}) | {"state": "MERGED"}

    def go(self, run):
        """Your go, waiting while GitHub brings the PR up to date, as `workshop merge` leaves it."""
        run.pr, self.tools.pr = URL, {"isDraft": False}
        self.engine.save(run)
        self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 1, "run": ""}})
        return run

    def delivered(self):
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.stands, "finished")
        return run

    def fixed(self, run):
        """The agent merged main in by hand and committed `f1`, whose files differ from a clean merge. The PR's checks pass on it."""
        (self.engine.store.files(run) / "fix-conflict.md").write_text("Merged.\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        self.tools.heads[0], self.tools.parented, self.tools.behind = "f1", {"f1": ["a1", "b2"]}, 1
        self.tools.ci_head, self.tools.ci = "f1", list(GREEN)

    def tick(self, act):
        code, out, err = self.run_main(["tick"], act)
        self.assertEqual(code, 0, out + err)

    def merge_on_a_conflict(self, act):
        """M on a PR that conflicts with its base, once as GitHub reports it and once as the update finds it."""
        self.tools.stale = 1
        return self.run_main(["merge", URL], act)

    def test_the_work_item_case_a_go_on_a_pr_behind_and_conflicting_merges_through_ticks_without_asking(self):
        act = ["fix", "merge"]
        self.engine.save(self.go(self.delivered()))
        self.engine.store.write(MERGING, {})
        pushed = self.tools.pushes
        self.tools.stale, self.tools.mergeable = 1, "CONFLICTING"
        self.merge_on_a_conflict(act)
        self.assertTrue(self.engine.store.exists("repo", "conflict-9"))
        for _ in range(3):
            fix = self.engine.store.load("repo", "conflict-9")
            if fix.stands == "working" and fix.current and fix.current["id"] == "fix-conflict" and fix.agent:
                self.fixed(fix)
            self.tick(act)
            fix = self.engine.store.load("repo", "conflict-9")
            self.assertNotIn(fix.stands, ("wait", "stop"), fix.reason)
            if self.tools.pushes > pushed:
                self.tools.stale, self.tools.mergeable = 0, "MERGEABLE"
            self.now += 3600
        self.assertEqual(self.tools.pushes, pushed + 1)
        self.assertEqual(self.merged, [(URL, "f1")])
        code, out, _ = self.run_main(["needs-you", "--json"], act)
        listed = json.loads(out)
        self.assertEqual([r for r in listed["runs"] if r.get("key") in ("conflict-9", "DE-1")], [])
        self.assertEqual(listed["dropped_merges"], [])
