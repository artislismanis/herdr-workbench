"""GitHub's hourly limit is a wait, and the log says who used the points. Only `gh` is faked, as a script on PATH."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

import conftest
import test_engine_keeping
import test_engine_planning
import test_land
from fakes import Case, to_draft
from test_github_limit_parks import GH
from workshop import __main__ as cli
from workshop import shell, sources
from workshop.board import Board
from workshop.engine_base import MOVED
from workshop.engine_keeping import UPDATES
from workshop.features import note
from workshop.features.github_limit import Meter, clock_time
from workshop.merging import finish_merges
from workshop.pipeline import load
from workshop.sources import Ticket
from workshop.tick import tick, timed_tick
from workshop.tools import Tools

RESET = 4000
LOOK = "api graphql -f query=query { viewer { login } } -i"  # the one call that reads the counts


class FakeGitHub:
    """Mixed into a test case that has `root` and `now`."""

    def github(self):
        self.gh = self.root / "gh-bin"
        self.gh.mkdir()
        (self.gh / "gh").write_text(GH)
        (self.gh / "gh").chmod(0o755)
        self.counted(0, 0)
        state = self.root / "state"
        state.mkdir(exist_ok=True)
        for patch in (mock.patch.dict(os.environ, {"PATH": f"{self.gh}:{os.environ['PATH']}", "GH_DIR": str(self.gh)}), mock.patch.object(shell, "METER", Meter(state, lambda: self.now)), mock.patch.object(shell, "REFUSED_PAUSE", 0)):
            patch.start()
            self.addCleanup(patch.stop)

    def counted(self, graphql, core, reset=RESET):
        """The headers a real reply has, for each limit."""
        for name, used in (("graphql", graphql), ("user", core)):
            (self.gh / f"head-{name}").write_text(f"HTTP/2.0 200 OK\nX-Ratelimit-Used: {used}\nX-Ratelimit-Reset: {reset}\n\n")

    def limit(self):
        (self.gh / "limited").touch()
        self.counted(5000, 0)

    def next_tick(self):
        """A tick is a process of its own, so it has a meter of its own."""
        shell.METER = Meter(self.root / "state", lambda: self.now, probes=True)

    def answers_again(self):
        (self.gh / "limited").unlink()
        self.next_tick()

    def calls(self):
        """Each `gh` call sent."""
        path = self.gh / "calls"
        return path.read_text().splitlines() if path.exists() else []


class Waits(FakeGitHub, Case):
    def setUp(self):
        super().setUp()
        self.github()
        ticket = self.source.get
        self.source.get = lambda key: (shell.run("gh", "issue", "view", key), ticket(key))[1]

    def parked(self):
        return [e for e in self.engine.store.history() if e["type"] == "parked"]

    def waits_then_goes_on(self, run):
        self.assertEqual((run.status, run.github_until, self.parked()), ("running", RESET, []))
        self.assertEqual(self.calls()[2:], [LOOK])  # after the call and once more
        run = self.engine.advance(run)
        self.assertEqual(len(self.calls()), 3)
        self.next_tick()
        for _ in range(3):
            run = self.engine.advance(run)
        self.assertEqual((run.status, self.calls()[3:]), ("running", [LOOK]))
        self.answers_again()
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.github_until, run.held), ("running", 0.0, ""))
        return run

    def test_an_agent_step_that_cant_read_its_ticket_waits_for_the_reset(self):
        self.limit()
        run = self.start()
        self.assertEqual(run.phase, "")
        run = self.waits_then_goes_on(run)
        self.assertEqual(run.phase, "prompted")
        self.assertTrue((self.engine.store.files(run) / "brief.md").exists())  # the agent is told to read it

    def test_a_draft_pr_step_waits_too(self):
        self.limit()
        steps = [{"id": "draft-pr", "stage": "Deliver", "kind": "draft_pr"}, {"id": "after", "stage": "Deliver", "kind": "agent", "prompt": "implement.md"}]
        run = self.engine.start("repo", "DE-1", self.root, "main", {"name": "x", "steps": steps}, self.source)
        self.assertTrue(self.waits_then_goes_on(run).pr)

    def test_a_restart_refused_as_its_checkout_is_made_reads_the_ticket_again(self):
        run = self.start()
        run.status, run.worktree, run.pane, run.agent = "done", "", "", ""  # as a tidy leaves it
        self.engine.save(run)
        self.source.get = lambda key: (shell.run("gh", "issue", "view", key), Ticket(key, "Title", "Edited since."))[1]
        made = self.tools.worktree
        self.tools.worktree = lambda *args: (made(*args), self.limit())[0]
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        self.assertEqual((run.status, run.github_until), ("running", RESET))
        self.answers_again()
        self.engine.advance(run)
        self.assertIn("Edited since.", (self.engine.store.files(run) / "brief.md").read_text())

    def test_a_single_refusal_starts_no_wait(self):
        (self.gh / "once").touch()
        run = self.start()
        self.assertEqual((run.phase, run.github_until), ("prompted", 0.0))

    def test_the_wait_ends_at_the_reset_where_no_tick_asks(self):
        self.limit()
        run = self.start()
        (self.gh / "limited").unlink()
        self.now = RESET + 1
        self.assertEqual(self.engine.advance(run).phase, "prompted")

    def test_the_check_for_a_closed_ticket_is_asked_again_after_the_wait(self):
        closed, self.source.closed = self.source.closed, lambda key: shell.run("gh", "issue", "view", key) == ""
        self.limit()
        run = self.start()
        self.assertEqual((run.status, run.phase, run.github_until), ("running", "", RESET))
        self.source.closed = lambda key: True
        self.answers_again()
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.landed), ("done", "dropped"))

    def test_a_refusal_as_a_run_finishes_waits(self):
        run = self.start()
        run.step, run.phase = len(run.pipeline["steps"]), ""
        with mock.patch.object(self.engine, "_finish", side_effect=shell.Limited("used up")):
            run = self.engine.advance(run)
        self.assertEqual((run.status, run.github_until, self.parked()), ("running", self.now, []))

    def test_status_and_the_board_say_until_when_and_the_board_drops_it_once_github_answers(self):
        self.limit()
        run = self.start()
        said, listed = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(said):
            cli.show_status(self.engine, {"repos": {}})
        with contextlib.redirect_stdout(listed):
            cli.show_status(self.engine, {"repos": {}}, True)
        self.assertIn(run.held, said.getvalue())
        self.assertIn("GitHub's hourly limit holds it, until ", run.held)
        self.assertEqual(json.loads(listed.getvalue())["runs"][0]["held"], run.held)
        board = Board(self.engine, {"repos": {}}, lambda: self.now)
        with mock.patch("workshop.board.usage_line", return_value=[]):
            bottom = lambda: "".join(span.text for span in board.status().spans)
            self.assertIn("GitHub's hourly limit holds the runs, until ", bottom())
            self.answers_again()
            shell.run("gh", "issue", "view", "1")
            self.assertNotIn("hourly limit", bottom())

    def test_a_comment_held_by_the_limit_counts_no_try(self):
        run = self.start()
        report = self.source.report
        self.source.report = lambda key, text: (shell.run("gh", "issue", "comment", key), report(key, text))
        self.limit()
        self.engine._post(run, "Hello")
        for _ in range(12):
            self.engine.retry_writes()
        self.answers_again()
        self.engine.retry_writes()
        self.assertEqual([text.splitlines()[0] for text in self.source.reports][-1], "[ai] Hello")
        self.assertEqual([e for e in self.engine.store.history() if e["type"] == "report_failed"], [])

    def test_a_tick_that_meets_the_limit_ends_and_still_does_the_rest(self):
        self.limit()
        run = self.start()
        ready = mock.Mock(side_effect=lambda: shell.run("gh", "issue", "list"))
        cfg = {"repos": {"repo": {"path": str(self.root), "source": "github", "label": "go"}}}
        with mock.patch("workshop.tick.make_source", return_value=mock.Mock(ready=ready)), mock.patch("workshop.tick.name_check", return_value=False), mock.patch("workshop.tick.read_limits"), mock.patch("workshop.launch.state_root", return_value=self.root / "state"), mock.patch("workshop.tick.sync_checkouts") as checkouts, mock.patch("workshop.tick.score") as score, contextlib.redirect_stdout(io.StringIO()):
            timed_tick(self.engine, cfg, self.root / "state")
            self.assertEqual((checkouts.call_count, score.call_count, self.engine.store.load(run.repo, run.key).status), (1, 1, "running"))
            self.answers_again()
            ready.side_effect = lambda: []
            timed_tick(self.engine, cfg, self.root / "state")
        self.assertEqual(self.engine.store.load(run.repo, run.key).phase, "prompted")


class TickWithNoCommandLine(FakeGitHub, Case):
    """Only what the engine and `tick` set up themselves: no meter is in place before the first refusal."""

    def setUp(self):
        super().setUp()
        self.github()
        shell.METER = None
        ticket = self.source.get
        self.source.get = lambda key: (shell.run("gh", "issue", "view", key), ticket(key))[1]
        self.source.closed = lambda key: shell.run("gh", "issue", "view", key, "--json", "state") == ""

    def held_tick(self):
        sent = len(self.calls())
        with mock.patch("workshop.launch.state_root", return_value=self.root / "state"), contextlib.redirect_stdout(io.StringIO()):
            tick(self.engine, {"repos": {}})
        return self.calls()[sent:]

    def test_a_tick_with_two_held_runs_sends_one_read_and_no_other(self):
        self.limit()
        runs = [self.start(), self.engine.start("repo", "DE-2", self.root, "main", to_draft(), self.source)]
        self.assertEqual([self.held_tick() for _ in range(2)], [[LOOK], [LOOK]])
        self.assertEqual([run.github_until for run in runs], [RESET, RESET])
        (self.gh / "limited").unlink()
        self.held_tick()
        self.assertEqual([self.engine.store.load(run.repo, run.key).github_until for run in runs], [0.0, 0.0])

    def test_status_keeps_the_reset_from_the_headers_through_each_refused_read(self):
        self.limit()
        run = self.start()
        for _ in range(2):
            self.now += 300
            self.held_tick()
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            cli.show_status(self.engine, {"repos": {}})
        self.assertIn(f"GitHub's hourly limit holds it, until {clock_time(RESET)} at the latest.", said.getvalue())
        self.assertEqual(self.engine.store.load(run.repo, run.key).github_until, RESET)


class Replies(FakeGitHub, Case):
    def test_a_limit_part_way_through_copilot_replies_posts_each_once(self):
        self.github()
        run = self.start()
        run.worktree = str(self.root)
        replies = self.engine.store.files(run) / "copilot-replies.json"
        replies.write_text(json.dumps([{"thread": "a", "reply": "Fixed a."}, {"thread": "b", "reply": "Fixed b."}]))
        threads = [{"id": name, "comment": 1, "path": "f", "line": 1} for name in "ab"]
        self.tools.copilot = lambda work, pr, since: (True, list(threads))
        posted = []

        def answer(work, pr, comment, thread, body):
            posted.append((thread, body))
            if len(posted) == 1:
                held = shell.Limited("gh api failed: API rate limit exceeded")
                held.posted = True
                raise held
            threads[:] = [one for one in threads if one["id"] != thread]

        self.tools.answer_thread = answer
        with self.assertRaises(shell.Limited):
            self.engine._answer_copilot(run, {"id": "copilot"}, replies)
        self.engine._answer_copilot(run, {"id": "copilot"}, replies)
        self.assertEqual(posted, [("a", "[ai] Fixed a."), ("a", ""), ("b", "[ai] Fixed b.")])


class ResolveRefused(unittest.TestCase):
    URL = "https://github.com/o/r/pull/1"

    def answered(self, body):
        """The `gh` calls made for one thread, and what the refusal of its resolve says of the reply."""
        sent = []

        def gh(*argv, **kwargs):
            sent.append(argv[2])
            if argv[2] == "graphql":
                raise shell.Limited("used up")
            return ""

        tools = Tools()
        with mock.patch("workshop.tools.run", gh), mock.patch.object(tools, "denied_commands", return_value={}), self.assertRaises(shell.Limited) as refused:
            tools.answer_thread(Path("."), self.URL, 1, "a", body)
        return sent, refused.exception.posted

    def test_the_reply_that_went_out_is_marked_as_posted(self):
        self.assertEqual(self.answered("Fixed."), (["repos/{owner}/{repo}/pulls/1/comments/1/replies", "graphql"], True))

    def test_a_reply_that_is_out_already_is_not_posted_again(self):
        self.assertEqual(self.answered(""), (["graphql"], True))


class CiAnswer(test_engine_keeping.FixingCi):
    def held_answer(self, phase="pushed", tip="theirs1"):
        """You answer a stopped `ci` step with the PR's head at tip, and the limit holds the answer."""
        run = self.agent_says(self.start(), "FIXED")
        run.status, run.phase, run.reason = "parked", phase, MOVED  # the one stop before a push that takes an answer
        self.engine.save(run)
        self.pushed_to(run, tip)
        checks, self.tools.checks = self.tools.checks, mock.Mock(side_effect=shell.Limited("used up"))
        run = self.engine.answer(run, "I pushed a fix.")
        self.tools.checks = checks
        return run

    def pushed_to(self, run, tip):
        self.tools.tips, self.tools.ci_head = {run.branch: tip}, tip

    def test_your_own_push_is_still_taken_after_a_wait_held_your_answer(self):
        run = self.later(self.held_answer())
        self.assertEqual((run.status, run.head_owed, self.tools.heads[0]), ("running", "", "theirs1"), run.reason)

    def test_a_push_during_the_wait_stops_the_run(self):
        for phase, unpushed in (("pushed", False), ("", True)):
            with self.subTest(phase=phase):
                self.setUp()
                run = self.held_answer(phase)
                self.tools.behind = int(unpushed)
                self.pushed_to(run, "stranger1")
                before = (self.tools.pushes, self.tools.followed, getattr(self.tools, "merged_in", []))
                run = self.later(run)
                self.assertEqual((run.status, run.head_owed), ("parked", ""), run.reason)
                self.assertIn(MOVED, run.reason)
                self.assertEqual((self.tools.pushes, self.tools.followed, getattr(self.tools, "merged_in", [])), before)

    def test_your_answer_does_not_push_the_fix_a_note_sends_the_run_back_for(self):
        run = self.held_answer("")
        pushes = self.tools.pushes
        note.note(self.engine, ["note", run.key, "Fix it another way."])
        run = self.later(self.engine.store.load("r", run.key))
        self.assertEqual(run.current["id"], "fix-ci", run.reason)
        self.tools.edited_checks["origin/their-branch"], self.tools.behind = ["pytest.ini"], 1
        run = self.agent_says(run, "FIXED")
        self.assertEqual((run.status, run.current["id"], self.tools.pushes), ("waiting", "ci", pushes), run.reason)

    def test_each_way_off_a_step_ends_the_whole_wait(self):
        def note_back(run):
            run.guidance = [{"text": "Again.", "read": False, "planned": False}]
            self.assertTrue(note.back_to_build(self.engine, run, run.current))
            return run

        def note_end(run):
            note._end_work(self.engine, run)
            return run

        def hand_pass(run):
            run.phase = "pushed"
            self.engine._park(run, "Stop.")
            with mock.patch.object(self.engine, "advance", side_effect=lambda run: run):
                return self.engine.accept(run)

        def reviews(run):
            run.reads = {"fix-ci": ["tree", "PASS"]}
            with mock.patch("workshop.engine_together.is_security", lambda step: step["id"] == "fix-ci"), mock.patch.object(self.engine, "_act_on_reviews", return_value=True):
                self.assertTrue(self.engine._reviews_hold(run, run.current))
            return run

        def take_back(run):
            self.engine._take_back(run, "Back.")
            return run

        def clash(run):
            self.engine._add_clash_fix(run, self.root, "newbase", [])
            return run

        def end_fixes(run):
            self.engine._end_fixes(run.pr, "merged")
            return self.engine.store.load("r", run.key)

        def end_review(run):
            run.independent = True
            self.engine.save(run)
            self.engine._end_review("r", run.pr)
            return self.engine.store.load("r", run.key)

        def restart(run):
            ended = lambda: sum(e["type"] == "held" and not e["reason"] for e in self.engine.store.events(run))
            before = ended()
            self.engine.start("r", run.key, self.root, "main", load("fix-ci"), self.source, restart=True, pr=self.URL, fixing=True)
            self.assertEqual(ended(), before + 1)  # the run replaced leaves no wait open in the log
            return self.engine.store.load("r", run.key)

        ways = {
            "park": lambda run: (self.engine._park(run, "Stop."), run)[1],
            "note back to build": note_back,
            "note ends the work": note_end,
            "send back": lambda run: self.engine._send_back(run, "", "fix-ci", stopped=True, go=False),
            "pass": hand_pass,
            "drop": lambda run: self.engine._drop(run, "", person=False),
            "restart": restart,
            "reviews": reviews,
            "take back": take_back,
            "clash fix": clash,
            "PR over": end_fixes,
            "review ended": end_review,
        }
        for way, leave in ways.items():
            with self.subTest(way):
                self.setUp()
                run = self.held_answer("")
                run.ci_owed = True
                self.assertTrue(run.held and run.github_until and run.head_owed)
                run = leave(run)
                self.assertEqual((run.held, run.github_until, run.head_owed, run.ci_owed), ("", 0.0, "", way == "park"))

    def test_workshops_update_during_the_wait_is_taken(self):
        run = self.held_answer()
        self.engine.store.write(UPDATES, {run.pr: [["theirs1", "base1"]]})
        self.tools.parented = {"merged1": ["theirs1", "base1"]}
        self.pushed_to(run, "merged1")
        run = self.later(run)
        self.assertEqual((run.status, self.tools.heads[0]), ("running", "merged1"), run.reason)


