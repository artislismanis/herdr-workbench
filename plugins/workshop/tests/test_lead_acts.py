import isolation  # noqa: F401
import contextlib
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

from workshop import events, tick, transcripts  # noqa: E402
from workshop.throttle import Throttle  # noqa: E402
from workshop.tools import MergeConflict  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.engine import RETRY_AFTER, Engine  # noqa: E402
from workshop.engine_base import DROPPED, MERGING  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case, OnAPr  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]


class Configured:
    """The engine the command line builds from a config whose `[lead]` table sets `act`, with this test's fakes swapped in for the real tools."""

    repo_name, repo_extra = "r", ""

    def config_text(self, act):
        """No room for new tickets, so the tick only moves on what's there."""
        lead = f"[lead]\nact = {json.dumps(list(act))}\n" if act is not None else ""
        return f'max_active = 0\n{lead}[repos.{self.repo_name}]\npath = "{self.root}"\nmerge = "admin"\n{self.repo_extra}'

    def run_main(self, argv, act=None, text=None):
        path = self.root / "config.toml"
        path.write_text(text if text is not None else self.config_text(act), encoding="utf-8")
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

    def on_one_pr(self, repo, number):
        """Every look-up of the PR names this repo, and the source of a conflict fix says its base is main."""
        for name in ("workshop.merging.repo_of", "workshop.launch.repo_of", "workshop.tick.repo_of", "workshop.__main__.repo_of"):
            patcher = mock.patch(name, return_value=(repo, number))
            patcher.start()
            self.addCleanup(patcher.stop)
        self.source.details = lambda key: {"baseRefName": "main"}
        details = mock.patch("workshop.launch.CiSource", return_value=self.source)
        details.start()
        self.addCleanup(details.stop)

    def start_fix(self, url, act):
        """`workshop fix-conflict`, as you or the watch start one."""
        code, out, err = self.run_main(["fix-conflict", url], act)
        self.assertEqual(code, 0, out + err)
        number = url.rstrip("/").rsplit("/", 1)[-1]
        return next(run for run in self.engine.store.all() if run.key == f"conflict-{number}")

    def configure(self, act):
        """Rebuilds self.engine as `workshop` builds it from a config with this `act`, on the same state."""
        code, _, err = self.run_main(["answers"], act)
        self.assertEqual(code, 0, err)
        return self.engine

    def cfg(self, act):
        return tomllib.loads(self.config_text(act))

    def acts(self):
        return [e for e in self.engine.store.history() if e["type"] == "lead_acted"]

    def says(self, event, *words):
        held = " ".join(str(value) for value in event.values())
        return all(word in held for word in words)


class ActSetting(Configured, Case):
    """Line 1: `[lead] act` takes a list drawn from fix, merge and resume, and refuses anything else at startup."""

    def check(self, text):
        code, _, err = self.run_main(["answers"], text=text)
        return code, err

    def test_act_takes_only_a_list_of_fix_merge_and_resume(self):
        for good in ("[]", '["fix"]', '["merge"]', '["resume"]', '["fix", "merge", "resume"]'):
            with self.subTest(good=good):
                self.assertEqual(self.check(f"[lead]\nact = {good}\n[repos]\n"), (0, ""))
        for bad in ('["deploy"]', '["fix", "tidy"]', '["Fix"]', '"fix"', "true", "3", '["fix", 3]', '[["fix"]]', '{ fix = true }'):
            with self.subTest(bad=bad):
                code, err = self.check(f"[lead]\nact = {bad}\n[repos]\n")
                self.assertEqual(code, 1)
                self.assertIn("lead.act", err)


