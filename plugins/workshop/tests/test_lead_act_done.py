import isolation  # noqa: F401
import contextlib
import inspect
import io
import json
import os
import sys
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import events, launch, tick, tools, transcripts  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.engine import RETRY_AFTER, Engine  # noqa: E402
from workshop.engine_base import MERGING  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.throttle import Throttle  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case  # noqa: E402

URL = "https://github.com/o/r/pull/9"
GREEN = [{"name": "ci", "state": "SUCCESS", "link": ""}]
PLUGIN = Path(__file__).resolve().parents[1]


def acted(engine):
    """Each `lead_acted` event, as the text of its values."""
    return [{str(v) for v in e.values()} for e in engine.store.history() if e["type"] == "lead_acted"]


class Configured(Case):
    """The engine the command line builds from a config file whose `[lead]` table sets `act`, with the fakes swapped in for the real tools."""

    repo_extra = ""

    def setUp(self):
        super().setUp()
        self.merged = []
        self.tools.merge = self.merge
        self.tools.open_threads = lambda url: 0
        self.tools.took_base = lambda *args: False
        self.tools.approve = lambda url, body: None
        self.tools.heads, self.tools.ci, self.tools.ci_head = ["a1"], list(GREEN), "a1"
        for name in ("workshop.merging.repo_of", "workshop.launch.repo_of", "workshop.tick.repo_of", "workshop.__main__.repo_of"):
            patcher = mock.patch(name, return_value=("repo", "9"))
            patcher.start()
            self.addCleanup(patcher.stop)
        self.source.details = lambda key: {"baseRefName": "main"}
        source = mock.patch("workshop.launch.CiSource", return_value=self.source)
        source.start()
        self.addCleanup(source.stop)

    def merge(self, url, admin, sha):
        """GitHub merges it, and says so from then on."""
        self.merged.append((url, sha))
        self.tools.pr = (self.tools.pr or {}) | {"state": "MERGED"}

    def config_text(self, act):
        lead = f"[lead]\nact = {json.dumps(list(act))}\n" if act is not None else ""
        return f'max_active = 0\n{lead}[repos.repo]\npath = "{self.root}"\nmerge = "admin"\n{self.repo_extra}'

    def run_main(self, argv, act):
        path = self.root / "config.toml"
        path.write_text(self.config_text(act), encoding="utf-8")
        parts = self.engine

        def build(_tools, _store, _source_for, _throttle, *rest, **how):
            how.pop("clock", None)
            self.engine = Engine(parts.tools, parts.store, parts.source_for, parts.throttle, *rest, clock=lambda: self.now, **how)
            return self.engine

        out, err = io.StringIO(), io.StringIO()
        env = {"WORKSHOP_CONFIG": str(path), "XDG_STATE_HOME": str(self.root / "xdg")}
        with mock.patch.dict(os.environ, env), cli_patch("Engine", side_effect=build), cli_patch("timed_tick", side_effect=lambda engine, cfg, root: tick.tick(engine, cfg)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def tick(self, act):
        code, out, err = self.run_main(["tick"], act)
        self.assertEqual(code, 0, out + err)

    def needs_you(self, act):
        code, out, err = self.run_main(["needs-you", "--json"], act)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def delivered_with_go(self):
        """A delivered run whose PR has your go at `a1`, waiting while GitHub brings it up to date, as `workshop merge` leaves it."""
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.status, "done")
        run.pr, self.tools.pr = URL, {"isDraft": False}
        self.engine.save(run)
        self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 1, "run": ""}})
        return run

    def fixed_on_open_pr(self, act, config=False):
        run = self.engine.start("repo", "conflict-9", self.root, "main", load("fix-conflict"), self.source, pr=URL, fixing=True, resolving=True)
        self.tools.pr, self.tools.behind = {"isDraft": False}, 1
        if config:
            self.tools.edited_checks = {"origin/their-branch": ["tox.ini"], run.base_tip: ["tox.ini"]}
        (self.engine.store.files(run) / "fix-conflict.md").write_text("Merged.\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        self.tick(act)
        return self.fix()

    def fix(self):
        return self.engine.store.load("repo", "conflict-9")

    def fixed(self, run):
        """The fix agent merged main in by hand and committed `f1`, not yet pushed."""
        (self.engine.store.files(run) / "fix-conflict.md").write_text("Merged.\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        self.tools.heads[0], self.tools.parented, self.tools.behind = "f1", {"f1": ["a1", "b2"]}, 1

    def on_github(self):
        """Once pushed, `f1` is the PR's head, up to date with its base, and its checks pass."""
        self.tools.stale, self.tools.mergeable = 0, "MERGEABLE"
        self.tools.ci_head, self.tools.ci = "f1", list(GREEN)

    def ticks(self, act, times=3, approve=False):
        """Ticks an hour apart, with the fix agent finishing once it is at work. With approve, you say "Push it" where the fix waits."""
        pushed = self.tools.pushes
        for _ in range(times):
            fix = self.fix()
            if fix.status == "running" and fix.current and fix.current["id"] == "fix-conflict" and fix.agent:
                self.fixed(fix)
            self.tick(act)
            fix = self.fix()
            if approve and fix.status == "waiting":
                code, out, err = self.run_main(["approve", "conflict-9"], act)
                self.assertEqual(code, 0, out + err)
            if self.tools.pushes > pushed:
                self.on_github()
            self.now += 3600


class LeadActConfig(unittest.TestCase):
    """Done line 1: `[lead] act` takes a list of words from fix, merge and resume, and anything else stops startup."""

    def setUp(self):
        tmp = tempfile_dir(self)
        self.config = tmp / "config.toml"
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.config), "XDG_STATE_HOME": str(tmp)})
        env.start()
        self.addCleanup(env.stop)

    def status(self, text):
        self.config.write_text(text, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return main(["status"]), err.getvalue()

    def test_only_a_list_of_the_three_words_passes(self):
        for act, ok in (('["fix", "merge", "resume"]', True), ('["resume"]', True), ("[]", True), ('["tidy"]', False), ('["fix", "update"]', False), ('"fix"', False), ("[1]", False), ("true", False), ('["Fix"]', False)):
            with self.subTest(act=act):
                code, err = self.status(f"[lead]\nact = {act}\n[repos]\n")
                self.assertEqual(code, 0 if ok else 1, err)
                self.assertEqual("lead.act" in err, not ok, err)

    def test_no_act_at_all_still_starts(self):
        for text in ("[repos]\n", '[lead]\nname = "Lead"\n[repos]\n'):
            with self.subTest(text=text):
                self.assertEqual(self.status(text), (0, ""))


def tempfile_dir(case):
    import tempfile
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    return Path(tmp.name)


class FixPushesAlone(Configured):
    """Done line 2: with fix in `[lead] act`, a conflict fix on an open PR pushes once qa passes, with no "Push it"."""

    def test_with_fix_it_pushes_without_your_go_and_logs_it(self):
        run = self.fixed_on_open_pr(["fix"])
        self.assertEqual(self.tools.pushes, 1)
        self.assertNotIn(run.status, ("waiting", "parked"), run.reason)
        self.assertEqual(len([e for e in acted(self.engine) if "fix" in e and URL in e]), 1, acted(self.engine))

    def test_without_fix_it_still_waits_for_push_it(self):
        for act in (None, [], ["merge", "resume"]):
            with self.subTest(act=act):
                self.setUp()
                run = self.fixed_on_open_pr(act)
                self.assertEqual((run.status, self.tools.pushes), ("waiting", 0))
                self.assertEqual(acted(self.engine), [])

    def test_a_fix_that_changes_check_config_still_waits(self):
        run = self.fixed_on_open_pr(["fix"], config=True)
        self.assertEqual((run.status, self.tools.pushes), ("waiting", 0))
        self.assertIn("tox.ini", run.reason)
        self.assertEqual(acted(self.engine), [])


class MergeKeepsTheGo(Configured):
    """Done line 3: with merge in `[lead] act`, your go lasts through workshop's own conflict fix, and the tick merges at the head of the fix once it is green."""

    def go_then_fix(self, act):
        self.delivered_with_go()
        self.tools.stale, self.tools.mergeable = 1, "CONFLICTING"
        code, out, err = self.run_main(["fix-conflict", URL], act)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(self.engine.store.exists("repo", "conflict-9"))

    def test_with_merge_the_pr_merges_at_the_head_of_the_fix(self):
        act = ["merge"]
        self.go_then_fix(act)
        self.ticks(act, times=4, approve=True)
        self.assertEqual(self.merged, [(URL, "f1")])
        self.assertEqual(self.needs_you(act)["dropped_merges"], [])
        self.assertEqual(len([e for e in acted(self.engine) if "merge" in e and URL in e]), 1, acted(self.engine))

    def test_a_tick_while_the_fix_works_keeps_the_go(self):
        act = ["merge"]
        self.go_then_fix(act)
        self.tick(act)
        self.assertIn(URL, self.engine.store.read(MERGING))
        self.assertEqual(self.needs_you(act)["dropped_merges"], [])

    def test_without_merge_the_fix_ends_the_go(self):
        for act in ([], ["fix", "resume"]):
            with self.subTest(act=act):
                self.setUp()
                self.go_then_fix(act)
                self.ticks(act, times=4, approve=True)
                self.assertEqual(self.merged, [])
                self.assertEqual([d.get("url", d.get("pr")) for d in self.needs_you(act)["dropped_merges"]], [URL])


class MergeOnAConflictStartsTheFix(Configured):
    """Done line 4: with fix and merge in `[lead] act`, `M` on a PR that conflicts starts a conflict fix and keeps your go, whether or not the repo sets watch."""

    def merge_on_a_conflict(self, act, how):
        self.delivered_with_go()
        self.engine.store.write(MERGING, {})
        self.tools.stale = 1
        if how == "reported":
            self.tools.mergeable = "CONFLICTING"
        else:
            def conflict(url, expected):
                raise tools.MergeConflict("conflict")
            self.tools.update_branch = conflict
        return self.run_main(["merge", URL], act)

    def test_m_on_a_conflict_starts_the_fix_and_keeps_the_go(self):
        for watch in ("", "watch = true\n", "watch = false\n"):
            for how in ("reported", "found"):
                with self.subTest(watch=watch, how=how):
                    self.repo_extra = watch
                    self.setUp()
                    code, out, err = self.merge_on_a_conflict(["fix", "merge"], how)
                    self.assertEqual(code, 0, out + err)
                    self.assertTrue(self.engine.store.exists("repo", "conflict-9"), out + err)
                    self.assertNotIn(self.fix().status, ("waiting", "parked", "done"))
                    self.assertIn(URL, self.engine.store.read(MERGING))
                    self.assertEqual(self.needs_you(["fix", "merge"])["dropped_merges"], [])

    def test_without_both_it_still_tells_you_to_run_the_fix(self):
        for act in ([], ["fix"], ["merge"], ["fix", "resume"]):
            with self.subTest(act=act):
                self.setUp()
                code, out, err = self.merge_on_a_conflict(act, "reported")
                self.assertEqual(code, 1, out + err)
                self.assertIn("fix-conflict", err)
                self.assertFalse(self.engine.store.exists("repo", "conflict-9"))


class TheTicketCase(Configured):
    """Done line 5: a go on a PR behind its base and conflicting is fixed, pushed, green and merged through ticks, and nothing waits on you."""

    def test_a_go_on_a_pr_behind_and_conflicting_merges_without_asking(self):
        act = ["fix", "merge"]
        run = self.delivered_with_go()
        self.engine.store.write(MERGING, {})
        pushed = self.tools.pushes
        self.tools.stale, self.tools.mergeable = 1, "CONFLICTING"
        code, out, err = self.run_main(["merge", URL], act)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(self.engine.store.exists("repo", "conflict-9"))
        for _ in range(4):
            fix = self.fix()
            if fix.status == "running" and fix.current and fix.current["id"] == "fix-conflict" and fix.agent:
                self.fixed(fix)
            self.tick(act)
            fix = self.fix()
            self.assertNotIn(fix.status, ("waiting", "parked"), fix.reason)
            if self.tools.pushes > pushed:
                self.on_github()
            self.now += 3600
        self.assertEqual(self.tools.pushes, pushed + 1)
        self.assertEqual(self.merged, [(URL, "f1")])
        listed = self.needs_you(act)
        self.assertEqual([r for r in listed["runs"] if r.get("key") in ("conflict-9", run.key)], [])
        self.assertEqual(listed["dropped_merges"], [])


class Limited(Case):
    """A run its step's agent left on the usage limit, with a real transcript and a real `claude-usage.json`, moved on by ticks."""

    def setUp(self):
        super().setUp()
        self.folder = self.root / "transcripts"
        self.folder.mkdir()
        patch = mock.patch("workshop.transcripts.transcripts", lambda work: self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        for name, read in inspect.getmembers(transcripts, inspect.isfunction):  # every read of the last turn that Tools makes, from the real transcript
            if read.__module__ == transcripts.__name__ and hasattr(tools.Tools, name) and list(inspect.signature(read).parameters) == ["work", "since"]:
                setattr(self.tools, name, read)
        self.usage_file = self.root / "claude-usage.json"
        self.usage()
        self.throttle = Throttle(self.usage_file, {}, clock=lambda: self.now)
        self.engine.throttle = self.throttle
        repos = self.root / "repos"
        repos.mkdir()
        env = mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(repos), "WORKSHOP_PROMPTS": str(self.root / "none")})
        env.start()
        self.addCleanup(env.stop)

    def usage(self, week=0, week_resets=0.0, five=10):
        self.usage_file.write_text(json.dumps({"seven_day": {"used_percentage": week, "resets_at": week_resets}, "five_hour": {"used_percentage": five, "resets_at": self.now + 3600}}), encoding="utf-8")

    def transcript(self, notice=True, weekly=0.0):
        """The agent's last words from now: the limit's reply, the weekly refusal with its reset where weekly is set, then Claude Code's notice with no time."""
        at = lambda seconds: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))  # noqa: E731
        lines = [{"type": "assistant", "timestamp": at(self.now + 5), "message": {"id": f"m{self.now}", "content": [{"type": "text", "text": "Your Claude usage limit was reached"}]}}]
        if weekly:
            lines[0] |= {"error": "rate_limit", "apiError": "usage_limit_reached", "apiErrorParams": {"rate_limit_info": {"rateLimitType": "seven_day", "resetsAt": weekly}}}
        if notice:
            lines.append({"type": "system", "subtype": "informational", "timestamp": at(self.now + 6), "content": "Usage limit reached"})
        (self.folder / f"s{int(self.now)}.jsonl").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")

    def tick(self, act):
        launch.state_root().mkdir(parents=True, exist_ok=True)  # max_active 1 lets an answer resume, and a tick then writes skipped.json
        tick.tick(self.engine, {"max_active": 1, "lead": {"act": list(act)} if act is not None else {}, "repos": {}})
        return self.engine.store.find("DE-1")

    def idle(self, run):
        self.tools.statuses[run.step_agent or run.agent] = "idle"

    def parked_on_notice(self):
        """The agent stopped on the limit notice, which gives no reset, and the step parked."""
        run = self.start()
        self.transcript()
        self.idle(run)
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked", run.reason)
        return run

    def parked_on_second_weekly(self, reset, second):
        """The weekly limit cut the step off, it carried on after the reset, and the second weekly cut-off parked it."""
        run = self.start()
        self.transcript(weekly=reset)
        self.idle(run)
        run = self.engine.advance(run)
        self.now = reset + RETRY_AFTER
        run = self.engine.advance(run)
        self.transcript(weekly=second)
        self.idle(run)
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked", run.reason)
        return run

    def resumes(self):
        return [e for e in acted(self.engine) if "resume" in e]

    def model_calls(self, run):
        return [a for a in self.tools.asked if (a.get("tags") or {}).get("ticket") == run.key]