for name in [name for name in dir(test_engine_keeping.FixingCi) if name.startswith("test_")]:
    setattr(CiAnswer, name, None)  # its tests run in test_engine_keeping.py


class SavedMerge(FakeGitHub, test_land.Lands):
    def test_it_is_kept_over_the_limit_and_merges_after_the_reset(self):
        self.github()
        self.waits_on_checks()
        checks = self.tools.checks
        self.tools.checks = lambda url: (shell.run("gh", "pr", "view", url), checks(url))[1]
        self.limit()
        finish_merges(self.engine, self.cfg())
        self.assertEqual((list(self.engine.store.read(test_land.MERGING)), self.merged), ([test_land.URL], []))
        self.answers_again()
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.merged, [(test_land.URL, "a1")])


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(SavedMerge, name, None)  # its tests run in test_land.py


class SignOff(test_engine_planning.Prepare):
    def signs_off_over(self, target, name, at):
        """The limit is met once, at the first `target.name(...)` that holds `at`, after your yes."""
        real, met = getattr(target, name), []

        def limited(*args, **kwargs):
            if at in (None, *args) and not met:
                met.append(at)
                raise shell.Limited("used up")
            return real(*args, **kwargs)

        with mock.patch.object(target, name, limited):
            run = self.agree(self.engine.start("r", "prep-7", self.root, "main", load("prepare"), self.source, preparing=True, until=1), text="### What\n\nA.\n\nVERDICT: READY\n")
            self.assertEqual((run.status, met), ("running", [at]), run.reason)
            waited_in, prompts = run.phase, len(self.tools.prompts)
            run = self.engine.advance(run)
        self.assertEqual((run.status, len(self.tools.prompts)), ("done", prompts), run.reason)
        self.assertEqual(len([text for text in self.ticket.reports if "Signed off" in text]), 1)
        return waited_in

    def test_a_wait_part_way_through_it_comments_once(self):
        self.assertEqual(self.signs_off_over(self.engine.store, "event", "signed_off"), "finished")

    def test_a_wait_after_it_signs_nothing_off_again(self):
        self.assertEqual(self.signs_off_over(self.engine, "_step_done", None), "signed")