class FixActs(Configured, OnAPr):
    """Lines 2 and 10: with `fix` in act, a conflict fix on an open PR pushes without waiting for "Push it"."""

    def setUp(self):
        super().setUp()
        self.on_one_pr("r", "7")

    def start(self, act):
        return self.start_fix(self.URL, act)

    def agent_says(self, run, verdict="FIXED"):
        (self.engine.store.files(run) / "fix-conflict.md").write_text(f"Merged.\n\nVERDICT: {verdict}\n")
        self.tools.statuses[run.agent] = "idle"
        return self.engine.advance(run)

    def test_with_fix_an_open_prs_conflict_fix_pushes_without_your_go_unless_it_changes_check_config(self):
        self.without_fix_the_conflict_fix_still_waits_for_your_go()
        self.setUp()
        self.tools.pr = {"isDraft": False}
        run = self.agent_says(self.start(["fix"]))
        self.assertEqual(self.tools.pushes, 1)
        self.assertNotEqual(run.status, "waiting")
        self.assertNotIn("The conflict fix is ready", run.reason)
        self.setUp()
        self.tools.pr = {"isDraft": False}
        run = self.start(["fix", "merge", "resume"])
        self.tools.edited_checks = {f"origin/{run.branch}": ["tox.ini"], run.base_tip: ["tox.ini"]}
        run = self.agent_says(run)
        self.assertEqual((run.status, self.tools.pushes), ("waiting", 0))
        self.assertIn("changes check config: tox.ini", run.reason)

    def without_fix_the_conflict_fix_still_waits_for_your_go(self):
        for act in (None, [], ["merge", "resume"]):
            with self.subTest(act=act):
                self.setUp()
                self.tools.pr = {"isDraft": False}
                run = self.agent_says(self.start(act))
                self.assertEqual((run.status, self.tools.pushes), ("waiting", 0))
                self.assertIn("The conflict fix is ready", run.reason)
                self.assertEqual(self.acts(), [])

    def each_push_the_lead_makes_is_logged_once_as_lead_acted(self):
        self.tools.pr = {"isDraft": False}
        run = self.agent_says(self.start(["fix"]))
        self.assertEqual(self.tools.pushes, 1)
        self.later(run)
        acted = self.acts()
        self.assertEqual(len(acted), 1, acted)
        self.assertTrue(self.says(acted[0], "fix"), acted[0])
        self.assertTrue(self.says(acted[0], self.URL) or self.says(acted[0], "conflict-7"), acted[0])


URL = "https://github.com/o/r/pull/9"
GREEN = [{"name": "ci", "state": "SUCCESS", "link": ""}]