class SecondWeeklyCutOffResumes(Limited):
    """Done line 6: with resume, the tick runs a step the second weekly cut-off parked again after the reset plus `RETRY_AFTER`, with no call to the model."""

    def test_it_runs_again_after_the_reset_and_not_before(self):
        reset, second = 3 * 86400.0, 4 * 86400.0
        run = self.parked_on_second_weekly(reset, second)
        self.usage(100, second)
        self.assertEqual(self.tick(["resume"]).status, "parked")
        self.now = second + RETRY_AFTER - 30
        self.assertEqual(self.tick(["resume"]).status, "parked")
        self.assertEqual(self.resumes(), [])
        self.now = second + RETRY_AFTER
        run = self.tick(["resume"])
        self.assertEqual(run.status, "running", run.reason)
        self.assertEqual(run.current["id"], "tasks")
        self.assertEqual(len(self.resumes()), 1)
        self.assertIn("tasks", self.resumes()[0])
        self.assertEqual(self.model_calls(run), [])

    def test_without_resume_it_stays_parked(self):
        for act in (None, [], ["fix", "merge"]):
            with self.subTest(act=act):
                self.setUp()
                reset, second = 3 * 86400.0, 4 * 86400.0
                self.parked_on_second_weekly(reset, second)
                self.usage(100, second)
                self.tick(act)
                self.now = second + RETRY_AFTER + 60
                self.assertEqual(self.tick(act).status, "parked")
                self.assertEqual(self.resumes(), [])


