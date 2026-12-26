import isolation  # noqa: F401
import ast
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import launch, lead, learn, profiles, transcripts  # noqa: E402
from workshop.card import parse  # noqa: E402
from workshop.engine_base import MERGE_HEADS, MERGES  # noqa: E402
from workshop.engine_reviews import blocking_ids  # noqa: E402
from workshop.features import hold, note  # noqa: E402
from workshop.merging import merge_listed  # noqa: E402
from workshop.pipeline import PipelineError  # noqa: E402
from workshop.pipeline import prompt_text  # noqa: E402
from workshop.tick import advance_all, check_work_items  # noqa: E402
from workshop.sources import IndependentSource, ReplySource, WorkItem  # noqa: E402
from workshop.tick import start_reviews  # noqa: E402
from workshop.shell import Limited  # noqa: E402
from workshop.tools import ToolError, Tools  # noqa: E402
from fakes import Case, FakeSource  # noqa: E402
from test_cli import merging_engine  # noqa: E402

URL = "https://github.com/o/r/pull/9"
CLEAN = "## Findings\n\n### F1 note: a name could be clearer\n\nOn `a.py:3`.\n\nVERDICT: PASS\n"
BLOCKED = "## Findings\n\n### F1 blocking: the total is wrong\n\nIn `total.py:12`, a zero total divides.\n\nVERDICT: CHANGES_NEEDED\n"

PASSED = {"name": "test", "state": "SUCCESS", "link": "https://github.com/o/r/actions/runs/1"}
FULL = "Run the repo's own checks yourself."


class ReviewSource(FakeSource):
    def __init__(self, path, work_item):
        super().__init__()

    def details(self, key):
        return {"baseRefName": "main"}