class MergeActs(Configured, Case):
    """Lines 3, 4 and 5: your go on a PR outlasts workshop's own conflict fix, and the tick merges the fix once it's green."""

    repo_name = "repo"

    def setUp(self):
        super().setUp()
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
        self.assertEqual(run.status, "done")
        return run

    def fix(self, act):
        return self.start_fix(URL, act)

    def fixed(self, run):
        """The agent merged main in by hand and committed `f1`, whose files differ from a clean merge. The PR's checks pass on it."""
        (self.engine.store.files(run) / "fix-conflict.md").write_text("Merged.\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        self.tools.heads[0], self.tools.parented, self.tools.behind = "f1", {"f1": ["a1", "b2"]}, 1
        self.tools.ci_head, self.tools.ci = "f1", list(GREEN)

    def tick(self, act):
        code, out, err = self.run_main(["tick"], act)
        self.assertEqual(code, 0, out + err)

    def go_kept(self):
        return URL in self.engine.store.read(MERGING) and URL not in self.engine.store.read(DROPPED)

    def test_with_merge_your_go_outlasts_its_conflict_fix_and_the_tick_merges_the_fix_once_green(self):
        self.without_merge_a_conflict_fix_still_ends_your_go()
        self.setUp()
        self.merged_through_its_fix()

    def merged_through_its_fix(self):
        act = ["merge"]
        self.go(self.delivered())
        pushed = self.tools.pushes
        run = self.fix(act)
        self.assertTrue(self.go_kept(), self.engine.store.read(DROPPED))
        self.now += 1800  # a fix takes a while, and the tick runs meanwhile
        self.tick(act)
        self.assertTrue(self.go_kept(), self.engine.store.read(DROPPED))
        self.fixed(run)
        run = self.engine.advance(self.engine.store.find("repo/conflict-9"))
        self.assertEqual(run.status, "waiting", (run.current, run.phase, run.reason))  # merge alone pushes nothing: your "Push it" does
        self.engine.approve(run)
        self.assertEqual((self.tools.pushes, self.merged), (pushed + 1, []))
        for _ in range(2):
            self.now += 3600
            self.tick(act)
        self.assertEqual(self.merged, [(URL, "f1")])
        self.assertEqual(self.engine.store.find("repo/conflict-9").status, "done")

    def each_merge_is_logged_once_as_lead_acted(self):
        self.merged_through_its_fix()
        acted = [e for e in self.acts() if self.says(e, "merge")]
        self.assertEqual(len(acted), 1, self.acts())
        self.assertTrue(self.says(acted[0], URL) or self.says(acted[0], "DE-1"), acted[0])

    def without_merge_a_conflict_fix_still_ends_your_go(self):
        for act in (None, ["fix", "resume"]):
            with self.subTest(act=act):
                self.setUp()
                self.go(self.delivered())
                self.fix(act)
                self.assertFalse(self.go_kept())

    def merge_on_a_conflict(self, act):
        """M on a PR that conflicts with its base, once as GitHub reports it and once as the update finds it."""
        self.tools.stale = 1
        return self.run_main(["merge", URL], act)

    def test_with_fix_and_merge_m_on_a_conflicting_pr_starts_a_fix_and_keeps_your_go(self):
        self.without_both_m_on_a_conflicting_pr_starts_no_fix()
        for watch, conflict in (("", "reported"), ("watch = true\n", "reported"), ("", "found")):
            with self.subTest(watch=watch, conflict=conflict):
                self.setUp()
                self.tools.pr, self.repo_extra = {"isDraft": False}, watch
                if conflict == "reported":
                    self.tools.mergeable = "CONFLICTING"
                else:
                    self.tools.update_branch = mock.Mock(side_effect=MergeConflict("conflict"))
                said = self.merge_on_a_conflict(["fix", "merge"])
                self.assertTrue(self.engine.store.exists("repo", "conflict-9"), said)
                fix = self.engine.store.load("repo", "conflict-9")
                self.assertEqual((fix.pr, fix.status), (URL, "running"))
                self.assertTrue(self.go_kept(), self.engine.store.read(DROPPED))
                self.assertEqual(self.merged, [])

    def without_both_m_on_a_conflicting_pr_starts_no_fix(self):
        for act in (None, ["fix"], ["merge"]):
            with self.subTest(act=act):
                self.setUp()
                self.tools.pr, self.tools.mergeable = {"isDraft": False}, "CONFLICTING"
                code, _, err = self.merge_on_a_conflict(act)
                self.assertEqual(code, 1)
                self.assertIn("fix-conflict", err)
                self.assertFalse(self.engine.store.exists("repo", "conflict-9"))

    def test_the_ticket_case_a_go_on_a_pr_behind_and_conflicting_merges_through_ticks_without_asking(self):
        act = ["fix", "merge"]
        self.engine.save(self.go(self.delivered()))
        self.engine.store.write(MERGING, {})
        pushed = self.tools.pushes
        self.tools.stale, self.tools.mergeable = 1, "CONFLICTING"
        self.merge_on_a_conflict(act)
        self.assertTrue(self.engine.store.exists("repo", "conflict-9"))
        for _ in range(3):
            fix = self.engine.store.load("repo", "conflict-9")
            if fix.status == "running" and fix.current and fix.current["id"] == "fix-conflict" and fix.agent:
                self.fixed(fix)
            self.tick(act)
            fix = self.engine.store.load("repo", "conflict-9")
            self.assertNotIn(fix.status, ("waiting", "parked"), fix.reason)
            if self.tools.pushes > pushed:
                self.tools.stale, self.tools.mergeable = 0, "MERGEABLE"
            self.now += 3600
        self.assertEqual(self.tools.pushes, pushed + 1)
        self.assertEqual(self.merged, [(URL, "f1")])
        code, out, _ = self.run_main(["needs-you", "--json"], act)
        listed = json.loads(out)
        self.assertEqual([r for r in listed["runs"] if r.get("key") in ("conflict-9", "DE-1")], [])
        self.assertEqual(listed["dropped_merges"], [])


DAY = 86400.0


class ResumeActs(Configured, Case):
    """Lines 6 to 10: a step parked by the weekly limit runs again after the reset, by rule, once, and never while the throttle holds steps."""

    repo_name = "repo"

    def setUp(self):
        super().setUp()
        self.now = 12 * 3600.0  # noon on 1 January 1970, UTC
        tz = mock.patch.dict(os.environ, {"TZ": "UTC", "XDG_STATE_HOME": str(self.root / "xdg")})
        tz.start()
        self.addCleanup(tz.stop)
        time.tzset()
        self.addCleanup(time.tzset)
        (self.root / "xdg").mkdir(exist_ok=True)
        self.engine.throttle = Throttle(self.root / "xdg" / "claude-usage.json", {}, clock=lambda: self.now)
        self.folder = self.root / "transcripts"
        self.folder.mkdir()
        self.tools.cut_off = lambda work, since: transcripts.cut_off(work, since)
        self.tools.api_error = lambda work, since: transcripts.api_error(work, since)
        lines = mock.patch("workshop.transcripts.transcripts", lambda work: self.folder)
        lines.start()
        self.addCleanup(lines.stop)

    def usage(self, week, week_resets, five=0.0):
        (self.root / "xdg" / "claude-usage.json").write_text(json.dumps({"five_hour": {"used_percentage": five, "resets_at": self.now + 3 * 3600}, "seven_day": {"used_percentage": week, "resets_at": week_resets}, "at": self.now}), encoding="utf-8")

    def said(self, name, weekly=0.0, notice="1am"):
        """A transcript in which Claude Code says the limit is reached: with the weekly refusal and its reset, or with only its notice."""
        at = lambda seconds: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))  # noqa: E731
        reply = {"type": "assistant", "timestamp": at(self.now + 5), "message": {"id": name, "content": [{"type": "text", "text": "Your Claude usage limit was reached"}]}}
        if weekly:
            reply |= {"error": "rate_limit", "apiError": "usage_limit_reached", "apiErrorParams": {"rate_limit_info": {"rateLimitType": "seven_day", "resetsAt": weekly}}}
        lines = [reply, {"type": "system", "subtype": "informational", "timestamp": at(self.now + 6), "content": f"Usage limit reached · set to continue automatically at {notice}"}]
        (self.folder / f"{name}.jsonl").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")

    def parked_twice(self, act):
        """With act set from the start: cut off by the weekly limit, carried on after its reset, then cut off again with the next reset a week on."""
        self.configure(act)
        first = 3 * DAY + 3600.0
        self.said("one", weekly=first)
        run = self.start()
        self.usage(100, first)
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.resumes_at), ("running", first + RETRY_AFTER))
        self.now = first + RETRY_AFTER
        run = self.engine.advance(run)
        self.reset = first + 7 * DAY
        self.said("two", weekly=self.reset)
        self.usage(100, self.reset)
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        self.now += 60
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked", run.reason)
        return run

    def parked_on_the_notice(self, act, week):
        """With act set from the start: cut off at noon with only the notice, while the week comes to read this much. Its 1am is too far off for the 5h limit, so the run parks at once, as the 358 and 363 runs did."""
        self.configure(act)
        self.resets = self.now + 2 * DAY
        self.said("one")
        run = self.start()
        self.usage(week, self.resets)
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked", run.reason)
        return run

    def tick(self, act, at):
        self.now = at
        code, out, err = self.run_main(["tick"], act)
        self.assertEqual(code, 0, out + err)
        return self.engine.store.find("repo/DE-1")

    def resumed(self, run):
        return run.status == "running" and run.current["id"] == "tasks"

    def test_with_resume_a_second_weekly_cut_off_runs_the_step_again_after_the_reset_by_rule(self):
        self.without_resume_the_second_cut_off_stays_parked()
        self.setUp()
        act = ["resume"]
        self.parked_twice(act)
        for at in (self.now + 60, self.reset + RETRY_AFTER - 60):
            run = self.tick(act, at)
            self.assertEqual(run.status, "parked")
        run = self.tick(act, self.reset + RETRY_AFTER)
        self.assertTrue(self.resumed(run), (run.status, run.reason))
        self.assertEqual(self.tools.asked, [])

    def without_resume_the_second_cut_off_stays_parked(self):
        for act in (None, ["fix", "merge"]):
            with self.subTest(act=act):
                self.setUp()
                self.parked_twice(act)
                self.tools.replies = ['{"retry": false, "note": "", "why": "The limit."}'] * 4
                run = self.tick(act, self.reset + RETRY_AFTER + 60)
                self.assertEqual(run.status, "parked")

    def test_with_resume_a_park_on_the_notice_alone_resumes_at_the_weekly_reset_only_at_100(self):
        act = ["resume"]
        self.parked_on_the_notice(act, 100)
        for at in (self.now + 60, self.resets + RETRY_AFTER - 60):
            run = self.tick(act, at)
            self.assertEqual(run.status, "parked")
        run = self.tick(act, self.resets + RETRY_AFTER)
        self.assertTrue(self.resumed(run), (run.status, run.reason))
        self.assertEqual(self.tools.asked, [])
        for week in (99, 80):
            with self.subTest(week=week):
                self.setUp()
                self.parked_on_the_notice(act, week)
                self.tools.replies = ['{"retry": false, "note": "", "why": "The limit."}'] * 4
                self.tick(act, self.now + 60)
                run = self.tick(act, self.resets + RETRY_AFTER + 60)
                self.assertEqual(run.status, "parked")

    def steps_started(self):
        return len([e for e in self.engine.store.history() if e["type"] == "step" and e.get("step") == "tasks" and e.get("state") == "running"])

    def test_a_resume_waits_while_the_throttle_holds_steps_and_runs_once_a_reset(self):
        act = ["resume"]
        self.parked_twice(act)
        self.tick(act, self.now + 60)
        self.now = self.reset + RETRY_AFTER
        prompts, started, steps = len(self.tools.prompts), list(self.tools.started), self.steps_started()
        self.usage(0, self.reset + 7 * DAY, five=95)
        run = self.tick(act, self.now)
        self.tick(act, self.now + 600)
        self.assertEqual((len(self.tools.prompts), self.tools.started, self.steps_started()), (prompts, started, steps), (run.status, run.held, run.reason))
        self.usage(0, self.reset + 7 * DAY, five=10)
        run = self.tick(act, self.now + 600)
        self.assertTrue(self.resumed(run), (run.status, run.reason))
        self.assertGreater(len(self.tools.prompts), prompts)
        resumed = self.steps_started()
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        self.now += 60
        run = self.engine.advance(self.engine.store.find("repo/DE-1"))
        if run.status != "parked":
            self.tools.statuses[run.step_agent or run.agent] = "gone"
            run = self.engine.advance(run)
            self.tools.statuses[run.step_agent or run.agent] = "gone"
            run = self.engine.advance(run)
        self.assertEqual(run.status, "parked")
        prompts = len(self.tools.prompts)
        for later in (60, 3600, DAY):
            run = self.tick(act, self.now + later)
        self.assertEqual(run.status, "parked")
        self.assertEqual((len(self.tools.prompts), self.steps_started()), (prompts, resumed))

    def test_with_resume_the_lead_agent_leaves_a_stop_resume_takes_without_a_model_call(self):
        for act, calls in ((["resume"], 0), (None, 1)):
            with self.subTest(act=act):
                self.setUp()
                self.parked_twice(act)
                self.tools.asked = []
                self.tools.replies = ['{"retry": false, "note": "", "why": "The limit."}']
                with contextlib.redirect_stdout(io.StringIO()):
                    found = tick.consult_lead(self.engine, self.cfg(act))
                self.assertEqual(len(self.tools.asked), calls)
                if not calls:
                    self.assertEqual([f for f in found if f[1] == "DE-1"], [])
                    self.now = self.reset + RETRY_AFTER - 60
                    with contextlib.redirect_stdout(io.StringIO()):
                        tick.consult_lead(self.engine, self.cfg(act))
                    self.assertEqual(self.tools.asked, [])

    def each_resume_is_logged_once_as_lead_acted_with_its_step(self):
        act = ["resume"]
        self.parked_twice(act)
        self.tick(act, self.reset + RETRY_AFTER)
        self.tick(act, self.reset + RETRY_AFTER + 600)
        acted = self.acts()
        self.assertEqual(len(acted), 1, acted)
        self.assertTrue(self.says(acted[0], "resume", "tasks"), acted[0])