class NoticeResumesAtTheWeeklyReset(Limited):
    """Done line 7: a park on the limit notice with no refusal resumes at the weekly `resets_at` in `claude-usage.json`, only where the week reads 100%."""

    def test_it_resumes_at_the_weekly_reset_only_at_100(self):
        week_resets = 2 * 86400.0
        for week, resumes in ((100, True), (99, False), (80, False)):
            with self.subTest(week=week):
                self.setUp()
                self.parked_on_notice()
                self.usage(week, week_resets)
                self.assertEqual(self.tick(["resume"]).status, "parked")
                self.now = week_resets - 60
                self.assertEqual(self.tick(["resume"]).status, "parked")
                self.now = week_resets + RETRY_AFTER
                run = self.tick(["resume"])
                self.assertEqual(run.status, "running" if resumes else "parked", run.reason)
                self.assertEqual(len(self.resumes()), 1 if resumes else 0)


class ResumeWaitsAndRunsOnce(Limited):
    """Done line 8: a resume waits while the throttle holds steps, and never runs twice for the same reset."""

    def test_it_waits_for_the_throttle_then_runs_once(self):
        week_resets = 2 * 86400.0
        run = self.parked_on_notice()
        self.usage(100, week_resets)
        self.tick(["resume"])
        self.now = week_resets + RETRY_AFTER
        self.usage(0, week_resets + 7 * 86400, five=99)
        self.assertTrue(self.throttle.hold_steps())
        self.assertEqual(self.tick(["resume"]).status, "parked")
        self.assertEqual(self.resumes(), [])
        self.usage(0, week_resets + 7 * 86400, five=10)
        run = self.tick(["resume"])
        self.assertEqual(run.status, "running", run.reason)
        self.assertEqual(len(self.resumes()), 1)
        self.transcript()
        self.idle(run)
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked", run.reason)
        for _ in range(4):
            self.now += 6 * 3600
            self.assertEqual(self.tick(["resume"]).status, "parked")
        self.assertEqual(len(self.resumes()), 1)

    def test_a_refusal_that_outlasts_its_reset_runs_the_step_once(self):
        """The limit still refuses just after the reset, with the same reset, so the step parks again. Later ticks leave it parked."""
        reset, second = 3 * 86400.0, 4 * 86400.0
        self.parked_on_second_weekly(reset, second)
        self.usage(100, second)
        self.tick(["resume"])
        self.now = second + RETRY_AFTER
        run = self.tick(["resume"])
        self.assertEqual(len(self.resumes()), 1)
        for _ in range(5):
            if run.status == "running":
                self.transcript(weekly=second)
                self.idle(run)
                run = self.engine.advance(run)
            self.now += 3600
            run = self.tick(["resume"])
        self.assertEqual(len(self.resumes()), 1)
        self.assertEqual(run.status, "parked", run.reason)


