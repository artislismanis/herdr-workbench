"""The tick lands finished runs' drafts: features/land.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import signal
import sys
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import review  # noqa: E402
from workshop.engine_base import BASES, CANCELLED, CI_MINUTES, CI_SETTLE, DROPPED, LANDING, LANDING_HELD, MERGE_HEADS, MERGES, MERGING  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.features.status import show_status  # noqa: E402
from workshop.features import asks, land  # noqa: E402
from workshop.finishing import finish_reply  # noqa: E402
from workshop.learn import _rounds  # noqa: E402
from workshop.review import load_replies, needs_you  # noqa: E402
from workshop.merging import cancel, finish_merges, give_up, hold, merge, merge_listed  # noqa: E402
from workshop.shell import Offline, ToolError, Unchanged  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import HeadMoved  # noqa: E402
from workshop.sources import PrepareSource  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case  # noqa: E402

URL, TOP = "https://github.com/o/r/pull/9", "https://github.com/o/r/pull/10"
TO_DRAFT = [{"event": "convert_to_draft"}]
GREEN, RED, RUNNING = ([{"name": "ci", "state": state, "link": ""}] for state in ("SUCCESS", "FAILURE", "IN_PROGRESS"))


class Lands(Case):
    """A finished S-low run whose draft is green, in a repo that lists S-low and M-medium."""

    def setUp(self):
        super().setUp()
        self.run_ = self.to_verify()
        self.run_.pr, self.run_.cell, self.run_.stands, self.run_.pushed, self.run_.opened = URL, "S-low", "finished", "a1", False
        self.engine.save(self.run_)
        self.tools.pr = {"isDraft": True, "reviewDecision": "", "baseRefName": "main"}
        self.tools.heads, self.tools.ci_head, self.tools.ci, self.tools.required = ["a1"], "a1", GREEN, ("ci",)
        self.tools.open_threads = lambda url: 0
        self.engine.wait = lambda seconds: None
        self.tools.commit_checks = lambda repo, sha: self.tip
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "b1", "branch": "main", "mergeable": "MERGEABLE", "files": self.files, "theirs": None}
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.tools.merge = lambda url, admin, sha: self.merged.append((url, sha))
        self.tip, self.files, self.merged, self.labels = GREEN, ["a.py"], [], ["size-s", "risk-low"]
        work_item = mock.Mock(**{"labels.side_effect": lambda key: list(self.labels)})
        for patch in (mock.patch("workshop.without_me.prepare_source", side_effect=lambda cfg, name: PrepareSource(work_item, {})), cli_patch("repo_of", return_value=("repo", "9"))):
            patch.start()
            self.addCleanup(patch.stop)

    def cfg(self, act=("land", "merge")):
        return {"lead": {"act": list(act)}, "repos": {"repo": {"path": str(self.root), "without_me": {"merge": ["S-low", "M-medium"], "admin": ["S-low", "M-medium"]}}}}

    def tick(self, **how):
        with contextlib.redirect_stdout(io.StringIO()):
            land.tick_ended(self.engine, self.cfg(**how))
        return self.merged

    def change(self, **fields):
        for name, value in fields.items():
            setattr(self.run_, name, value)
        self.engine.save(self.run_)

    def verdict(self, verdict, head="a1"):
        self.engine.store.note("repo", "review-9", "independent_verdict", verdict=verdict, blocking=[], head=head)

    def kinds(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    @contextlib.contextmanager
    def offline_from_the_notice(self):
        """GitHub answers no read from the moment a merge is given up."""
        with contextlib.ExitStack() as reads:

            def gives_up(*args):
                for read in ("pr_state", "checks", "open_stack"):
                    reads.enter_context(mock.patch.object(self.tools, read, side_effect=Offline("offline")))
                give_up(*args)

            with mock.patch("workshop.merging.give_up", gives_up), mock.patch("workshop.features.land.give_up", gives_up):
                yield

    def test_it_merges_at_the_head_it_read_and_logs_it(self):
        self.assertEqual(self.tick(), [(URL, "a1")])
        self.assertEqual([(e["key"], e["pr"]) for e in self.kinds("landed_by_tick")], [("DE-1", URL)])

    def your_go(self, **pr):
        self.engine.person = True
        self.tools.pr.update(pr)
        merge(self.engine, self.cfg(), URL)
        self.waited()
        return self.merged

    def waited(self):
        """The first look at your merge of a draft, once its checks have had time to start."""
        self.now += CI_SETTLE
        finish_merges(self.engine, self.cfg())

    def test_your_go_merges_a_pr_that_nobody_has_to_review(self):
        self.assertEqual(self.your_go(), [(URL, "a1")])

    def test_your_go_is_refused_where_changes_are_requested_and_no_review_is_asked_for(self):
        for fields, blocked in (({"reviewDecision": "CHANGES_REQUESTED"}, ()), ({}, ("them",))):
            with self.subTest(fields=fields, blocked=blocked):
                self.tools.blocked = blocked
                with self.assertRaisesRegex(ToolError, "has changes requested"):
                    self.your_go(**fields)
        self.assertEqual(self.merged, [])

    def test_your_go_is_refused_where_the_base_asks_for_an_approval_or_it_cannot_be_read(self):
        for asks, why in ((True, "isn't approved"), (ToolError("HTTP 403"), "can't read whether main asks for a review")):
            with self.subTest(why=why):
                self.tools.asks_review = asks
                with self.assertRaisesRegex(ToolError, why):
                    self.your_go()
        self.assertEqual(self.merged, [])

    def test_no_merge_in_act_makes_no_call_to_github(self):
        self.tools.pr_state = self.tools.checks = mock.Mock(side_effect=AssertionError)
        self.assertEqual(self.tick(act=()), [])
        self.tools.pr_state.assert_not_called()

    def test_no_land_in_act_makes_no_call_to_github(self):
        self.tools.pr_state = self.tools.checks = mock.Mock(side_effect=AssertionError)
        self.assertEqual(self.tick(act=("merge",)), [])
        self.tools.pr_state.assert_not_called()

    def test_doctor_says_whether_landing_is_on(self):
        self.assertEqual(land.doctor(self.cfg(act=("merge",)))[0].note, "off, as `[lead] act` leaves out land")
        self.assertTrue(land.doctor(self.cfg())[0].note.startswith("on:"))

    def other(self, key, **fields):
        run = type(self.run_)(**{**self.run_.__dict__, "key": key, **fields})
        self.engine.save(run)
        return run

    def test_a_push_by_someone_else_waits_for_the_lead_at_low_risk(self):
        self.change(pushed="a0")
        self.assertEqual(self.tick(), [])
        self.verdict("PASS")
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_run_that_is_not_finished_holds_it(self):
        for why, fields in (
            ("at work", {"state": "working", "fixing": True}),
            ("stop", {"state": "held", "held_as": "stop", "replying": True}),
            ("waiting on you", {"state": "held", "held_as": "wait", "replying": True}),
            ("an unsent reply", {"state": "finished", "replying": True}),
            ("commits not pushed", {"state": "finished", "fixing": True, "replied": True, "left_unpushed": 1}),
            ("a review started again", {"state": "working", "independent": True, "offered": True, "read_head": "a1"}),
        ):
            with self.subTest(why), mock.patch.object(self.engine.store, "all", return_value=[self.run_, self.other("DE-7", **fields)]):
                self.assertEqual((self.tick(), self.tools.notes), ([], []))

    def reply(self, replies="[]", **fields):
        run = self.other("reply-9", **{"state": "finished", "replying": True} | fields)
        if replies is not None:
            (self.engine.store.files(run) / "replies.json").write_text(replies)
        return run

    def test_a_finished_reply_run_with_nothing_to_send_holds_nothing(self):
        self.reply()
        saved = self.engine.store.path("repo", "reply-9")
        saved.write_text(json.dumps({name: value for name, value in json.loads(saved.read_text()).items() if name != "folder"}))  # as saved before runs kept it
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_reply_run_with_something_to_send_or_still_going_holds_it(self):
        draft = '[{"comment": 12, "reply": "Fixed"}]'
        for why, replies, fields in (
            ("a draft", draft, {}),
            ("asks for you", '[{"comment": 12, "needs_you": true, "reply": ""}]', {}),
            ("no file", None, {}),
            ("a broken file", "[", {}),
            ("not a list", "{}", {}),
            ("a file nested too deep", "[" * 200_000, {}),
            ("drafts when it ended", "[]", {"left_drafts": True}),
            ("a second AI review's finding", "[]", {"review_findings": "- blocking: the token is logged"}),
            ("commits not pushed", "[]", {"left_unpushed": 1}),
            ("a draft and commits not pushed", draft, {"left_unpushed": 1}),
            ("commits git couldn't count", "[]", {"left_unpushed": -1}),
            ("fixes kept back", "[]", {"push_waits": "The PR isn't a draft."}),
            ("a PR description", "[]", {}),
            ("working", "[]", {"state": "working"}),
            ("stop", "[]", {"state": "held", "held_as": "stop"}),
            ("waiting", "[]", {"state": "held", "held_as": "wait"}),
        ):
            with self.subTest(why):
                self.setUp()
                run = self.reply(replies, **fields)
                if why == "a PR description":
                    (self.engine.store.files(run) / "pr-body.md").write_text("New words")
                self.assertEqual((self.tick(), self.status()), ([], ["unlanded repo/DE-1 reply-9 isn't finished with it"]))

    def test_a_reply_file_that_is_no_small_regular_file_holds_its_own_pr_only(self):
        signal.alarm(60)  # a read of the pipe never returns, so this ends a run that tries one
        self.addCleanup(signal.alarm, 0)
        for why, make in (
            ("a link into a locked folder", lambda path: path.symlink_to(self.root / "locked" / "x")),
            ("a link to a name that is too long", lambda path: path.symlink_to("x" * 300)),
            ("a named pipe", os.mkfifo),
            ("a file over the limit", lambda path: path.write_text("[]".ljust(review.AGENT_FILE_LIMIT + 1))),
        ):
            for name in ("replies.json", "pr-body.md"):
                for pr, merged in ((URL, []), (TOP, [(URL, "a1")])):
                    with self.subTest(why, name=name, pr=pr):
                        self.setUp()
                        (self.root / "locked").mkdir(mode=0)
                        self.addCleanup((self.root / "locked").chmod, 0o700)
                        run = self.reply(pr=pr)
                        path = self.engine.store.files(run) / name
                        path.unlink(missing_ok=True)
                        make(path)
                        self.assertEqual(self.tick(), merged)
                        replies = path.with_name("replies.json")
                        self.assertEqual((load_replies(replies), needs_you(replies)), ([], []))
                        board = SimpleNamespace(store=self.engine.store, viewing=str(path))
                        self.assertIn(str(path), Board.reports(board, run))
                        self.assertTrue(Board.viewed(board, 80))
                        list(_rounds(path.parent, run, []))
                        with contextlib.redirect_stdout(io.StringIO()), mock.patch("workshop.finishing.pick", side_effect=AssertionError):
                            self.assertEqual(finish_reply(self.engine, run, str(self.root), self.root), 1)

    def test_the_board_opens_an_earlier_round_of_a_reply_file_the_same_way(self):
        (self.root / "theirs").write_text("Not yours")
        for name in ("replies-1.json", "pr-body-1.md", "stale-1.pr-body.md"):
            with self.subTest(name):
                (self.root / name).symlink_to(self.root / "theirs")
                shown = " ".join(line.text for line in Board.viewed(SimpleNamespace(viewing=str(self.root / name)), 400))
                self.assertNotIn("Not yours", shown)

    def test_a_reply_file_swapped_after_the_check_is_not_followed_or_waited_on(self):
        signal.alarm(60)  # a read that waits on the pipe never returns
        self.addCleanup(signal.alarm, 0)
        (self.root / "theirs").write_text("Not yours")
        (self.root / "link").symlink_to(self.root / "theirs")
        os.mkfifo(self.root / "pipe")
        with mock.patch("workshop.review.os.lstat", return_value=os.lstat(self.root / "theirs")):
            with self.assertRaises(OSError):
                review.read_agent_file(self.root / "link")
            self.assertEqual(review.read_agent_file(self.root / "pipe"), "")

    def test_a_replies_file_nested_too_deep_reads_as_no_replies(self):
        (self.root / "replies.json").write_text("[" * 200_000)
        self.assertEqual((load_replies(self.root / "replies.json"), needs_you(self.root / "replies.json")), ([], []))

    def test_a_run_no_store_has_read_takes_no_file_from_the_folder_you_are_in(self):
        (self.root / "replies.json").write_text("[]")
        run = Run(repo="r", key="reply-9", repo_path=str(self.root), base="main", pipeline={"steps": []}, stands="finished", replying=True)
        with contextlib.chdir(self.root):
            self.assertTrue(run.with_you)

    def test_the_hold_rules_hold_for_any_run(self):
        def before(run):
            """`with_you` as it was before reply runs could have nothing to send."""
            if run.stands != "finished" or run.landed:
                return False
            if run.on_a_pr:
                return not run.replied and not (run.posted and run.posted == run.reviewed)
            return bool(run.pr) and not run.opened and not run.deployed

        pick = random.Random(953).choice
        flag, seen = (False, True), Counter()
        for number in range(600):
            kind = pick(("replying", "reviewing", "fixing", "delivery"))
            fields = {
                "stands": pick(("finished", "finished", "finished", "working", "stop", "wait")), "reviewing": kind == "reviewing", "replying": kind == "replying", "fixing": kind == "fixing",
                "posted": pick(("", "", "a1", "a0")), "reviewed": pick(("", "a1")), "replied": pick((False, False, True)), "left_drafts": pick((False, False, False, True)),
                "left_unpushed": pick((0, 0, 0, 1, -1)), "push_waits": pick(("", "", "", "The PR isn't a draft.")), "opened": pick(flag), "deployed": pick(("", "prod")),
            }
            drafts = pick((None, "[]", "[]", "[]", '[{"comment": 12, "reply": "Fixed"}]', '[{"comment": 12, "needs_you": true, "reply": ""}]', "[", "{}"))
            body = pick((False, False, False, True))
            run = self.reply(drafts, **fields)
            files = self.engine.store.files(run)
            if drafts is None:
                (files / "replies.json").unlink(missing_ok=True)
            (files / "pr-body.md").unlink(missing_ok=True)
            if body:
                (files / "pr-body.md").write_text("New words")
            with self.subTest(number, drafts=drafts, body=body, **fields), mock.patch.object(self.engine.store, "all", return_value=[self.run_, run]):
                unsent = kind == "replying" and run.stands == "finished" and not run.replied and not (run.posted and run.posted == run.reviewed)
                left = bool(body or run.left_drafts or run.left_unpushed or run.push_waits or drafts != "[]")
                if kind != "replying":
                    seen["another kind"] += 1
                    self.assertEqual(run.with_you, before(run))
                else:
                    seen["left" if unsent and left else "nothing left" if unsent else "not waiting"] += 1
                    self.assertEqual(run.with_you, unsent and left)
                if unsent and left or kind == "replying" and run.left_unpushed or run.stands != "finished":
                    seen["held"] += 1
                    self.assertEqual(hold(self.engine, self.cfg(), URL, "a1")[0], "held")
        self.assertEqual(sorted(seen), ["another kind", "held", "left", "not waiting", "nothing left"])

    def test_work_made_after_a_reply_run_ended_holds_it_and_status_says_why(self):
        self.reply()
        self.tools.changed = [" M a.py"]
        self.assertEqual((self.tick(), self.status()), ([], ["unlanded repo/DE-1 reply-9 has a commit or edit in its checkout that isn't on the PR"]))
        with mock.patch.object(self.tools, "changes", side_effect=ToolError("no git")):
            self.assertEqual(self.tick(), [])
        self.tools.changed = []
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_reply_still_being_made_holds_the_checkout(self):
        self.reply(stands="working")
        self.assertTrue(self.engine.writer_on(self.run_))

    def test_work_in_a_checkout_holds_only_for_a_reply_run_still_to_send(self):
        for why, fields in (
            ("replies sent", {"replied": True}),
            ("no checkout", {"worktree": ""}),
            ("a checkout that is gone", {"worktree": str(Path(__file__) / "gone")}),
            ("a run that has landed", {"landed": "closed"}),
        ):
            with self.subTest(why):
                self.setUp()
                self.tools.changed = [" M a.py"]
                self.reply(**fields)
                self.assertEqual(self.tick(), [(URL, "a1")])

    def status(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            show_status(self.engine, self.cfg())
        return [line for line in out.getvalue().splitlines() if line.startswith("unlanded")]

    def test_a_gate_a_stop_or_a_lead_question_that_names_it_holds_it_and_status_says_why(self):
        for kind in ("gate", "stop", "lead"):
            for named in ("DE-1", URL, "#9"):
                with self.subTest(kind=kind, named=named), mock.patch("workshop.features.asks.listing", return_value=[asks.Found("x", kind, f"Is {named}\nsafe to merge?")]):
                    self.assertEqual(self.tick(), [])
                    self.assertEqual(self.status(), [f"unlanded repo/DE-1 an open decision names it: Is {named} safe to merge?"])
        with mock.patch("workshop.features.asks.listing", return_value=[asks.Found("x", "lead", "Is DE-12 or #90 safe?")]):
            self.assertEqual((self.tick(), self.status()), ([(URL, "a1")], []))

    def test_a_drafted_follow_up_that_names_it_holds_nothing(self):
        draft = asks.Found("follow|1", "draft", "File a follow-up work item: DE-1 leaves a gap?", ref="repo/DE-1")
        with mock.patch("workshop.features.asks.listing", return_value=[draft]):
            self.assertEqual(self.tick(), [(URL, "a1")])

    def test_status_names_an_order_that_holds_it_and_forgets_it_once_merged(self):
        self.change(merge_after="DE-0 ships")
        self.tick()
        self.assertEqual(self.status(), ["unlanded repo/DE-1 it merges only after: DE-0 ships"])
        self.change(merge_after="")
        self.tick()
        self.assertEqual(self.status(), [])

    def test_each_condition_is_checked_again_after_leaving_draft_and_before_the_merge(self):
        def thread():
            self.tools.open_threads = lambda url: 1

        changes = (
            ("main goes red", lambda: setattr(self, "tip", RED)),
            ("main starts CI", lambda: setattr(self, "tip", RUNNING)),
            ("the label turns high", lambda: setattr(self, "labels", ["size-s", "risk-high"])),
            ("changes are requested", lambda: self.tools.pr.update(reviewDecision="CHANGES_REQUESTED")),
            ("a thread opens", thread),
            ("merge-after is set", lambda: self.change(merge_after="DE-0 ships")),
            ("a run starts", lambda: self.other("DE-7", stands="working", fixing=True)),
            ("release steps appear", lambda: self.tools.pr.update(body="## Release steps\n\n- Refresh it.\n")),
        )
        for when in ("the wait after leaving draft", "the last read before the merge"):
            for why, change in changes:
                with self.subTest(why=why, when=when):
                    self.setUp()
                    if when.startswith("the wait"):
                        self.engine.wait = lambda seconds, change=change: change()
                    else:
                        self.tools.pr["isDraft"] = False
                        self.engine.store.write("landing.json", {URL: {"head": "", "ready": "a1"}})
                        self.tools.against_base = self.changing_at_the_last_read(change)
                    self.assertEqual(self.tick(), [])

    def changing_at_the_last_read(self, change):
        read, seen = self.tools.against_base, []

        def against_base(url, head):
            seen.append(url)
            if len(seen) == 3:  # the check before the turn, merge()'s first and merge()'s own read
                change()
            return read(url, head)

        return against_base

    def waits_on_checks(self):
        """A tick that marked the draft ready, which started checks, now green."""
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        self.tick()
        self.tools.ci, self.now = GREEN, self.now + 200

    def test_one_failed_read_keeps_a_waiting_merge(self):
        self.waits_on_checks()
        self.tools.commit_checks = mock.Mock(side_effect=ToolError("HTTP 502"))
        finish_merges(self.engine, self.cfg())
        self.assertEqual((list(self.engine.store.read(MERGING)), self.tools.notes), ([URL], []))
        self.tools.commit_checks = lambda repo, sha: self.tip
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.merged, [(URL, "a1")])

    def test_a_changed_saved_answer_turns_no_red_check_of_the_base_green(self):
        says = ["failure"]

        def gh(*argv, **_):
            if f"If-None-Match: {says[0]}" in argv:
                raise Unchanged("gh: HTTP 304")
            body = json.dumps({"check_runs": [{"name": "ci", "status": "completed", "conclusion": says[0]}], "statuses": []})
            return f"HTTP/2.0 200 OK\nEtag: {says[0]}\n\n{body}" if "-i" in argv else body

        self.tools.commit_checks = lambda repo, sha, **how: Tools.commit_checks(self.tools, repo, sha, **how)
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "saved")}), mock.patch("workshop.etags.run", gh), mock.patch("workshop.shell.run", gh):
            shown = lambda: [c["state"] for c in self.tools.commit_checks("o/r", "tip", stored=True)]  # the commit the merge reads
            self.assertEqual((shown(), self.tick()), (["FAILURE"], []))
            for path in (self.root / "saved" / "workshop" / "etags").iterdir():
                path.write_text(path.read_text().replace('"conclusion": "failure"', '"conclusion": "success"'))
            self.assertEqual((shown(), self.tick()), (["SUCCESS"], []))
            says[0] = "success"
            self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_hold_after_an_update_keeps_the_commit_that_was_reviewed(self):
        self.waits_on_checks()
        self.tools.heads, self.tools.ci_head = ["a2"], "a2"
        self.tools.parents = lambda url, sha: ["a1", "b1"]
        self.engine.store.write(MERGING, {url: entry | {"base": "b1", "ready": False, "checks": ["ci"]} for url, entry in self.engine.store.read(MERGING).items()})
        self.change(merge_after="DE-0 ships")
        finish_merges(self.engine, self.cfg())
        self.assertEqual(list(self.engine.store.read(MERGING)), [URL])
        self.change(merge_after="")
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.merged, [(URL, "a2")])

    def test_a_pr_it_marked_ready_and_now_leaves_is_told_once(self):
        self.engine.wait = lambda seconds: setattr(self, "labels", ["size-s", "risk-high"])
        self.tick()
        self.assertEqual(self.tools.notes, [])
        self.tick()
        self.tick()
        self.assertEqual((len(self.tools.notes), self.merged), (1, []))

    def test_an_open_thread_over_a_red_base_tells_nobody(self):
        self.tools.open_threads, self.tip = (lambda url: 1), RED
        self.tick()
        self.assertEqual(self.tools.notes, [])
        self.tools.open_threads, self.tip = (lambda url: 0), GREEN
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_refused_merge_shows_in_status_until_a_new_head_lands(self):
        real = self.tools.merge
        self.tools.merge = mock.Mock(side_effect=ToolError("GitHub said no"))
        self.tick()
        self.tick()
        self.assertEqual(self.status(), ["unlanded repo/DE-1 its last merge failed at this commit: GitHub said no"])
        self.tools.merge, self.tools.heads, self.tools.ci_head = real, ["a2"], "a2"
        self.tools.pr["isDraft"] = True
        self.change(pushed="a2")
        self.tick()
        self.assertEqual((self.merged, self.status()), ([(URL, "a2")], []))

    def test_the_shared_read_of_a_pr_asks_for_no_author(self):
        with mock.patch("workshop.tools.run_json", return_value={"reviewDecision": "APPROVED"}) as read:
            Tools().pr_state(URL, fresh=True)
        self.assertNotIn("author", read.call_args.args[-1])

    def test_what_the_lead_is_left(self):
        for why, attr, value in (
            ("an unlisted cell", "labels", ["size-l", "risk-low"]),
            ("no size", "labels", ["risk-low"]),
            ("a change to CI", "files", [".github/actions/x.yml"]),
            ("a list of files cut short", "files", None),
        ):
            with self.subTest(why):
                before = getattr(self, attr)
                setattr(self, attr, value)
                self.assertEqual(self.tick(), [])
                setattr(self, attr, before)
        for why, pr in (("Dependabot", {"author": {"login": "app/dependabot"}}), ("release steps", {"body": "## Release steps\n\n- Refresh it.\n"}), ("marked ready by a person", {"isDraft": False})):
            with self.subTest(why), mock.patch.dict(self.tools.pr, pr):
                self.assertEqual(self.tick(), [])
        self.assertEqual(self.tools.notes, [])

    def test_a_wait_is_told_to_nobody_and_tried_again(self):
        for why, change, back in (
            ("a running check", lambda: setattr(self.tools, "ci", RUNNING), lambda: setattr(self.tools, "ci", GREEN)),
            ("a red base", lambda: setattr(self, "tip", RED), lambda: setattr(self, "tip", GREEN)),
            ("a missing check on the base", lambda: setattr(self, "tip", []), lambda: setattr(self, "tip", GREEN)),
            ("a layer below", lambda: self.change(below="DE-0"), lambda: self.change(below="")),
            ("an order", lambda: self.change(merge_after="DE-0 ships"), lambda: self.change(merge_after="")),
            ("a review to come", lambda: self.change(wants_review=True), lambda: self.change(wants_review=False)),
        ):
            with self.subTest(why):
                change()
                self.assertEqual(self.tick(), [])
                back()
        self.tools.merge = mock.Mock(side_effect=Offline("offline"))
        self.tick()
        self.tools.merge = lambda url, admin, sha: self.merged.append((url, sha))
        self.assertEqual(self.tick(), [(URL, "a1")])  # though the go marked it ready
        self.assertEqual(self.tools.notes, [])

    def test_medium_risk_needs_a_review_of_this_commit(self):
        self.labels = ["size-m", "risk-medium"]
        self.change(passed={"ai-review": ["tree", "a0"]})
        self.assertEqual(self.tick(), [])
        self.verdict("PASS")
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_an_ai_review_on_the_head_counts_unless_passed_by_hand(self):
        self.labels = ["size-m", "risk-medium"]
        self.change(passed={"ai-review": ["tree", "a1"]})
        self.engine.store.event(self.run_, "overridden", step="ai-review", note="")
        self.assertEqual(self.tick(), [])

    def test_a_send_past_the_ai_review_leaves_the_merge_to_the_lead(self):
        for to, merges in (("ai-review", [(URL, "a1")]), ("open-pr", [])):
            with self.subTest(to=to):
                self.setUp()
                self.change(pr="", stands="stop", step=self.run_.index_of("qa"), phase="")
                with mock.patch.object(self.engine, "advance", lambda run: run):
                    self.run_ = self.engine.send_to(self.run_, to, "Go on")
                self.change(pr=URL, stands="finished", pushed="a1", opened=False, step=len(self.run_.pipeline["steps"]))
                self.assertEqual(self.tick(), merges)

    def test_an_ai_review_in_a_reply_or_fix_run_is_no_review_of_the_pr(self):
        self.change(pushed="a0")
        for risk in ("low", "medium"):
            for kind in ("replying", "fixing"):
                with self.subTest(risk=risk, kind=kind):
                    self.labels = ["size-s" if risk == "low" else "size-m", f"risk-{risk}"]
                    self.other("reply-9", **{kind: True}, replied=True, pushed="a1", passed={"ai-review": ["tree", "a1"]})
                    self.assertEqual(self.tick(), [])

    def test_the_latest_verdict_on_the_head_counts_at_any_risk(self):
        self.verdict("PASS")
        self.verdict("CHANGES_NEEDED")
        self.assertEqual(self.tick(), [])

    def test_changes_needed_ends_a_merge_waiting_for_checks(self):
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        self.tick()
        self.assertTrue(self.engine.store.read(MERGING)[URL]["tick"])
        self.verdict("CHANGES_NEEDED")
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.engine.store.read(MERGING), {})
        self.assertIn("asks for changes", self.engine.store.read(DROPPED)[URL]["why"])
        self.assertEqual(len(self.tools.notes), 1)

    def test_a_cancel_of_its_own_merge_holds_a_new_head_until_you_go_again(self):
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        self.tick()
        self.tools.ci, self.tools.ci_head, self.tools.heads = GREEN, "a2", ["a2"]
        cancel(self.engine, self.cfg(), URL)
        self.change(pushed="a2")
        self.assertEqual(self.tick(), [])
        self.assertIn("new go", self.status()[0])
        self.engine.person, self.tools.pr["reviewDecision"] = True, "APPROVED"
        merge(self.engine, self.cfg(), URL)
        self.assertEqual(self.merged, [(URL, "a2")])

    def go_that_waits(self):
        self.tools.pr["reviewDecision"], self.engine.person = "APPROVED", True
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        merge(self.engine, self.cfg(), URL)
        self.engine.person = False

    def test_a_pr_put_back_to_draft_is_left_to_the_lead_for_good(self):
        self.go_that_waits()
        self.tools.pr["isDraft"], self.tools.ci, self.tools.timeline_events = True, GREEN, TO_DRAFT
        finish_merges(self.engine, self.cfg())
        self.tools.heads, self.tools.ci_head, self.tools.notes[:] = ["a2"], "a2", []
        self.change(pushed="a2")
        self.assertEqual((self.tick(), self.tools.pr["isDraft"], self.tools.notes), ([], True, []))
        self.assertEqual(self.status(), ["unlanded repo/DE-1 it was put back to draft"])

    def test_events_it_cannot_read_are_a_wait(self):
        self.tools.timeline_events = ToolError("HTTP 502")
        self.assertEqual((self.tick(), self.tools.pr["isDraft"], self.tools.notes), ([], True, []))
        self.assertIn("HTTP 502", self.status()[0])
        self.tools.timeline_events = []
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_return_to_draft_during_the_wait_after_leaving_draft_stops_it(self):
        self.engine.wait = lambda seconds: setattr(self.tools, "timeline_events", TO_DRAFT)
        self.assertEqual(self.tick(), [])

    def test_the_events_are_read_only_where_all_else_passes(self):
        self.tools.timeline = mock.Mock(return_value=[])
        self.tools.ci = RUNNING
        self.tick()
        self.tools.ci, self.tools.open_threads = GREEN, lambda url: 1
        self.tick()
        self.tools.timeline.assert_not_called()

    def test_your_go_ended_any_other_way_holds_nothing(self):
        self.go_that_waits()
        self.tools.ci = RED
        finish_merges(self.engine, self.cfg())
        self.tools.pr["isDraft"], self.tools.ci, self.tools.heads, self.tools.ci_head = True, GREEN, ["a2"], "a2"
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.change(pushed="a2")
        self.assertEqual((len(self.tools.notes), self.tick()), (1, [(URL, "a2")]))

    def test_your_cancel_keeps_the_tick_off(self):
        self.go_that_waits()
        cancel(self.engine, self.cfg(), URL)
        self.tools.pr["isDraft"], self.tools.ci, self.tools.heads, self.tools.ci_head = True, GREEN, ["a2"], "a2"
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.change(pushed="a2")
        self.assertEqual((self.tick(), self.tools.pr["isDraft"]), ([], True))
        self.engine.person = True
        merge(self.engine, self.cfg(), URL)
        self.waited()
        self.assertEqual(self.merged, [(URL, "a2")])

    def test_a_refused_new_go_lifts_nothing(self):
        self.go_that_waits()
        cancel(self.engine, self.cfg(), URL)
        self.tools.pr["isDraft"], self.tools.ci, self.tools.heads, self.tools.ci_head = True, GREEN, ["a2"], "a2"
        self.change(pushed="a2")
        self.engine.person = True
        with self.assertRaises(ToolError):
            merge(self.engine, self.cfg(), URL, "a1" * 4)
        self.engine.person = False
        self.assertEqual(self.tick(), [])

    def test_a_new_go_that_waits_lifts_the_hold(self):
        self.go_that_waits()
        cancel(self.engine, self.cfg(), URL)
        self.tools.pr["isDraft"], self.tools.ci = True, GREEN
        self.go_that_waits()
        self.assertEqual(self.engine.store.read(CANCELLED), {})

    def test_status_drops_old_reasons_while_another_merge_goes_first_or_landing_is_off(self):
        for why, merging, how, said in (("another merge", {TOP: {}}, {}, {URL: "another merge in this repo goes first"}), ("landing off", {}, {"act": ("merge",)}, {})):
            with self.subTest(why):
                self.engine.store.write(LANDING_HELD, {URL: "its checks haven't passed"})
                self.engine.store.write(MERGING, merging)
                self.tick(**how)
                self.assertEqual(self.engine.store.read(LANDING_HELD), said)

    def test_a_cancel_is_said_behind_another_merge(self):
        self.engine.store.write(CANCELLED, {URL: "it waits for a new go"})
        self.engine.store.write(MERGING, {TOP: {}})
        self.tick()
        self.assertEqual(self.engine.store.read(LANDING_HELD), {URL: "it waits for a new go"})

    def test_a_failed_merge_is_told_once_until_the_head_moves(self):
        self.tools.merge = mock.Mock(side_effect=ToolError("GitHub said no"))
        self.tick()
        self.tick()
        self.assertEqual((self.tools.merge.call_count, len(self.tools.notes)), (1, 1))
        self.tools.heads, self.tools.ci_head, self.tools.pr["isDraft"] = ["a2"], "a2", True
        self.change(pushed="a2")
        self.tick()
        self.assertEqual((self.tools.merge.call_count, len(self.tools.notes)), (2, 2))

    def test_a_waiting_merge_holds_the_next_in_its_repo(self):
        self.engine.store.write(MERGING, {TOP: {}})
        self.assertEqual(self.tick(), [])

    def test_another_repo_goes_ahead(self):
        self.engine.store.write(MERGING, {TOP: {}})
        with cli_patch("repo_of", side_effect=lambda cfg, url: ("other" if url == TOP else "repo", "9")):
            self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_base_that_starts_running_holds_a_waiting_merge(self):
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        self.tick()
        self.tools.ci, self.tip, self.now = GREEN, RUNNING, self.now + 200
        finish_merges(self.engine, self.cfg())
        self.assertEqual((self.merged, list(self.engine.store.read(MERGING)), self.tools.notes), ([], [URL], []))
        self.tip = GREEN
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.merged, [(URL, "a1")])

    def test_status_says_why_a_waiting_merge_waits_out_a_red_base(self):
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        self.tick()
        other, slug = URL + "0", "/".join(URL.split("/")[-4:-2])
        self.engine.store.write(BASES, {other: {"repo": "repo", "slug": slug, "branch": "main", "commit": "c0", "files": [], "at": self.now, "red": ["ci"], "red_at": self.now, "done": False}})
        self.tools.ci, self.tip, self.tools.behind, self.now = GREEN, RED, lambda url, commit, head: 1, self.now + 200
        finish_merges(self.engine, self.cfg())
        self.tick()
        self.assertIn(f"CI on main is red after {other}", " ".join(self.status()))

    def test_an_open_thread_leaves_the_draft_as_it_is(self):
        self.tools.open_threads = lambda url: 1
        self.tick()
        self.assertEqual((self.tools.pr["isDraft"], len(self.tools.notes), self.merged), (True, 1, []))

    def test_a_change_during_the_wait_after_leaving_draft_stops_it(self):
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.engine.wait = lambda seconds: self.verdict("CHANGES_NEEDED")
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.tools.notes, [])

    def test_a_stack_whose_top_has_no_finished_run_is_left_to_the_lead(self):
        self.tools.open_stack = lambda url: [URL, TOP]
        self.tools.checks = mock.Mock(side_effect=AssertionError)  # local state says enough
        self.assertEqual((self.tick(), self.tools.pr["isDraft"], self.tools.notes), ([], True, []))
        self.assertEqual(self.status(), [f"unlanded repo/DE-1 {TOP} holds its stack: no finished run delivered it"])
        self.assertEqual(self.held(), ("leave", "it is in a stack"))  # no caller vouches for the rest of it

    def test_status_says_why_after_a_tick_is_killed_in_its_wait(self):
        self.engine.wait = mock.Mock(side_effect=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            self.tick()
        self.engine.holds = {}
        self.assertEqual((self.tick(), self.status()), ([], ["unlanded repo/DE-1 the tick already tried this commit, so it is left to the Principal"]))

    def test_a_merge_made_by_another_during_the_wait_is_not_the_ticks(self):
        self.engine.wait = lambda seconds: self.tools.pr.update(state="MERGED")
        self.tick()
        self.assertEqual((self.merged, self.kinds("landed_by_tick")), ([], []))

    def held(self, head="a1"):
        return hold(self.engine, self.cfg(), URL, head)

    def test_hold_waits_where_the_head_moved(self):
        self.tools.ci_head = "a2"
        self.assertEqual(self.held(), ("wait", "its head moved"))

    def test_hold_waits_for_a_required_check_missing_on_the_tip_of_the_base(self):
        self.tools.required, self.tools.ci = ("ci", "test"), GREEN + [{"name": "test", "state": "SUCCESS", "link": ""}]
        self.assertEqual(self.held(), ("wait", "the checks on main haven't all passed"))

    def test_hold_keeps_a_cancelled_pr(self):
        self.engine.store.write(CANCELLED, {URL: "it waits for a new go"})
        self.assertEqual(self.held(), ("held", "it waits for a new go"))

    def test_hold_leaves_a_pr_that_is_not_open(self):
        self.tools.pr["state"] = "CLOSED"
        self.assertEqual(self.held(), ("leave", "it is no longer open"))

    def test_hold_leaves_a_pr_that_conflicts(self):
        read = self.tools.against_base
        self.tools.against_base = lambda url, head: read(url, head) | {"mergeable": "CONFLICTING"}
        self.assertEqual(self.held()[0], "leave")

    def test_one_tick_starts_one_merge_in_a_repo(self):
        self.other("DE-2", pr=TOP)
        self.tools.merge = mock.Mock(side_effect=ToolError("GitHub said no"))  # a failed one takes the turn too
        self.tools.mark_ready = lambda work, url: None  # one fake holds both PRs, so it stays a draft
        self.tick()
        self.assertEqual(self.tools.merge.call_count, 1)

    def test_the_tick_leaves_a_pr_pushed_to_after_it_marked_it_ready(self):
        self.tools.merge = mock.Mock(side_effect=ToolError("GitHub said no"))
        self.tick()
        self.tools.heads, self.tools.ci_head = ["a2"], "a2"
        self.change(pushed="a2")
        self.tick()
        self.assertEqual(self.tools.merge.call_count, 1)

    def test_a_mark_ready_github_refused_is_no_mark(self):
        self.tools.mark_ready = mock.Mock(side_effect=ToolError("GitHub said no"))
        self.tick()
        self.tools.pr["isDraft"], self.tools.heads, self.tools.ci_head = False, ["a2"], "a2"
        self.change(pushed="a2")
        self.assertNotIn("ready", self.engine.store.read(LANDING).get(URL, {}))
        self.assertEqual(self.tick(), [])

    def test_a_head_it_pushed_keeps_its_mark(self):
        self.waits_on_checks()
        self.tools.heads, self.tools.ci_head = ["a2"], "a2"
        self.tools.parents = lambda url, sha: ["a1", "b1"]
        self.engine.store.write(MERGING, {url: entry | {"base": "b1", "ready": False, "checks": ["ci"]} for url, entry in self.engine.store.read(MERGING).items()})
        self.change(merge_after="DE-0 ships")
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.engine.store.read(LANDING)[URL]["ready"], "a2")

    def tick_waits(self):
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        self.tick()
        self.engine.person, self.tools.pr["reviewDecision"] = True, "APPROVED"
        return self.engine.store.read(MERGING)[URL]

    def test_a_merge_of_the_tick_put_back_to_draft_ends_no_go(self):
        self.tick_waits()
        self.tools.pr["isDraft"] = True
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.engine.store.read(DROPPED)[URL]["why"], "The tick left it, as the PR is a draft again.")

    def test_a_wait_for_the_base_has_no_time_limit(self):
        self.tick_waits()
        self.tools.ci, self.tip, self.now = GREEN, RUNNING, self.now + 2 * CI_MINUTES * 60
        finish_merges(self.engine, self.cfg())
        self.assertIn(URL, self.engine.store.read(MERGING))

    def test_a_number_key_is_named_with_a_hash_or_its_repo(self):
        self.change(key="3")
        for text, merged in (("see #3", []), ("repo/3 failed", []), ("see #30 and repo/30", [(URL, "a1")])):
            with self.subTest(text):
                self.other("DE-7", pr="", stands="stop", reason=text)
                self.assertEqual(self.tick(), merged)

    def listed(self, head):
        listing = self.other("DE-5", stands="wait", independent=True, offered=True, read_head="a1")
        folder = self.engine.store.files(listing)
        (folder / MERGES).write_text(f"{URL}\n", encoding="utf-8")
        (folder / MERGE_HEADS).write_text(json.dumps({URL: head} if head else {}), encoding="utf-8")
        return listing

    def give_listed(self, listing):
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(self.engine, "answer") as answer, mock.patch.object(self.engine, "ask_again") as asked:
            merge_listed(self.engine, self.cfg(), listing)
        return answer.call_count + asked.call_count

    def updated_by_the_tick(self):
        self.tools.heads, self.tools.ci_head, self.tools.ci = ["a2"], "a2", GREEN
        self.tools.parents = lambda url, sha: ["a1", "b1"]
        self.engine.store.write(MERGING, {url: entry | {"base": "b1", "ready": False, "checks": ["ci"]} for url, entry in self.engine.store.read(MERGING).items()})
        return self.engine.store.read(MERGING)[URL]

    def test_an_updated_pr_given_up_as_github_drops_stays_given_up(self):
        self.tick_waits()
        self.updated_by_the_tick()
        self.tools.ci = RED
        self.now += 200
        with self.offline_from_the_notice():
            finish_merges(self.engine, self.cfg())
        self.tools.ci = GREEN
        self.assertEqual((self.tick(), len(self.tools.notes)), ([], 1))
        self.assertIn("its last merge failed at this commit: Checks failed", self.status()[0])

    def test_your_go_at_the_head_ends_the_entry_of_the_tick(self):
        self.tick_waits()
        self.tools.ci = GREEN
        merge(self.engine, self.cfg(), URL, "a1")
        self.assertEqual((self.engine.store.read(MERGING), self.merged), ({}, [(URL, "a1")]))

    def test_a_listed_go_at_the_head_ends_the_entry_of_the_tick(self):
        self.tick_waits()
        self.tools.ci, self.tools.approve, self.labels = GREEN, mock.Mock(), ["size-s", "risk-high"]  # your go is free of the rules of the tick
        self.assertEqual(self.give_listed(self.listed("a1")), 1)
        self.assertEqual((self.engine.store.read(MERGING), self.merged), ({}, [(URL, "a1")]))

    def test_a_listed_go_whose_approval_cannot_reach_github_is_answered(self):
        self.tick_waits()
        self.tools.approve = mock.Mock(side_effect=Offline("offline"))
        self.assertEqual(self.give_listed(self.listed("a1")), 1)
        self.assertEqual((self.engine.store.read(MERGING), self.merged), ({}, []))

    def test_your_go_at_another_commit_is_refused_and_leaves_the_entry_of_the_tick(self):
        self.tick_waits()
        entry = self.updated_by_the_tick()
        for sha in ("b2" * 4, "a1"):
            with self.subTest(sha), self.assertRaises(HeadMoved):
                merge(self.engine, self.cfg(), URL, sha)
            self.assertEqual((self.engine.store.read(MERGING)[URL], self.merged), (entry, []))

    def test_a_go_that_cannot_reach_github_is_not_taken(self):
        entry = self.tick_waits()
        listing = self.listed("a1")
        self.tools.checks = mock.Mock(side_effect=Offline("offline"))
        for how, go in (("merge", lambda: merge(self.engine, self.cfg(), URL)), ("merge-listed", lambda: self.give_listed(listing))):
            with self.subTest(how), self.assertRaisesRegex(Offline, "give it again"):
                go()
            self.assertEqual(self.engine.store.read(MERGING)[URL], entry)
        self.assertTrue((self.engine.store.files(listing) / MERGES).exists())

    def test_an_offline_listed_go_for_two_prs_leaves_both_entries_of_the_tick(self):
        entry = self.tick_waits()
        self.engine.store.write(MERGING, {URL: entry, TOP: entry})
        listing = self.listed("a1")
        folder = self.engine.store.files(listing)
        (folder / MERGES).write_text(f"{URL}\n{TOP}\n", encoding="utf-8")
        (folder / MERGE_HEADS).write_text(json.dumps({URL: "a1", TOP: "a1"}), encoding="utf-8")
        self.tools.checks = mock.Mock(side_effect=[("a1", GREEN), Offline("offline")])
        with self.assertRaises(Offline):
            self.give_listed(listing)
        self.assertEqual(self.engine.store.read(MERGING), {URL: entry, TOP: entry})

    def test_the_tick_takes_up_a_pr_again_after_your_go_is_refused(self):
        self.tick_waits()
        with self.assertRaisesRegex(ToolError, "checks pending"):
            merge(self.engine, self.cfg(), URL)
        self.engine.person, self.tools.ci, self.now = False, GREEN, self.now + 200
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_listed_go_at_another_commit_is_answered_and_approves_nothing(self):
        self.tick_waits()
        entry = self.updated_by_the_tick()
        self.tools.approve = mock.Mock()
        for head in ("a1", ""):
            with self.subTest(head):
                self.assertEqual(self.give_listed(self.listed(head)), 1)
                self.assertEqual((self.engine.store.read(MERGING)[URL], self.tools.approve.call_count, self.merged), (entry, 0, []))

    def test_a_listed_go_of_the_lead_is_not_one_of_a_person(self):
        self.tick_waits()
        self.engine.person, self.tools.approve = False, mock.Mock()
        self.assertEqual(self.give_listed(self.listed("a1")), 1)
        self.assertEqual((self.engine.store.read(MERGING), self.tools.approve.call_count, self.merged), ({}, 0, []))

    def test_status_says_why_a_ready_pr_with_no_mark_at_its_head_is_left(self):
        for why, mark, said in (("no mark", {}, "it has left draft with no mark from the tick"), ("a push", {"ready": "a0"}, "it was pushed to since the tick marked it ready")):
            with self.subTest(why):
                self.tools.pr["isDraft"] = False
                self.engine.store.write(LANDING, {URL: {"head": ""} | mark})
                self.assertEqual(self.tick(), [])
                self.assertEqual(self.status(), [f"unlanded repo/DE-1 {said}, so it is left to the Principal"])

    def test_a_merge_it_sent_is_recorded_for_a_run_already_landed(self):
        def merge_then_offline(url, admin, sha):
            self.tools.pr["state"], real = "MERGED", self.tools.pr_state
            self.tools.pr_state = mock.Mock(side_effect=Offline("offline"))
            self.back = lambda: setattr(self.tools, "pr_state", real)
            raise Offline("offline")

        self.tools.merge = merge_then_offline
        self.tick()
        self.back()
        self.change(landed="merged")
        self.tick()
        finish_merges(self.engine, self.cfg())
        self.assertEqual([e["pr"] for e in self.kinds("landed_by_tick")], [URL])

    def test_a_waiting_merge_that_lands_behind_two_errors_is_not_told_as_unmerged(self):
        self.waits_on_checks()
        real = self.tools.pr_state

        def merge_then_502(url, admin, sha):
            self.tools.pr["state"] = "MERGED"
            self.tools.pr_state = mock.Mock(side_effect=ToolError("HTTP 502"))
            raise ToolError("HTTP 502")

        self.tools.merge = merge_then_502
        finish_merges(self.engine, self.cfg())
        self.tools.pr_state = real
        finish_merges(self.engine, self.cfg())
        self.assertEqual((self.tools.notes, self.engine.store.read(DROPPED), [e["pr"] for e in self.kinds("landed_by_tick")]), ([], {}, [URL]))

    def test_a_merge_github_did_not_take_is_not_credited_to_the_tick_later(self):
        self.tools.merge = mock.Mock(side_effect=Offline("offline"))
        self.tick()
        self.tools.pr["state"] = "MERGED"  # by you, on GitHub
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.kinds("landed_by_tick"), [])

    def test_checks_that_never_end_are_told_and_give_up_the_turn(self):
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.engine.wait = lambda seconds: setattr(self, "tip", RUNNING)
        self.tick()
        self.tip, self.tools.ci = GREEN, RUNNING
        self.tick()
        self.now += CI_MINUTES * 60 - 1
        self.tick()
        self.assertEqual(self.tools.notes, [])
        self.now += 1
        self.tick()
        self.tick()
        self.assertEqual((len(self.tools.notes), self.merged), (1, []))

    def test_a_merge_of_yours_that_errors_after_landing_still_raises(self):
        def merge_then_fail(url, admin, sha):
            self.tools.pr["state"] = "MERGED"
            raise ToolError("HTTP 502")

        self.tools.merge, self.engine.person, self.tools.pr["reviewDecision"] = merge_then_fail, True, "APPROVED"
        self.tools.pr["isDraft"] = False
        with self.assertRaises(ToolError):
            merge(self.engine, self.cfg(), URL)


if __name__ == "__main__":
    unittest.main()