for name in [name for name in dir(test_engine_planning.Prepare) if name.startswith("test_")]:
    setattr(SignOff, name, None)  # its tests run in test_engine_planning.py


class Split(test_engine_planning.Prepare):
    def test_a_rerun_makes_the_link_the_limit_refused(self):
        filed, linked = [], []

        def add_part(original, blocker, title, body):
            filed.append(title)
            sources.FILED("9")
            raise shell.Limited("used up")

        self.ticket.add_part, self.ticket.link_part = add_part, lambda *args: linked.append(args)
        run = self.agree(self.agree(self.start()), "design", "### How\n\nIn two.\n\nPR: Tests\nPR: Docs\nQUEUE: hold\nVERDICT: READY\n")
        self.assertEqual((run.status, run.unlinked), ("running", "9"), run.reason)
        run = self.engine.advance(run)
        self.assertEqual((filed, linked, run.unlinked), (["Docs"], [("7", "7", "9")], ""), run.reason)
        self.assertEqual([e.get("part", e.get("parts")) for e in self.engine.store.history() if e["type"] in ("part_filed", "split")], ["9", ["9"]])


for name in [name for name in dir(test_engine_planning.Prepare) if name.startswith("test_")]:
    setattr(Split, name, None)  # its tests run in test_engine_planning.py