class LeadActed(unittest.TestCase):
    """Line 10: one `lead_acted` event for each act, naming the act and its PR or step. The event is declared, and the reference is generated from it."""

    def test_each_act_is_logged_once_and_the_reference_lists_the_event(self):
        self.assertIn("lead_acted", events.EVENTS)
        written = (REPO / "docs" / "reference" / "events.md").read_text(encoding="utf-8")
        self.assertIn("## `lead_acted`", written)
        self.assertEqual(written, events.render())
        for case in (FixActs("each_push_the_lead_makes_is_logged_once_as_lead_acted"), MergeActs("each_merge_is_logged_once_as_lead_acted"), ResumeActs("each_resume_is_logged_once_as_lead_acted_with_its_step")):
            with self.subTest(case=case._testMethodName):
                result = unittest.TestResult()
                case.run(result)
                self.assertTrue(result.wasSuccessful(), "\n".join(text for _, text in result.failures + result.errors))


class ExampleConfig(Configured, Case):
    """Line 11: the example config shows act under [lead], and what it shows passes the check at startup."""

    def test_the_example_lead_block_shows_act_and_passes_the_check(self):
        lines = (PLUGIN / "config.example.toml").read_text(encoding="utf-8").splitlines()
        start = lines.index("# [lead]")
        block = []
        for line in lines[start:]:
            if not line.startswith("# ") or (block and line.startswith("# [") ):
                break
            block.append(line[2:])
        lead = tomllib.loads("\n".join(block))["lead"]
        self.assertIn("act", lead)
        self.assertIsInstance(lead["act"], list)
        self.assertLessEqual(set(lead["act"]), {"fix", "merge", "resume"})
        code, _, err = self.run_main(["answers"], text="\n".join(block) + "\n[repos]\n")
        self.assertEqual((code, err), (0, ""))


if __name__ == "__main__":
    unittest.main()