class Review(Case):
    def setUp(self):
        super().setUp()
        self.cfg = {"repos": {"repo": {"path": str(self.root)}}, "max_active": 5}
        self.replies, self.full = [], False

    def draft(self, wants=True):
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        run.pr, run.wants_review = URL, wants
        self.engine.save(run)
        return run

    def tick(self):
        patches = (mock.patch("workshop.launch.repo_of", return_value=("repo", "9")), mock.patch("workshop.launch.IndependentSource", ReviewSource), mock.patch("workshop.launch.make_source", return_value=self.source), mock.patch("workshop.tick.no_room", side_effect=lambda engine, cfg: self.full), mock.patch("workshop.tick.begin_reply", side_effect=lambda engine, cfg, url, found="": self.replies.append((url, found)) or mock.Mock()))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        start_reviews(self.engine, self.cfg)

    def reviews(self):
        return [r for r in self.engine.store.all() if r.independent]

    def report(self, run, text):
        (self.engine.store.files(run) / "second-ai-review.md").write_text(text, encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def review(self, text):
        self.draft()
        self.tick()
        (run,) = self.reviews()
        return self.report(run, text)

    def test_a_drafted_pr_in_a_cell_with_the_setting_gets_one_review_run(self):
        run = self.draft()
        self.tick()
        self.tick()
        (review,) = self.reviews()
        self.assertEqual((review.key, review.pr, self.engine.store.load("repo", "DE-1").reviewed_by), ("rev-9", URL, "rev-9"))
        self.assertEqual(run.key, "DE-1")
        self.assertEqual([e["type"] for e in self.engine.store.history() if e["type"] == "second_ai_review"], ["second_ai_review"])

    def test_a_held_run_gets_its_review_after_hold_off(self):
        run = self.draft()
        run.stands, run.hold_reason = "finished", "Put aside"
        self.engine.save(run)
        self.tick()
        self.assertEqual(self.reviews(), [])
        hold.hold(self.engine, ["hold", "off", "DE-1"])
        self.tick()
        self.assertEqual(len(self.reviews()), 1)

    def test_a_stopped_review_records_no_verdict_and_a_dropped_one_stays_dropped(self):
        self.draft()
        self.tick()
        (review,) = self.reviews()
        note.note(self.engine, ["note", review.key, "Not now.", "--stop"])
        (review,) = self.reviews()
        self.assertEqual((review.stands, review.step_agent, review.landed), ("stop", "", ""))
        self.assertIn("starts the review again", review.reason)
        self.engine.drop(review)
        self.tick()
        self.assertEqual([r.landed for r in self.reviews()], ["dropped"])

    def test_a_cell_with_the_setting_off_gets_no_review_run(self):
        self.draft(wants=False)
        self.tick()
        self.assertEqual(self.reviews(), [])

    def test_a_full_house_holds_the_review_back_until_there_is_room(self):
        self.draft()
        self.full = True
        self.tick()
        self.assertEqual(self.reviews(), [])
        self.full = False
        self.tick()
        self.assertEqual(len(self.reviews()), 1)

    def test_a_draft_that_has_left_draft_gets_none(self):
        run = self.draft()
        run.opened = True
        self.engine.save(run)
        self.tick()
        self.assertEqual(self.reviews(), [])

    def test_the_reviewer_is_given_the_work_item_and_no_report_of_the_run_that_built_it(self):
        self.draft()
        self.tick()
        prompt = self.tools.prompts[-1][1]
        self.assertIn("work-item.md", prompt)
        for name in ("tasks.md", "build.md", "/ai-review.md", "security.md", "qa.md"):
            self.assertNotIn(name, prompt)

    def sent(self, checks, head="", changed=()):
        self.draft()
        self.tools.ci, self.tools.ci_head, self.tools.changed = checks, head, list(changed)
        self.tick()
        return self.tools.prompts[-1][1]

    def test_ci_passed_on_the_commit_it_reads_skips_the_suite(self):
        prompt = self.sent([PASSED])
        self.assertIn(f"CI passed on `one`, the commit you're reading: {PASSED['link']}. Don't run", prompt)
        self.assertIn('Name that CI run under "What you checked"', prompt)
        self.assertIn("Still run the tests the diff touches", prompt)
        self.assertIn("Probe a suspected fault", prompt)
        self.assertNotIn(FULL, prompt)

    def test_no_test_check_gets_a_full_run(self):
        self.assertIn(FULL, self.sent([PASSED | {"name": "lint"}]))

    def test_pending_gets_a_full_run(self):
        self.assertIn(FULL, self.sent([PASSED | {"state": ""}]))

    def test_red_gets_a_full_run(self):
        self.assertIn(FULL, self.sent([PASSED | {"state": "FAILURE"}]))

    def test_skipped_gets_a_full_run(self):
        self.assertIn(FULL, self.sent([PASSED | {"state": "SKIPPED"}]))

    def test_neutral_gets_a_full_run(self):
        self.assertIn(FULL, self.sent([PASSED | {"state": "NEUTRAL"}]))

    def test_one_of_two_not_passed_gets_a_full_run(self):
        self.assertIn(FULL, self.sent([PASSED, PASSED | {"state": "FAILURE"}]))

    def test_no_link_gets_a_full_run(self):
        self.assertIn(FULL, self.sent([PASSED | {"link": ""}]))

    def test_another_head_gets_a_full_run(self):
        self.assertIn(FULL, self.sent([PASSED], head="other"))

    def test_uncommitted_changes_gets_a_full_run(self):
        self.assertIn(FULL, self.sent([PASSED], changed=[" M a.py"]))

    def test_a_failed_read_of_ci_gets_a_full_run_and_is_recorded(self):
        with mock.patch.object(self.tools, "checks", side_effect=ToolError("gh is down")):
            prompt = self.sent([PASSED])
        self.assertIn(FULL, prompt)
        self.assertIn("CI before the second AI review: gh is down", [e.get("reason") for e in self.engine.store.history() if e["type"] == "check_failed"])

    def test_a_clean_verdict_is_offered_for_merge_at_the_commit_it_read(self):
        run = self.review(CLEAN)
        folder = self.engine.store.files(run)
        self.assertEqual((run.stands, run.offered), ("wait", True))
        self.assertEqual(MERGES and (folder / MERGES).read_text(encoding="utf-8").split(), [URL])
        self.assertEqual(json.loads((folder / MERGE_HEADS).read_text(encoding="utf-8")), {URL: run.read_head})
        self.assertIn("a name could be clearer", run.reason)
        _, cards, problems = parse(run.reason, words=False)
        self.assertEqual((len(cards), problems, cards[0].picked()), (1, [], 1))
        verdict = [e for e in self.engine.store.history() if e["type"] == "independent_verdict"]
        self.assertEqual([(e["verdict"], e["blocking"], e["head"]) for e in verdict], [("PASS", [], run.read_head)])
        self.assertEqual(self.replies, [])

    def test_a_report_that_changed_after_the_reviewer_ended_its_turn_is_not_acted_on(self):
        for text in (CLEAN, BLOCKED):
            with self.subTest(text):
                self.setUp()
                self.draft()
                self.tick()
                (run,) = self.reviews()
                report = self.engine.store.files(run) / "second-ai-review.md"
                report.write_text(text, encoding="utf-8")
                self.tools.turn_over = report.stat().st_ctime
                self.change_later(report, text + "\n")
                self.tools.statuses[run.step_agent] = "idle"
                run = self.engine.advance(run)
                self.tick()
                self.assertEqual((run.stands, run.offered, self.replies), ("stop", False, []))
                self.assertIn("changed after its agent ended the turn", run.reason)
                self.assertFalse((self.engine.store.files(run) / MERGES).exists())
                self.engine.retry(run)
                self.assertFalse(report.exists())  # set aside, so the new reviewer writes its own

    def test_a_report_that_changed_after_its_verdict_was_taken_starts_no_reply(self):
        run = self.review(BLOCKED)
        self.change_later(self.engine.store.files(run) / "second-ai-review.md", BLOCKED + "\n")
        self.tick()
        self.tick()
        self.assertEqual(self.replies, [])
        said = [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]
        self.assertEqual(said, ["Its report changed after the verdict was taken, so no reply starts."])

    def test_a_retry_takes_the_folder_of_the_review_as_it_stands(self):
        self.draft()
        self.tick()
        (run,) = self.reviews()
        run.folder_ino = 0  # another folder than the one there, as on a run that noted none
        self.engine.save(run)
        run = self.report(run, CLEAN)
        self.assertEqual(run.stands, "stop")
        self.assertIn("isn't the one the run started with", run.reason)
        self.engine.retry(run)
        run = self.report(self.engine.store.load("repo", run.key), CLEAN)
        self.assertTrue(run.offered)

    def test_a_retry_that_runs_no_reviewer_refuses_a_swapped_folder(self):
        run = self.review("VERDICT: PASS\n")
        folder = self.engine.store.files(run)
        planted = shutil.copytree(folder, folder.with_name("planted"), symlinks=True)
        (planted / "second-ai-review.md").write_text(CLEAN, encoding="utf-8")
        folder.rename(folder.with_name("read"))
        planted.rename(folder)
        run = self.engine.retry(run)
        self.assertFalse(run.offered)
        self.assertIn("isn't the one the run started with", run.reason)

    def test_a_retry_with_a_note_to_a_live_reviewer_refuses_a_swapped_folder(self):
        self.draft()
        self.tick()
        (run,) = self.reviews()
        folder = self.engine.store.files(run)
        (folder / "ask.md").write_text("Ask: Which total?\nWhy now: It shows.\nOption 1: The gross one. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.phase), ("wait", "prompted"))
        planted = shutil.copytree(folder, folder.with_name("planted"), symlinks=True)
        (planted / "second-ai-review.md").write_text(CLEAN, encoding="utf-8")
        folder.rename(folder.with_name("read"))
        planted.rename(folder)
        run = self.engine.retry(run, "the gross one")
        run = self.report(run, CLEAN)
        self.assertFalse(run.offered)
        self.assertIn("isn't the one the run started with", run.reason)

    def asked(self, text):
        """A review that wrote `text`, asked a question and ended its turn."""
        self.draft()
        self.tick()
        (run,) = self.reviews()
        (self.engine.store.files(run) / "ask.md").write_text("Ask: Which total?\nWhy now: It shows.\nOption 1: The gross one. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        run = self.report(run, text)
        self.assertEqual(run.stands, "wait")
        return run

    def test_a_report_planted_between_two_turns_is_never_taken(self):
        ways = {
            "retry": lambda run: self.engine.retry(run, "the gross one"),
            "answer": lambda run: self.engine.answer(run, "the gross one"),
            "lead": lambda run: self.engine.answer(run, "the gross one", who="The Operator", person=False),
        }
        for name, way in ways.items():
            with self.subTest(name):
                self.setUp()
                run = self.asked(BLOCKED)
                report = self.engine.store.files(run) / "second-ai-review.md"
                report.write_text(CLEAN, encoding="utf-8")
                run = way(run)
                self.assertIn("Workshop set your report aside as", self.tools.prompts[-1][1])
                for status in ("working", "stop"):  # the first time, a new reviewer starts
                    self.tools.statuses[run.step_agent] = "idle"  # it replies and leaves the file alone
                    run = self.engine.advance(run)
                    self.assertEqual((run.stands, run.offered, report.exists()), (status, False, False))
                self.assertIn("finished without writing second-ai-review.md", run.reason)

    def test_a_reviewer_sent_back_to_its_report_writes_it_again(self):
        self.draft()
        self.tick()
        (run,) = self.reviews()
        run = self.report(run, CLEAN.replace("VERDICT: PASS", ""))
        report = self.engine.store.files(run) / "second-ai-review.md"
        self.assertFalse(report.exists())
        self.assertIn(f"Write `{report}` again in full", self.tools.prompts[-1][1])
        self.assertTrue(self.report(run, CLEAN).offered)

    def test_a_reviewers_report_is_read_for_a_verdict_in_one_place(self):
        package = Path(__file__).resolve().parents[1] / "workshop"
        readers, named, senders = set(), set(), set()
        for path in package.rglob("*.py"):
            for function in (n for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.FunctionDef)):
                where = f"{path.stem}.{function.name}"
                nodes = list(ast.walk(function))
                routed = {id(n) for call in nodes if isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "_new_turn" for argument in call.args for n in ast.walk(argument)}
                for node in nodes:
                    if isinstance(node, ast.Constant) and node.value == "second-ai-review.md":
                        named.add(where)
                    if not isinstance(node, ast.Attribute):
                        continue
                    if node.attr == "reviewer_report":
                        readers.add(where)
                    if node.attr in ("prompt", "tell", "nudge") and getattr(node.value, "attr", "") == "tools" and id(node) not in routed:
                        senders.add(where)
        self.assertEqual(readers, {"engine_reviews._finish_independent", "engine_reviews._finish_check", "engine_reviews.end_if_merged", "tick.start_reviews"})
        self.assertEqual(named, set())  # the path comes from the step, so no code builds its own
        # A new turn sets the report aside, as `_prompt_agent` does itself. A your-review is the builder's.
        self.assertEqual(senders, {"engine_steps._new_turn", "engine_steps._prompt_agent", "engine_steps._brief_lead"})

        opened, real = set(), io.open

        def spy(file, *args, **kwargs):
            name, mode = os.path.basename(str(file)), args[0] if args else kwargs.get("mode", "r")
            if name.startswith("second-ai-review") and name.endswith(".md") and Path(file).parent != package / "prompts" and "r" in mode:
                frame = sys._getframe(1)
                while frame and package not in Path(frame.f_code.co_filename).parents:
                    frame = frame.f_back
                if frame:
                    opened.add(frame.f_code.co_name)
            return real(file, *args, **kwargs)

        with mock.patch("io.open", spy), mock.patch("builtins.open", spy):  # `Path.open` goes through the first
            self.walk_the_paths()
        # The others read it to learn whether the turn wrote a verdict, and act on none.
        self.assertEqual(opened, {"reviewer_report", "_agreed", "_agent_finished", "_verdict_missing"})

    def walk_the_paths(self):
        """Takes reviews down each way to their report: a turn that ends, `retry`, `answer` and a merge."""
        self.review(BLOCKED)
        self.tick()
        self.setUp()
        self.engine.retry(self.review("VERDICT: PASS\n"))
        ways = (
            lambda run: self.engine.retry(run, "the gross one"),
            lambda run: self.engine.answer(run, "the gross one"),
            lambda run: self.engine.answer(run, "the gross one", who="The Operator", person=False),
        )
        for way in ways:
            self.setUp()
            run = way(self.asked(BLOCKED))
            self.assertTrue(self.report(run, CLEAN).offered)
        for set_aside in (False, True):
            self.setUp()
            run = self.asked(BLOCKED)
            if set_aside:
                run = self.engine.answer(run, "the gross one")
            self.tools.statuses[run.step_agent] = "idle"
            self.tools.pr = {"state": "MERGED"}
            self.assertTrue(self.engine.end_if_merged(run).found_late)

    def test_the_folder_is_noted_only_where_an_agent_is_given_work(self):
        package = Path(__file__).resolve().parents[1] / "workshop"
        set_in = [path.name for path in package.rglob("*.py") for line in path.read_text(encoding="utf-8").splitlines() if re.search(r"folder_ino\s*=(?!=)", line)]
        self.assertEqual(set_in, ["engine_steps.py"])

    def test_a_review_that_ends_writes_the_settings_of_the_delivery_again(self):
        self.draft()
        self.tick()
        (run,) = self.reviews()
        self.tools.kept_folders = []  # the delivery wrote these settings before the review started
        self.report(run, CLEAN)  # its leave to write its report was in the file the two share
        self.assertIn(self.engine.store.files(self.engine.store.load("repo", "DE-1")), [kept.path for kept in self.tools.kept_folders])

    def test_the_offer_closes_without_asking_the_reviewer_again(self):
        run = self.review(CLEAN)
        before = len(self.tools.prompts)
        run = self.engine.answer(run, "Approved and merged.", who="Workshop, on the person's go,")
        self.assertEqual((run.stands, run.landed), ("finished", "reviewed"))
        self.assertEqual(len(self.tools.prompts), before)
        self.assertFalse((self.engine.store.files(run) / MERGES).exists())

    def test_a_blocking_finding_starts_a_reply_run_with_the_finding_and_no_offer(self):
        run = self.review(BLOCKED)
        self.assertFalse(run.offered)
        self.assertFalse((self.engine.store.files(run) / MERGES).exists())
        self.tick()
        self.tick()
        ((url, found),) = self.replies
        self.assertEqual(url, URL)
        self.assertIn("total.py:12", found)
        self.assertEqual([e["findings"] for e in self.engine.store.history() if e["type"] == "independent_reply"], [["F1"]])

    def replies_after(self, failed):
        """The calls to start a reply and what was said of the first two, which fail."""
        self.review(BLOCKED)
        self.tick()  # the patches are in place, and it starts the one reply
        (review,) = self.reviews()
        review.handed = False
        self.engine.save(review)
        said = lambda: (len(self.tools.notes), [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"])
        before = said()
        with mock.patch("workshop.tick.begin_reply", side_effect=failed) as start:
            for _ in range(2):
                start_reviews(self.engine, self.cfg)
        notes, reasons = said()
        self.replies.clear()
        start_reviews(self.engine, self.cfg)
        return start.call_count, notes - before[0], reasons[len(before[1]) :]

    def test_a_reply_the_limit_refused_starts_after_the_wait_and_says_nothing(self):
        wrapped = ToolError("the start failed")
        wrapped.__cause__ = Limited("used up")
        self.assertEqual(self.replies_after(wrapped), (2, 0, []))
        self.assertEqual([url for url, _ in self.replies], [URL])
        self.assertTrue(self.reviews()[0].handed)

    def test_a_reply_that_fails_for_another_reason_is_said_once_and_not_tried_again(self):
        self.assertEqual(self.replies_after(ToolError("gh is down")), (1, 1, ["The reply to the second AI review didn't start: gh is down"]))
        self.assertEqual(self.replies, [])

    def test_a_report_with_no_findings_section_is_not_acted_on(self):
        run = self.review("VERDICT: PASS\n")
        self.assertEqual(run.stands, "stop")
        self.assertFalse(run.offered)

    def test_a_pass_with_a_blocking_finding_is_not_offered(self):
        run = self.review(BLOCKED.replace("CHANGES_NEEDED", "PASS"))
        self.assertFalse(run.offered)
        self.assertEqual(blocking_ids(self.engine.reviewer_report(run)[0]), ["F1"])

    def test_the_lead_agent_never_answers_the_offer(self):
        run = self.review(CLEAN)
        self.assertEqual(lead.question(run), "")

    def test_a_merge_offer_does_not_hold_back_the_watch(self):
        delivery = self.draft()
        self.tick()
        (review,) = self.reviews()
        self.assertTrue(self.engine.other_run(delivery))
        self.report(review, CLEAN)
        self.assertFalse(self.engine.other_run(self.engine.store.load("repo", "DE-1")))

    def writer(self, key="conflict-9", **kind):
        with mock.patch.object(self.source, "details", return_value={"baseRefName": "main"}, create=True):
            return self.engine.start("repo", key, self.root, "main", {"steps": [{"id": "fix-conflict", "stage": "Build", "kind": "agent", "prompt": "fix-conflict.md", "report": "fix-conflict"}]}, self.source, pr=URL, **(kind or {"fixing": True, "resolving": True}))

    def ended(self, run, **how):
        run = self.engine.store.load("repo", run.key)
        for name, value in ({"state": "finished", "landed": "green"} | how).items():
            setattr(run, name, value)
        self.engine.save(run)

    def test_a_review_waits_for_a_clash_fix_and_reads_the_head_it_leaves(self):
        self.draft()
        fix = self.writer()
        for status in ("working", "wait", "stop"):
            self.ended(fix, stands=status, landed="")
            self.tick()
            self.assertEqual(self.reviews(), [], status)
        self.tools.heads[0] = "merged"
        self.ended(fix)
        self.tick()
        (review,) = self.reviews()
        self.assertEqual((review.stands, review.read_head), ("working", "merged"))

    def test_a_review_waits_until_a_reply_is_sent(self):
        self.draft()
        reply = self.writer("reply-9", replying=True)
        self.ended(reply, landed="")
        self.tick()
        self.assertEqual(self.reviews(), [])
        self.ended(reply, landed="", replied=True)
        self.tick()
        self.assertEqual(len(self.reviews()), 1)

    def test_a_reply_with_nothing_to_send_holds_no_review(self):
        self.draft()
        reply = self.writer("reply-9", replying=True)
        (self.engine.store.files(reply) / "replies.json").write_text("[]")
        self.ended(reply, landed="")
        self.tick()
        self.assertEqual(len(self.reviews()), 1)

    def test_a_writer_ends_a_running_review_which_starts_again_on_the_new_head(self):
        self.draft()
        self.tick()
        fix = self.writer()
        (review,) = self.reviews()
        self.assertEqual((fix.stands, review.stands, review.landed, review.worktree), ("working", "finished", "dropped", ""))
        self.tools.heads[0] = "merged"
        advance_all(self.engine)
        self.tick()
        self.assertEqual([r.stands for r in self.reviews()], ["finished"])
        self.ended(fix)
        self.tick()
        (review,) = self.reviews()
        self.assertEqual((review.stands, review.landed, review.read_head), ("working", "", "merged"))
        self.assertEqual(self.report(review, CLEAN).offered, True)
        self.assertNotIn("stop", [e["type"] for e in self.engine.store.events(review)])

    def test_a_review_that_changed_a_file_stops_when_a_writer_starts(self):
        self.draft()
        self.tick()
        self.tools.changed = [" M a.py"]
        self.writer()
        (review,) = self.reviews()
        self.assertEqual((review.stands, review.reason), ("stop", "second-ai-review is read-only but changed files."))

    def test_a_review_that_changes_a_file_still_stops(self):
        self.draft()
        self.tick()
        (review,) = self.reviews()
        self.tools.changed = [" M a.py"]
        review = self.report(review, CLEAN)
        self.assertEqual((review.stands, review.reason), ("stop", "second-ai-review is read-only but changed files."))

    def test_a_rework_of_the_delivery_ends_its_review_within_one_tick(self):
        delivery = self.draft()
        self.tick()
        (self.engine.store.files(delivery) / "rework.md").write_text("Change it.", encoding="utf-8")
        advance_all(self.engine)
        (review,) = self.reviews()
        delivery = self.engine.store.load("repo", "DE-1")
        self.assertEqual((review.stands, review.landed, delivery.stands, delivery.reviewed_by), ("finished", "dropped", "working", ""))

    def test_a_merge_offer_is_kept_when_a_writer_starts(self):
        self.review(CLEAN)
        self.writer()
        (review,) = self.reviews()
        self.assertEqual((review.stands, review.offered), ("wait", True))


class Real(Case):
    """The reviewer's source as launch builds it, with the work item and the PR told apart."""

    def setUp(self):
        super().setUp()
        self.cfg = {"repos": {"repo": {"path": str(self.root)}}, "max_active": 5}
        self.source.get = lambda key: WorkItem(key, "Title", "THE WORK ITEM" if key == "DE-1" else "THE PR BODY")
        for patch in (mock.patch("workshop.launch.state_root", return_value=self.engine.store.root), mock.patch("workshop.launch.make_source", return_value=self.source), mock.patch("workshop.launch.repo_of", return_value=("repo", "9")), mock.patch("workshop.launch.PullRequestSource.details", return_value={"baseRefName": "main"}), mock.patch("workshop.launch.PullRequestSource.guard", return_value="")):
            patch.start()
            self.addCleanup(patch.stop)
        self.engine.source_for = launch.source_for(self.cfg)

    def started(self):
        delivery = self.to_verify()
        delivery.pr = URL
        self.engine.save(delivery)
        return delivery, launch.begin_independent(self.engine, self.cfg, delivery)

    def test_the_brief_holds_the_work_item_and_not_the_pr_body(self):
        _, run = self.started()
        brief = (self.engine.store.files(run) / "work-item.md").read_text(encoding="utf-8")
        self.assertIn("THE WORK ITEM", brief)
        self.assertNotIn("THE PR BODY", brief)

    def test_a_review_whose_delivery_restarted_reads_no_work_item_and_does_not_crash(self):
        delivery, run = self.started()
        delivery.reviewed_by = ""
        self.engine.save(delivery)
        with self.assertRaises(KeyError):
            self.engine.source_for(run).get(run.key)
        self.engine.source_for(run).finish(run.key)

    def test_a_stopped_review_whose_delivery_restarted_is_closed_by_the_tick(self):
        delivery, run = self.started()
        run.stands = "wait"
        self.engine.save(run)
        delivery.reviewed_by = ""
        self.engine.save(delivery)
        check_work_items(self.engine)
        self.assertEqual((self.engine.store.load("repo", run.key).stands, self.engine.store.load("repo", run.key).landed), ("finished", "dropped"))

    def test_a_reviewer_lets_go_of_its_pane_when_its_step_ends_even_if_the_report_stops(self):
        _, run = self.started()
        run.step_pane, run.step_agent = "pane-1", "agent-1"
        self.engine.save(run)
        self.tools.statuses["agent-1"] = "idle"
        (self.engine.store.files(run) / "second-ai-review.md").write_text("VERDICT: PASS\n", encoding="utf-8")
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.step_pane), ("stop", ""))


MIXED = "## Findings\n\n### F1 blocking: the total is wrong\n\nIn `total.py:12`, a zero total divides.\n\n### F2 note: a name could be clearer\n\nOn `names.py:3`.\n\nVERDICT: CHANGES_NEEDED\n"
LATER = "## Findings\n\n### F1 blocking: the date is off\n\nIn `dates.py:7`, the month is one short.\n\nVERDICT: CHANGES_NEEDED\n"


class Findings(Case):
    """From the tick to the brief of the reply run, with only GitHub and the work item made up."""

    def setUp(self):
        super().setUp()
        self.cfg = {"repos": {"repo": {"path": str(self.root)}}, "max_active": 5}
        details = {"baseRefName": "main", "title": "T", "body": "THE PR BODY", "url": URL}
        said = {"reviews": {"nodes": []}, "comments": {"nodes": []}, "reviewThreads": {"nodes": []}}
        for name, value in (("workshop.launch.state_root", self.engine.store.root), ("workshop.launch.make_source", self.source), ("workshop.launch.repo_of", ("repo", "9")), ("workshop.launch.PullRequestSource.details", details), ("workshop.launch.PullRequestSource.guard", ""), ("workshop.launch.ReplySource.guard", ""), ("workshop.launch.ReplySource.conversation", said), ("workshop.tick.no_room", False)):
            patch = mock.patch(name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        self.engine.source_for = launch.source_for(self.cfg)
        self.delivery = self.to_verify()
        self.delivery.pr = URL
        self.engine.save(self.delivery)

    def reviewed(self, text):
        """A second AI review that ended on this report, and the tick after it."""
        review = launch.begin_independent(self.engine, self.cfg, self.delivery)
        (self.engine.store.files(review) / "second-ai-review.md").write_text(text, encoding="utf-8")
        self.tools.statuses[review.step_agent] = "idle"
        self.assertEqual(self.engine.advance(review).landed, "reviewed")
        start_reviews(self.engine, self.cfg)
        return self.reply()

    def reply(self, **changed):
        run = self.engine.store.load("repo", "reply-9")
        for name, value in changed.items():
            setattr(run, name, value)
        if changed:
            self.engine.save(run)
        return run

    def brief(self):
        return (self.engine.store.files(self.reply()) / "work-item.md").read_text(encoding="utf-8")

    def assert_has_each_finding(self):
        brief = self.brief()
        for words in ("THE PR BODY", "(second AI review: a claim to check)", "### F1 blocking: the total is wrong", "`total.py:12`", "### F2 note: a name could be clearer", "`names.py:3`"):
            self.assertEqual(brief.count(words), 1, words)

    def test_the_brief_has_each_finding_of_the_review_with_its_id_and_kind(self):
        self.reviewed(MIXED)
        self.assert_has_each_finding()
        self.assertEqual([e["findings"] for e in self.engine.store.history() if e["type"] == "independent_reply"], [["F1"]])

    def test_a_stopped_run_sent_back_to_its_reply_step_keeps_them(self):
        self.reviewed(MIXED)
        run = self.reply(stands="stop", reason="Stopped.", step=2, phase="")
        (self.engine.store.files(run) / "work-item.md").unlink()
        self.engine.retry(run, to="reply")
        self.assert_has_each_finding()

    def test_a_restart_of_workshop_before_the_brief_is_written_keeps_them(self):
        self.reviewed(MIXED)
        run = self.reply(worktree="", phase="")
        (self.engine.store.files(run) / "work-item.md").unlink()
        self.engine = self.fresh_engine()
        self.engine.source_for = launch.source_for(self.cfg)
        self.engine.advance(self.reply())
        self.assert_has_each_finding()

    def test_a_dropped_run_started_again_keeps_them(self):
        self.reviewed(MIXED)
        self.engine.drop(self.reply(stands="stop", reason="Stopped."))
        launch.begin_reply(self.engine, self.cfg, URL)
        self.assert_has_each_finding()

    def test_a_run_that_ended_with_nothing_sent_and_started_again_keeps_them(self):
        self.reviewed(MIXED)
        self.reply(stands="finished")
        launch.begin_reply(self.engine, self.cfg, URL)
        self.assert_has_each_finding()

    def test_a_run_started_after_the_last_was_sent_has_none_of_them(self):
        self.reviewed(MIXED)
        self.reply(stands="finished", replied=True)
        launch.begin_reply(self.engine, self.cfg, URL)
        self.assertIn("THE PR BODY", self.brief())
        self.assertNotIn("second AI review", self.brief())
        self.assertNotIn("total.py", self.brief())

    def test_a_second_review_brings_its_own_and_none_from_the_first(self):
        self.reviewed(MIXED)
        self.reply(stands="finished", replied=True)
        self.reviewed(LATER)
        self.assertIn("`dates.py:7`", self.brief())
        for old in ("total.py", "names.py"):
            self.assertNotIn(old, self.brief())

    def test_a_reply_no_review_started_has_no_findings(self):
        launch.begin_reply(self.engine, self.cfg, URL)
        self.assertEqual(self.brief(), "# reply-9: T\n\nTHE PR BODY\n")


class TurnEnd(unittest.TestCase):
    def test_only_a_reply_of_an_agent_given_the_folder_ends_the_turn(self):
        config, state, work, files = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()), Path("/w/t"), Path(tempfile.mkdtemp())
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(config), "XDG_STATE_HOME": str(state), "WORKSHOP_OUTER_STATE_ROOT": ""}):
            sessions, records = transcripts.transcripts(work), state / "workshop" / "agent-settings" / "sessions"
            sessions.mkdir(parents=True)
            records.mkdir(parents=True)
            for name, role, added, minute in (("reviewer", "run", [str(files)], 1), ("talk", "talk", [str(files)], 5), ("yours", "", [str(files)], 7), ("builder", "run", [], 9)):
                note = {"type": "attachment", "attachment": {"type": "environment", "snapshot": {"additionalWorkingDirectories": added}}}
                reply = {"type": "assistant", "timestamp": f"2026-01-01T00:0{minute}:00Z", "message": {}}
                (sessions / f"{name}.jsonl").write_text(f"{json.dumps(note)}\n{json.dumps(reply)}\n", encoding="utf-8")
                if role:
                    (records / f"{name}.guard").write_text(json.dumps({"role": role}), encoding="utf-8")
            since = transcripts.when({"timestamp": "2026-01-01T00:00:00Z"})
            self.assertEqual(Tools().turn_end(work, files, since), since + 60)
            self.assertEqual(Tools().turn_end(work, files, since + 120), 0)  # no reply of its own since then