class LeadAgentSkipsAResume(Limited):
    """Done line 9: with resume, the lead agent leaves a stop that resume takes, and makes no call to the model for it."""

    def test_with_resume_the_stop_costs_no_call(self):
        for act, called in ((["resume"], False), ([], True)):
            with self.subTest(act=act):
                self.setUp()
                week_resets = 2 * 86400.0
                run = self.parked_on_notice()
                self.usage(100, week_resets)
                self.tick(act)
                self.now = week_resets - 3600
                self.tick(act)
                self.now = week_resets + RETRY_AFTER
                self.tick(act)
                self.assertEqual(bool(self.model_calls(run)), called, self.tools.asked)


class LeadActedEvents(Configured):
    """Done line 10: each act logs one `lead_acted` event, which holds the act and the PR or step, and `docs/reference/events.md` matches `events.py`."""

    def test_the_reference_lists_the_event_and_matches_the_code(self):
        docs = (PLUGIN.parents[1] / "docs" / "reference" / "events.md").read_text(encoding="utf-8")
        self.assertIn("lead_acted", docs)
        self.assertEqual(docs, events.render())

    def test_a_fix_and_a_resume_each_log_one_event(self):
        self.fixed_on_open_pr(["fix"])
        self.assertEqual([e for e in acted(self.engine) if "fix" in e and URL in e], [e for e in acted(self.engine)])
        self.assertEqual(len(acted(self.engine)), 1)
        limited = NoticeResumesAtTheWeeklyReset("test_it_resumes_at_the_weekly_reset_only_at_100")
        limited.setUp()
        self.addCleanup(limited.doCleanups)
        limited.parked_on_notice()
        limited.usage(100, 2 * 86400.0)
        limited.tick(["resume"])
        limited.now = 2 * 86400.0 + RETRY_AFTER
        limited.tick(["resume"])
        self.assertEqual([e for e in acted(limited.engine) if "resume" in e and "tasks" in e], acted(limited.engine))
        self.assertEqual(len(acted(limited.engine)), 1)


class ExampleConfig(unittest.TestCase):
    """Done line 11: the `[lead]` block in `config.example.toml` shows `act`, and passes the check at startup once uncommented."""

    def test_the_example_lead_block_shows_act_and_starts(self):
        text = (PLUGIN / "config.example.toml").read_text(encoding="utf-8")
        block = text.partition("# [lead]\n")[2].partition("\n\n")[0]
        lead = tomllib.loads("\n".join(line.removeprefix("# ") for line in block.splitlines()))
        self.assertIn("act", lead)
        self.assertEqual(set(lead["act"]), {"fix", "merge", "resume", "tickets"})
        tmp = tempfile_dir(self)
        config = tmp / "config.toml"
        config.write_text("[lead]\n" + "\n".join(f"{k} = {json.dumps(v)}" for k, v in lead.items()) + "\n[repos]\n", encoding="utf-8")
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": str(tmp)}), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(main(["status"]), 0, err.getvalue())


if __name__ == "__main__":
    unittest.main()