class CiCommand(FakeGitHub, test_engine_keeping.FixingCi):
    def test_a_refusal_right_after_the_push_still_starts_it(self):
        real, met = self.tools.pr_state, []

        def refused_once(url, fresh=False):
            if self.tools.pushes and not met:
                met.append(url)
                self.tools.behind = 0  # the push went out, so nothing is left to push
                raise shell.Limited("used up")
            return real(url, fresh)

        self.tools.pr_state = refused_once
        run = self.agent_says(self.start(commands={"ci": "make ci"}), "FIXED")
        self.assertEqual((run.status, met, self.tools.ci_started), ("running", [self.URL], []), run.reason)
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.phase, self.tools.ci_started), ("running", "pushed", [("make ci", "their-branch")]), run.reason)

    def owed(self):
        """A pushed fix whose `ci` command the limit refused."""
        run = self.start(commands={"ci": "make ci"})
        with mock.patch.object(self.engine, "_start_draft_ci", lambda run, work: (setattr(run, "ci_owed", True), self.engine._wait_for_github(run, shell.Limited("used up")))):
            run = self.agent_says(run, "FIXED")
        self.assertEqual((run.status, run.phase, run.ci_owed, self.tools.ci_started), ("running", "pushed", True, []), run.reason)
        self.tools.behind = 0  # the push went out
        return run

    def test_a_stop_keeps_the_command_and_your_answer_runs_it_once(self):
        run = self.owed()
        self.engine._park(run, "Stop.")
        self.engine.save(run)
        run = self.engine.store.load("r", run.key)
        self.assertEqual((run.status, run.ci_owed, run.github_until, run.held), ("parked", True, 0.0, ""))
        run = self.engine.answer(run, "Carry on.")
        self.now += 1
        run = self.engine.advance(self.engine.advance(run))
        self.assertEqual((run.status, run.ci_owed, self.tools.ci_started), ("running", False, [("make ci", "their-branch")]), run.reason)

    def test_a_retry_runs_the_command_once_too(self):
        run = self.owed()
        self.engine._park(run, "Stop.")
        run = self.engine.advance(self.engine.retry(run))
        self.assertEqual((run.status, run.ci_owed, self.tools.ci_started), ("running", False, [("make ci", "their-branch")]), run.reason)