class Offer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / MERGES).write_text(f"{URL}\n", encoding="utf-8")
        (self.folder / MERGE_HEADS).write_text(json.dumps({URL: "1111111aaa"}), encoding="utf-8")
        self.engine = merging_engine(mark="[ai] ")
        self.engine.store.files.return_value = self.folder
        self.engine.store.all.return_value = []
        self.engine.tools.pr_state.return_value = {"state": "OPEN", "isDraft": False, "reviewDecision": "APPROVED", "baseRefName": "main"}
        self.engine.tools.open_threads.return_value = 0
        self.run_ = mock.Mock(key="rev-9", independent=True)

    def go(self, head):
        self.engine.tools.checks.side_effect = lambda url: (head, [])
        with mock.patch("workshop.merging.repo_of", return_value=("r", "9")):
            return merge_listed(self.engine, {"repos": {"r": {"path": "."}}}, self.run_)

    def test_the_commit_it_read_is_approved_and_merged_on_the_go(self):
        said = self.go("1111111aaa")
        self.engine.tools.merge.assert_called_once_with(URL, False, "1111111aaa")
        self.assertIn(f"Approved and merged: {URL}", said)

    def test_a_moved_head_ends_the_offer_with_a_message_and_merges_nothing(self):
        said = self.go("2222222bbb")
        self.engine.tools.approve.assert_not_called()
        self.engine.tools.merge.assert_not_called()
        self.engine.ask_again.assert_not_called()
        self.assertIn("Not merged", said)
        self.engine.answer.assert_called_once()
        self.assertFalse((self.folder / MERGES).exists())


class Settings(unittest.TestCase):
    def test_a_cell_takes_a_true_or_false_and_the_error_names_the_cell(self):
        profiles.check("S-low", {"second_ai_review": False})
        with self.assertRaisesRegex(PipelineError, "profiles.M-low: second_ai_review is true or false"):
            profiles.check("M-low", {"second_ai_review": "yes"})

    def test_it_is_on_for_every_cell_but_the_smallest_and_safest(self):
        shipped = profiles.shipped()
        self.assertEqual(sorted(cell for cell, found in shipped.items() if not found.get("second_ai_review")), ["S-low"])

    def test_a_cell_a_repo_replaces_takes_it_too(self):
        repo = {"profiles": {"M-low": {"second_ai_review": True}}}
        self.assertTrue(profiles.cell_of(repo, "M", "low")[1]["second_ai_review"])

    def test_the_review_pipeline_builds_and_its_prompt_is_found(self):
        from workshop.pipeline import load

        self.assertEqual([s["id"] for s in load("second-ai-review")["steps"]], ["second-ai-review"])
        self.assertIn("{run}/work-item.md", prompt_text("second-ai-review.md"))


class Sources(unittest.TestCase):
    def test_the_reviewer_reads_the_delivery_work_item(self):
        work_item = WorkItem("DE-1", "Title", "Body")
        self.assertIs(IndependentSource(Path("."), lambda: work_item).get("rev-9"), work_item)

    def test_a_reply_brief_marks_the_finding_as_a_claim_to_check(self):
        source = ReplySource(Path("."), found="### F1 blocking: x")
        with mock.patch.object(ReplySource, "details", return_value={"title": "T", "body": "B", "url": URL}), mock.patch.object(ReplySource, "conversation", return_value={"reviews": {"nodes": []}, "comments": {"nodes": []}, "reviewThreads": {"nodes": []}}):
            work_item = source.get("reply-9")
        self.assertIn("(second AI review: a claim to check)", work_item.body)
        self.assertIn("### F1 blocking: x", work_item.body)

    def test_a_finding_is_never_taken_for_what_people_said(self):
        comment = {"author": {"login": "sam", "__typename": "User"}, "body": "where is the check?"}
        source = ReplySource(Path("."), found="### F1 blocking: x")
        with mock.patch.object(ReplySource, "details", return_value={"title": "T", "body": "B", "url": URL}), mock.patch.object(ReplySource, "trusted", return_value=True), mock.patch.object(ReplySource, "conversation", return_value={"reviews": {"nodes": []}, "comments": {"nodes": [comment]}, "reviewThreads": {"nodes": []}}):
            body = source.get("reply-9").body
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "work-item.md").write_text(f"# reply-9: T\n\n{body}\n", encoding="utf-8")
            (heard,) = learn._rounds(Path(folder), mock.Mock(replying=True, reviewing=False), [])
        self.assertIn("where is the check?", heard.text)
        self.assertNotIn("F1", heard.text)


if __name__ == "__main__":
    unittest.main()