for name in [name for name in dir(test_engine_keeping.FixingCi) if name.startswith("test_")]:
    setattr(CiCommand, name, None)  # its tests run in test_engine_keeping.py


class Points(FakeGitHub, Case):
    def test_no_meter_is_left_for_the_next_test(self):
        self.github()
        conftest.pytest_runtest_teardown(None)
        self.assertEqual((shell.METER, shell.CALLER), (None, "command"))

    def test_a_broken_state_file_counts_as_empty(self):
        self.github()
        board = Board(self.engine, {"repos": {}}, lambda: self.now)
        for text in ("null", "[]", '{"hold": null}'):
            with self.subTest(text=text), mock.patch("workshop.board.usage_line", return_value=[]):
                (self.root / "state" / "github.json").write_text(text)
                self.assertNotIn("hourly limit", "".join(span.text for span in board.status().spans))
                self.assertEqual(shell.run("gh", "issue", "view", "1"), "{}\n")

    def test_the_hourly_entry_splits_them_by_caller_and_keeps_the_rest_apart(self):
        self.github()
        meter = shell.METER

        def entry():
            with shell.calling("tick"):
                return meter.entry()

        self.assertEqual(entry(), {})
        with shell.calling("tick"):
            (self.gh / "reply").write_text(json.dumps({"data": {"rateLimit": {"cost": 7}}}))
            shell.run("gh", "api", "graphql", "-f", "query=q")
        (self.gh / "reply").unlink()
        with shell.calling("step"):
            shell.run("gh", "issue", "view", "1")
            shell.run("gh", "api", "user")
        self.counted(50, 6)
        self.now += 1800
        self.assertEqual(entry(), {})
        self.counted(60, 6)
        self.now += 1800
        self.assertEqual(entry(), {"graphql": {"tick": 10, "step": 1, "unplaced": 50}, "rest": {"tick": 3, "step": 1, "unplaced": 3}})

    def test_calls_before_the_first_look_take_nothing_off_unplaced(self):
        self.github()
        shell.run("gh", "issue", "view", "1")
        self.counted(40, 0)
        shell.METER.entry()
        self.counted(90, 0)
        self.now += 3600
        self.assertEqual(shell.METER.entry()["graphql"], {"command": 3, "unplaced": 49})  # GitHub's 50 more hold the second look

    def test_a_held_tick_reads_no_counts(self):
        self.github()
        self.limit()
        with self.assertRaises(shell.Limited):
            shell.run("gh", "issue", "view", "1")
        sent = self.calls()
        shell.METER.entry()
        self.assertEqual(self.calls(), sent)

    def test_the_tick_logs_the_entry(self):
        from workshop.features import github_limit

        self.github()
        for _ in range(2):
            github_limit.tick_ended(self.engine, {})
            self.now += 3600
        self.assertEqual([(e["repo"], e["key"]) for e in self.engine.store.history() if e["type"] == "github_points"], [("workshop", "github")])

    def test_the_command_line_says_who_calls(self):
        from workshop.features import github_limit

        self.github()
        with mock.patch.object(shell, "CALLER", "command"):
            for via, command, caller in (("board", "refresh", "board"), ("", "board", "board"), ("", "tick", "tick"), ("", "retry", "command")):
                github_limit.start(self.root / "state", via, command)
                self.assertEqual(shell.CALLER, caller)

    def test_a_count_that_cant_be_kept_never_fails_the_call(self):
        self.github()
        with mock.patch.object(shell, "METER", Meter(self.root / "gone")), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(shell.run("gh", "issue", "view", "1"), "{}\n")


if __name__ == "__main__":
    unittest.main()
