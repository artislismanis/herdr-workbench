"""The `Breaks:` line, the test and the work item of a `pre-existing` finding, on a real repo and tracker: features/pre_existing.md."""

import isolation  # noqa: F401
import json
import os
import random
import subprocess
import unittest
from unittest import mock

import test_follow_ups_acceptance as filing
from test_pre_existing import finding, pipeline
from workshop import followups
from workshop.engine_base import CHECKED
from workshop.features import note, pre_existing
from workshop.pipeline import load
from workshop.proof import cannot_run, disputed, from_another
from workshop.review import findings
from workshop.shell import ToolError
from workshop.sources import Item
from workshop.store import Run
from workshop.tools import Tools

TEST, PATH = "tests/test_old.py::test_rows", "tests/test_old.py"
COPY = "def test_rows(): assert rows() == 3\n"
LOST = "E  AssertionError: 2 rows, not 3"
SAME = "SAME | both lose a row"
REAL = ("proof_snapshot", "with_files", "lay_tree", "file_at", "in_the_way", "kept_edits", "fork_point", "blamed", "read_file", "changes", "discard", "head")


def proven(breaks="none", id="F1", path=PATH, test=TEST, **more):
    return finding(id=id, body=f"The export drops a row.\n\nBreaks: {breaks}\nTest: {test}\nFiles: {path}", **more)


class Old(filing.FollowUps):
    """A run on a real checkout, with a stand-in for the agent, the model and the test command."""

    STEPS = ("build", "qa", "ai-review", "security", "pr-text")
    COMMANDS = {"test": "pytest $TEST"}

    def setUp(self):
        super().setUp()
        self.tools.replies[:] = []
        self.work = self.tools.work
        self.work.mkdir()
        real = Tools()
        for name in REAL:
            setattr(self.tools, name, getattr(real, name))
        self.git("init", "-q", "-b", "main")
        (self.work / "a.py").write_text("a\nb\nc\n", encoding="utf-8")
        (self.work / "gone.py").write_text("old\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        (self.work / "a.py").write_text("a\nB\nc\n", encoding="utf-8")
        (self.work / "gone.py").unlink()
        self.git("commit", "-qam", "change")
        (self.work / "new.py").write_text("not committed\n", encoding="utf-8")
        self.change = self.files()

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], cwd=self.work, check=True, capture_output=True, text=True).stdout

    def files(self):
        return {str(p.relative_to(self.work)): p.read_text(encoding="utf-8") for p in self.work.rglob("*") if p.is_file() and ".git" not in p.parts}, self.git("status", "--porcelain")

    def start(self, step="ai-review", **commands):
        """To the turn of this reviewer."""
        blank = Run(repo=self.NAME, key="old-bug", repo_path=str(self.repo), base="main", pipeline={"steps": []})
        self.run_ = self.engine.start(self.NAME, "old-bug", self.repo, "main", pipeline(*self.STEPS), self.engine.source_for(blank), commands=commands or self.COMMANDS)
        self.folder = self.engine.store.files(self.run_)
        self.turn("done")
        if step == "security":
            self.turn("## Findings\n\nVERDICT: PASS\n")
        self.assertEqual(self.run_.current["id"], step)
        return self

    def turn(self, text):
        """The agent of this step ends its turn with this report."""
        (self.folder / f"{self.run_.current['id']}.md").write_text(text, encoding="utf-8")
        self.tools.statuses[self.run_.step_agent] = "idle"
        self.run_ = self.engine.advance(self.run_)
        return self

    def copy(self, id="F1", path=PATH, text=COPY):
        """The test as the reviewer writes it."""
        side = "security/" * (self.run_.current["id"] == "security")
        at = self.folder / "finding-tests" / f"{side}{id}" / path
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(text, encoding="utf-8")

    def review(self, *found, verdict="PASS"):
        return self.turn(f"## Findings\n\n{''.join(found)}VERDICT: {verdict}\n")

    def raised(self, *found, **more):
        self.copy()
        return self.review(*(found or [proven(**more)]))

    def ran(self, code, log=LOST):
        """The test now running ends like this."""
        self.assertTrue(self.run_.phase.startswith("proof-"), self.run_.phase)
        (self.folder / f"{self.run_.phase}.log").write_text(log, encoding="utf-8")
        (self.folder / f"{self.run_.phase}.exit").write_text(f"{code}\n", encoding="utf-8")
        self.run_ = self.engine.advance(self.run_)
        return self

    def both(self, *replies, base=LOST, head=LOST):
        self.tools.replies[:] = [json.dumps(r) if isinstance(r, dict) else r for r in replies or (SAME, self.drafts_of())]
        return self.ran(1, base).ran(1, head)

    def drafts_of(self, key="F1", **more):
        return {"drafts": [filing.draft(key, "Keep the last row", size="M", risk="high", **more)]}

    def kind(self, step="ai-review"):
        return findings((self.folder / f"{step}.md").read_text(encoding="utf-8"))[0]["kind"]

    def said(self, step="ai-review"):
        return (self.folder / f"{step}.md").read_text(encoding="utf-8")

    def by(self):
        """Which list each `blamed` event has the ids in."""
        return [{name: ids for name, ids in event.items() if name in ("old", "touched", "unchecked", *pre_existing.BY) and ids} for event in self.engine.store.history() if event["type"] == "blamed"]

    def held(self):
        return sorted((self.inbox / "held").glob("*.md"))

    def reasons(self):
        return [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]

    def sent(self, words):
        return next(text for _, text in reversed(self.tools.prompts) if words in text)


class Asked(Old):
    def test_each_prompt_asks_for_the_line_and_a_test_only_with_a_command(self):
        for name in ("ai-review.md", "ai-re-review.md", "ai-review-light.md", "ai-re-review-light.md", "security.md", "security-re-review.md"):
            text = (filing.PLUGIN / "workshop" / "prompts" / name).read_text(encoding="utf-8")
            with self.subTest(name):
                self.assertIn(pre_existing.ASKED, text)
                self.assertIn("{tests}", text)
                self.assertEqual("### F2 pre-existing: Security: one line" in text, name.startswith("ai-"))
        for commands, asks in (({"test": "pytest $TEST"}, True), ({"lint": "make"}, False)):
            for step, kinds, folder in (("ai-review", "`blocking` or `pre-existing`", ""), ("security", "`pre-existing`", "security/")):
                with self.subTest(step, commands=commands):
                    self.setUp()
                    sent = self.start(step, **commands).tools.prompts[-1][1]
                    self.assertIn(pre_existing.ASKED, sent)
                    self.assertEqual((f"Where a test can show a {kinds} finding" in sent, f"/finding-tests/{folder}<id>/<path>" in sent), (asks, asks))


class Lines(Old):
    def test_the_line_blocks_unless_it_is_there_once_and_says_none(self):
        for body, blocks in (
            ("Breaks: none", False),
            ("- **Breaks:** None.", False),
            ("* `Breaks: NONE`", False),
            ("Breaks: the second done line", True),
            ("Breaks: none of the done lines but the last", True),
            ("Breaks:", True),
            ("No line.", True),
            ("Breaks: none\nBreaks: none", True),
            ("```\nBreaks: none\n```", True),
        ):
            with self.subTest(body):
                self.assertEqual(bool(pre_existing._breaks(f"### F1 pre-existing: x\n\n{body}\n")), blocks)

    def test_one_that_names_something_blocks_with_no_run_and_hands_on_its_test(self):
        self.start().raised(breaks="the export keeps each row")
        self.assertEqual((self.kind(), self.by(), self.tools.commands), ("blocking", [{"by_line": ["F1"]}], []))
        self.assertIn("its `Breaks:` line says the export keeps each row", self.sent("F1: Workshop turned this"))
        self.assertIn("F1", json.loads((self.folder / "finding-tests.json").read_text(encoding="utf-8")) if self.raised(breaks="the export keeps each row") else {})

    def test_a_finding_with_no_line_blocks_without_a_test_command_too(self):
        self.start(lint="make").review(finding(body="At a.py:3."))
        self.assertEqual((self.kind(), self.by()), ("blocking", [{"by_line": ["F1"]}]))

    def test_a_report_from_a_prompt_that_never_asked_gets_the_check_of_the_lines(self):
        self.start()
        sent = self.folder / "prompt-ai-review-1.md"
        sent.write_text(sent.read_text(encoding="utf-8").replace(pre_existing.ASKED, ""), encoding="utf-8")
        self.raised(finding(body="At a.py:3."))
        self.assertEqual((self.kind(), self.by(), self.tools.commands), ("pre-existing", [{"old": ["F1"]}], []))


class Tests(Old):
    def test_a_test_that_passes_at_the_base_alone_blocks(self):
        self.start().raised()
        self.assertEqual((self.run_.phase, self.tools.envs[-1]["TEST"]), ("proof-old-base-F1", TEST))
        self.assertEqual((self.work / "a.py").read_text(), "a\nb\nc\n")  # as where the branch began
        self.assertEqual((self.work / PATH).read_text(), COPY)
        self.ran(0, "1 passed")
        self.assertEqual((self.run_.phase, (self.work / "a.py").read_text()), ("proof-old-head-F1", "a\nB\nc\n"))
        self.ran(1)
        self.assertEqual((self.kind(), self.by(), self.files(), self.held()), ("blocking", [{"by_test": ["F1"]}], self.change, []))
        self.raised()  # the reviewer writes its report again
        self.assertEqual((self.run_.current["id"], self.kind(), len(self.tools.commands)), ("security", "blocking", 2))
        self.review()
        self.assertEqual(self.run_.current["id"], "build")
        self.assertIn(f"make `TEST={TEST}` pass", self.sent("The review wrote a test"))

    def test_a_fault_on_both_sides_gets_a_work_item_though_its_line_changed(self):
        self.start().raised(place="(a.py:2) ")
        self.both()
        self.assertEqual((self.run_.current["id"], self.kind(), self.by(), self.files()), ("security", "pre-existing", [{"by_test": ["F1"]}], self.change))
        (work_item,) = self.held()
        text = work_item.read_text(encoding="utf-8")
        for part in ("Keep the last row", "[ai] Taken over from", "An old fault", "The export drops a row.", "a.py:2", COPY, f"- The test `{TEST}` passes", "Size: M", "Risk: high"):
            self.assertIn(part, text)
        self.assertNotIn("Breaks:", text)
        self.assertIn(f"Workshop has `{work_item.stem}` for this", self.said())

    def test_the_lines_decide_where_the_test_shows_nothing(self):
        for name, act, place, want in (
            ("can't run at the base", lambda: self.ran(2, "ImportError: cannot import name 'rows'"), 3, "old"),
            ("times out at the base", lambda: self.ran("timeout", ""), 2, "touched"),
            ("passes on the branch", lambda: self.ran(1).ran(0, "1 passed"), 3, "old"),
            ("another reason", lambda: self.both("DIFFERENT | one is a typo"), 2, "touched"),
            ("no clear reply", lambda: self.both("Hm."), 3, "old"),
        ):
            with self.subTest(name):
                self.setUp()
                self.start().raised(place=f"(a.py:{place}) ")
                act()
                self.assertEqual((self.by(), self.held(), self.files()), ([{want: ["F1"]}], [], self.change))

    def test_a_time_out_on_the_branch_after_a_pass_at_the_base_blocks(self):
        self.start().raised()
        self.ran(0).ran("timeout", "")
        self.assertEqual(self.kind(), "blocking")

    def test_a_test_file_that_is_missing_outside_or_there_already_is_not_run(self):
        for path, copied in ((PATH, False), ("../out.py", True), ("gone.py", True), ("new.py", True), ("a.py", True)):
            with self.subTest(path, copied=copied):
                self.setUp()
                self.start()
                if copied:
                    self.copy(path=path)
                self.review(proven(path=path))
                self.assertEqual((self.tools.commands, self.by(), self.files()), ([], [{"old": ["F1"]}], self.change))
                self.assertIn("Workshop didn't run its test, as ", self.said())

    def test_the_time_a_test_takes_is_not_the_agents(self):
        self.start().raised()
        self.assertGreater(self.engine._proof_limit(self.run_, {}), 0)
        self.assertEqual(self.tools.limits[-1][0], self.engine._proof_limit(self.run_, pre_existing._proof_step(self.run_)))
        before, self.run_.deadline_from = self.now, self.now - 50
        self.now += 700
        self.ran(0)
        self.assertGreaterEqual(self.run_.deadline_from, before + 650 if self.run_.phase == "prompted" else 0)

    def test_two_findings_named_f1_each_run_their_own_test(self):
        self.start().raised(breaks="a done line")
        self.raised(breaks="a done line")
        self.assertEqual(self.run_.current["id"], "security")
        self.copy(text="def test_rows(): assert other()\n")
        self.review(proven())
        self.assertIn("other()", (self.work / PATH).read_text())
        self.ran(0).ran(1)
        self.review(proven())
        held = json.loads((self.folder / "finding-tests.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(held), ["F1", "security:F1"])
        sent = self.sent("The review wrote a test")
        self.assertIn("- F1: put", sent)
        self.assertIn("- F1 from security: put", sent)
        self.turn("done")
        self.assertEqual((self.run_.current["id"], self.run_.phase), ("qa", "proof-red-F1"))
        self.ran(1)
        self.assertEqual(self.run_.phase, "proof-green-F1")
        self.ran(0)
        self.assertEqual(self.run_.phase, "proof-red-security-F1")
        self.assertIn("other()", (self.work / PATH).read_text())
        self.ran(1).ran(1)
        self.assertEqual(self.run_.current["id"], "build")
        self.assertIn("F1 from security", (self.folder / "finding-tests.md").read_text(encoding="utf-8"))
        self.assertEqual(self.files(), self.change)
        self.engine._forget_tests(self.run_, self.run_.pipeline["steps"][3])
        self.assertEqual(list(self.engine._held_tests(self.run_)), ["F1"])
        self.assertTrue((self.folder / "finding-tests/F1" / PATH).exists())

    def test_what_a_test_writes_goes_and_the_other_side_still_runs(self):
        self.start().raised()
        (self.work / "left.txt").write_text("x\n", encoding="utf-8")
        self.ran(1)
        self.assertEqual((self.run_.stands, self.run_.phase, (self.work / "left.txt").exists()), ("working", "proof-old-head-F1", False))
        (self.work / "a.py").write_text("over\n", encoding="utf-8")  # the same file on both sides of this run
        self.ran(0, "1 passed")
        self.assertEqual((self.run_.stands, self.files(), self.by()), ("working", self.change, [{"old": ["F1"]}]))
        self.assertEqual([e["step"] for e in self.engine.store.history() if e["type"] == "discarded"], ["ai-review"] * 2)

    def test_what_a_test_wrote_goes_at_a_stop_too(self):
        def noted():
            with mock.patch.object(self.engine.store, "find", return_value=self.run_):
                note.note(self.engine, ["note", "repo/old-bug", "Look again", "--stop"])

        def late():
            self.now += 100_000
            self.engine.advance(self.run_)

        for name, stop in (("note", noted), ("drop", lambda: self.engine._drop(self.run_, "not now", True)), ("time limit", late)):
            with self.subTest(name):
                self.setUp()
                self.start().raised()
                (self.work / "left.txt").write_text("x\n", encoding="utf-8")
                stop()
                self.assertFalse((self.work / "left.txt").exists())
                if name != "time limit":  # after that one the run goes on
                    self.assertEqual(self.files(), self.change)

    def test_a_pass_or_a_drop_after_a_failed_restore_leaves_a_persons_file(self):
        for name, act in (("override", lambda: self.engine.accept(self.run_)), ("drop", lambda: self.engine._drop(self.run_, "not now", True))):
            with self.subTest(name):
                self.setUp()
                self.start().raised()
                with mock.patch.object(self.tools, "lay_tree", side_effect=ToolError("disk full")):
                    self.ran(1)
                self.assertEqual((self.run_.stands, self.run_.proof_laid), ("stop", True))
                (self.work / "mine.txt").write_text("a person's work\n", encoding="utf-8")
                act()
                self.assertEqual((self.run_.proof_laid, (self.work / "a.py").read_text(), (self.work / "mine.txt").exists()), (False, "a\nB\nc\n", True))

    def test_a_new_file_in_a_checkout_that_is_not_workshops_stays_and_stops_the_run(self):
        self.start().raised()
        (self.work / "left.txt").write_text("x\n", encoding="utf-8")
        with mock.patch.object(self.engine, "_owned", return_value=False):
            self.ran(1)
        self.assertEqual((self.run_.stands, (self.work / "left.txt").exists()), ("stop", True))
        self.assertIn("The proof's old-base-F1 run changed files", self.run_.reason)

    def test_a_new_file_from_the_time_of_the_review_stops_no_run_of_its_test(self):
        """In a checkout workshop did not make the file stays, and in its own it goes before the first run."""
        for owned in (True, False):
            for staged in (True, False):
                with self.subTest(owned=owned, staged=staged):
                    self.setUp()
                    self.start()
                    (self.work / "late.txt").write_text("late\n", encoding="utf-8")
                    if staged:
                        self.git("add", "late.txt")
                    want = self.change if owned else self.files()
                    with mock.patch.object(self.engine, "_owned", return_value=owned):
                        self.raised()
                        self.assertEqual((self.run_.phase, (self.work / "a.py").read_text()), ("proof-old-base-F1", "a\nb\nc\n"))
                        self.ran(0)
                        self.assertEqual((self.run_.phase, (self.work / "a.py").read_text()), ("proof-old-head-F1", "a\nB\nc\n"))
                        self.ran(1)
                        self.assertEqual((self.kind(), self.by(), self.files()), ("blocking", [{"by_test": ["F1"]}], want))
                        self.raised()  # the reviewer writes its report again
                    self.assertEqual((self.run_.stands, self.run_.reason), ("working", "") if owned else ("stop", "ai-review is read-only but changed files."))

    def test_an_edit_or_a_commit_by_the_review_keeps_its_test_from_running(self):
        def edit():
            (self.work / "a.py").write_text("A\nB\nc\n", encoding="utf-8")  # not the line of the finding

        def commit():
            self.git("commit", "-q", "--allow-empty", "-m", "by the review")

        for name, act in (("edit", edit), ("commit", commit)):
            with self.subTest(name):
                self.setUp()
                self.start()
                act()
                with mock.patch.object(self.engine, "_owned", return_value=False):
                    self.raised()
                self.assertEqual((self.tools.commands, self.run_.stands, self.run_.reason), ([], "stop", "ai-review is read-only but changed files."))

    def test_a_test_that_commits_stops_the_run_before_the_branch_side(self):
        self.start().raised()
        with mock.patch.object(self.tools, "head", return_value="another"):
            self.ran(1)
        self.assertEqual((self.run_.stands, self.run_.reason), ("stop", "ai-review is read-only but changed files."))
        self.assertEqual((self.files(), len(self.tools.commands)), (self.change, 1))

    def test_a_reply_run_goes_by_where_the_branch_left_its_base(self):
        self.start()
        self.git("update-ref", "refs/remotes/origin/their-branch", "HEAD")
        (self.work / "a.py").write_text("a\nB\nC\n", encoding="utf-8")
        self.git("commit", "-qam", "rework")
        self.change = self.files()
        (self.inbox / "reply-1.md").write_text("# A reply\n\nx\n", encoding="utf-8")
        source = self.engine.source_for(self.run_)
        with mock.patch.object(self.engine, "source_for", return_value=source):
            self.run_ = self.engine.start(self.NAME, "reply-1", self.repo, "main", load("reply", self.repo, self.NAME), source, commands=self.COMMANDS, pr="https://github.com/acme/repo/pull/1", replying=True)
            self.folder = self.engine.store.files(self.run_)
            self.run_.step, self.run_.phase = self.run_.index_of("ai-review"), ""
            self.run_ = self.engine.advance(self.run_)
            (self.work / "late.txt").write_text("late\n", encoding="utf-8")  # such as one of the person's, as the checkout is theirs
            self.change = self.files()
            self.raised()
            self.assertEqual((self.run_.phase, (self.work / "a.py").read_text()), ("proof-old-base-F1", "a\nb\nc\n"))  # not the PR branch on origin
            self.ran(0)
            self.assertEqual((self.run_.phase, (self.work / "a.py").read_text()), ("proof-old-head-F1", "a\nB\nC\n"))
            self.ran(1)
        self.assertEqual((self.kind(), self.by(), self.files()), ("blocking", [{"by_test": ["F1"]}], self.change))

    def test_an_open_finding_keeps_its_test_whatever_the_other_review_says(self):
        self.start("security").raised()
        self.both("DIFFERENT | one is a typo")
        copy = self.folder / "finding-tests/security/F1" / PATH
        self.assertTrue(copy.exists())  # `security` passed, and still has the finding
        ai, security = self.run_.pipeline["steps"][2:4]
        self.engine._hand_on_tests(self.run_, ai, "PASS")
        self.engine._forget_tests(self.run_, ai)
        self.assertTrue(copy.exists())
        (self.folder / "security.md").write_text("## Findings\n\nVERDICT: PASS\n", encoding="utf-8")
        self.engine._hand_on_tests(self.run_, security, "PASS")
        self.assertFalse((self.folder / "finding-tests").exists())

    def test_a_dispute_waives_the_test_of_the_review_it_names(self):
        steps = pipeline(*self.STEPS)["steps"]
        for bullet, want in (
            ("- F1: no", "F1"),
            ("- F1 from ai-review: no", "F1"),
            ("- F1 from security: no", "security:F1"),
            ("- **F1** from `security`: no", "security:F1"),
            ("- `F1` from **security**: no", "security:F1"),
            ("- **F1 from security**: no", "security:F1"),
            ("- F1, from security: no", "security:F1"),
        ):
            with self.subTest(bullet):
                self.assertEqual(disputed(f"## Disputed\n\n{bullet}\n", steps), {want})
                self.assertEqual(bool(from_another(steps, "ai-review").match(bullet)), want != "F1")

    def test_a_note_while_a_test_runs_stops_it_and_starts_the_review_again(self):
        self.start().raised()
        asked = len(self.tools.prompts)
        with mock.patch.object(self.engine.store, "find", return_value=self.run_):
            note.note(self.engine, ["note", "repo/old-bug", "Look again"])
        self.assertEqual((self.tools.stopped, self.files(), self.held()), ([4242], self.change, []))
        self.run_ = self.engine.advance(self.engine.store.load(self.NAME, "old-bug"))
        self.assertEqual((self.run_.current["id"], self.run_.phase, len(self.tools.prompts)), ("ai-review", "prompted", asked + 1))

    def test_a_failure_that_shows_the_code_is_not_there_cant_run(self):
        for output in ("ModuleNotFoundError: No module named 'x'", "E   AttributeError: module 'a' has no attribute 'rows'", "NameError: name 'rows' is not defined", "ERROR collecting tests/test_old.py"):
            self.assertTrue(cannot_run("1", output), output)
        for output in (LOST, "AttributeError: 'NoneType' object has no attribute 'rows'", "ValueError: import failed"):
            self.assertFalse(cannot_run("1", output), output)

    def test_more_forms_of_code_that_is_not_there(self):
        for output in (
            "AttributeError: <class 'a.Rows'> does not have the attribute 'last'",
            "    ReferenceError: rows is not defined",
            "  TypeError [Error]: a.rows is not a function",
            "TypeError: a.Rows is not a constructor",
            "E       TypeError: rows() takes 0 positional arguments but 1 was given",
            "TypeError: rows() takes from 0 to 1 positional arguments but 2 were given",
            "TypeError: Rows() takes no arguments",
            "TypeError: rows() missing 1 required positional argument: 'last'",
        ):
            self.assertTrue(cannot_run("1", output), output)
        for output in (
            "AttributeError: None does not have the attribute 'rows'",
            "ReferenceError: Cannot access 'rows' before initialization",
            "  TypeError [Error]: Cannot read properties of undefined (reading 'rows')",
            "TypeError: unsupported operand type(s) for +: 'int' and 'str'",
            "E  AssertionError: the log says TypeError: rows() takes no arguments",
        ):
            self.assertFalse(cannot_run("1", output), output)


class Public(Old):
    VISIBILITY = "PUBLIC"

    def test_a_security_fault_blocks_first_and_no_other_does(self):
        for step, summary, want in (("security", "A hole", "blocking"), ("ai-review", "Security: a hole", "blocking"), ("ai-review", "Unconfirmed: security: a hole", "blocking"), ("ai-review", "Securityless", "pre-existing")):
            with self.subTest(step, summary=summary):
                self.setUp()
                self.start(step).review(finding(summary=summary))
                self.assertEqual((self.kind(step), self.tools.commands, self.held()), (want, [], []))
                self.assertEqual(self.by(), [{"by_public": ["F1"]} if want == "blocking" else {"old": ["F1"]}])

    def test_one_with_a_test_is_not_run_or_filed_and_hands_the_test_on(self):
        self.start("security").raised().raised()
        self.assertEqual((self.tools.commands, self.held(), self.by()), ([], [], [{"by_public": ["F1"]}]))
        self.assertIn("security:F1", self.engine._held_tests(self.run_))

    def test_a_fixed_one_leaves_no_line_in_the_handover(self):
        self.start("security", lint="make").review(finding(summary="A hole")).review(finding(summary="A hole"))
        self.assertEqual(self.run_.current["id"], "build")
        self.turn("done")
        while self.run_.current["id"] != "pr-text":
            self.turn("## Findings\n\n## Addressed\n\n- F1 fixed: it checks the path\n\nVERDICT: PASS\n")
        self.assertNotIn("A hole", self.engine.handover(self.run_))

    def test_a_repo_that_wont_say_counts_as_public(self):
        with mock.patch("workshop.followups.public", side_effect=ToolError("HTTP 502")):
            self.start("security").review(finding())
        self.assertEqual(self.kind("security"), "blocking")

    def test_nothing_private_is_filed(self):
        for said in (filing.TOKEN, filing.HOME_PATH, filing.EMAIL):
            with self.subTest(said):
                self.setUp()
                self.start()
                self.copy(text=f"{COPY}# {said}\n")
                self.review(proven())
                self.both()
                self.assertEqual((self.kind(), self.held()), ("blocking", []))
                self.assertIn("holds", self.reasons()[-1])
                self.assertNotIn(said, self.reasons()[-1])

    def pr_line(self, duplicate=""):
        """The line of the PR text, once the test fails on both sides."""
        self.start().raised()
        self.both(SAME, self.drafts_of(duplicate=duplicate))
        self.assertEqual(self.kind(), "pre-existing")
        (line,) = pre_existing.lines(self.engine, self.run_).values()
        return line

    def test_the_title_of_a_linked_work_item_from_another_tracker_stays_out_of_the_pr(self):
        for title in ("Rows go missing for Acme Bank", f"Rows {filing.TOKEN}", f"Rows {filing.EMAIL}"):
            with self.subTest(title):
                self.setUp()
                (self.inbox / "other.md").write_text(f"# {title}\n\nx\n", encoding="utf-8")
                self.assertEqual(self.pr_line("other"), f"- `other`: {pre_existing.UNTITLED}")
                from workshop.features import protected_edit

                self.assertNotIn(title, protected_edit.with_files(self.engine, self.run_, "## What\n\nx\n"))

    def test_the_title_workshop_drafted_is_in_the_pr(self):
        self.assertTrue(self.pr_line().endswith(": Keep the last row"))

    def test_no_security_fault_stays_pre_existing(self):
        rng = random.Random(1255)
        run, step = Run(repo="r", key="1", repo_path=".", base="main", worktree=str(self.work), pipeline={"steps": []}), {"id": "ai-review"}
        with mock.patch("workshop.followups.public", side_effect=[rng.choice([True, KeyError("visibility"), ToolError("no")]) for _ in range(100)]):
            for case in range(100):
                summary = "".join(rng.choice([str.upper, str.lower])(c) for c in "security") + rng.choice([": x", " x", ": "])
                asks, body = rng.random() < 0.5, rng.choice(["Breaks: none", "Breaks: x", "At a.py:3.", f"Breaks: none\nTest: {TEST}\nFiles: {PATH}"])
                with self.subTest(case=case), mock.patch.object(pre_existing, "asked", return_value=asks):
                    text, _ = pre_existing.checked(self.engine, run, step, f"## Findings\n\n{finding(rng.choice(['', '(a.py:1) ']), summary=summary, body=body)}VERDICT: PASS\n", [])
                    self.assertEqual(findings(text)[0]["kind"], "blocking")


class Private(Old):
    def test_a_security_fault_is_treated_as_any_other(self):
        self.start("security").raised()
        self.both(SAME, self.drafts_of("security:F1"))
        self.assertEqual((self.kind("security"), self.by(), len(self.held())), ("pre-existing", [{"by_test": ["F1"]}], 1))
        self.assertIn(f"- security F1 pre-existing, in `{self.held()[0].stem}`: An old fault", self.engine._security_handover(self.run_))


class WorkItems(Old):
    def filed(self, duplicate=""):
        self.start().raised()
        return self.both(SAME, self.drafts_of(duplicate=duplicate))

    def test_an_open_work_item_is_linked_and_never_the_runs_own(self):
        (self.inbox / "other.md").write_text("# Rows go missing\n\nx\n", encoding="utf-8")
        self.filed("other")
        self.assertEqual((self.held(), self.kind()), ([], "pre-existing"))
        self.assertEqual(list(pre_existing.lines(self.engine, self.run_).values()), ["- `other`: Rows go missing"])  # a private repo
        self.assertIn("Workshop has `other` for this", self.said())
        self.assertNotIn("follow_up_filed", [e["type"] for e in self.engine.store.history()])
        self.setUp()
        self.filed("old-bug")
        self.assertEqual(len(self.held()), 1)

    def test_a_work_item_another_run_has_claimed_is_linked_and_its_log_is_no_work_item(self):
        (self.inbox / "claimed").mkdir()
        (self.inbox / "claimed" / "other.md").write_text("# Rows go missing\n\nx\n", encoding="utf-8")
        (self.inbox / "claimed" / "other.log.md").write_text("Draft PR ready\n", encoding="utf-8")
        self.filed("other")
        self.assertEqual((self.held(), self.kind()), ([], "pre-existing"))
        self.assertEqual(list(pre_existing.lines(self.engine, self.run_).values()), ["- `other`: Rows go missing"])
        self.assertIn("<open_work_items>\n- other: Rows go missing\n</open_work_items>", self.tools.asked[-1]["prompt"])

    def test_a_claimed_item_of_a_script_is_linked_until_it_is_closed(self):
        script = self.root / "feed.sh"
        script.write_text("""#!/bin/sh
cd "$(dirname "$0")"
[ "$1" = claim ] && touch claimed
[ "$1" = list ] && if [ -f claimed ]; then echo '[]'; else echo '[{"id": "err-42", "title": "Rows go missing", "body": "x"}]'; fi
exit 0
""", encoding="utf-8")
        script.chmod(0o755)
        self.table = {"path": str(self.repo), "sources": [{"provider": "command", "command": [str(script)], "trusted": True}, {"provider": "markdown", "intents": str(self.inbox)}]}
        run = Run(repo=self.NAME, key="md:old-bug", repo_path=str(self.repo), base="main", worktree=str(self.work), pipeline=pipeline(*self.STEPS))
        self.engine.store.save(run)
        source = self.engine.source_for(run)
        source.claim("cmd:err-42")

        def file(id):
            self.tools.replies[:] = [json.dumps(self.drafts_of(id, duplicate="cmd:err-42"))]
            return followups.file_old(self.engine, run, {"id": "ai-review"}, {"id": id, "summary": f"An old fault {id}"}, "a.py:3", "It drops a row.", TEST, {PATH: COPY})

        self.assertEqual((file("F1")["work_item"], self.held()), ("cmd:err-42", []))
        self.assertIn("- cmd:err-42: Rows go missing\n", self.tools.asked[-1]["prompt"])
        source.move("cmd:err-42", "merged")
        self.assertEqual((file("F2")["work_item"], len(self.held())), ("md:keep-the-last-row", 1))
        self.assertNotIn("err-42", self.tools.asked[-1]["prompt"])

    def test_no_work_item_means_it_blocks_after_one_try(self):
        for name, patch in (("refused", mock.patch("workshop.sources.MarkdownSource.hand_on_new", side_effect=ToolError("HTTP 403"))), ("unread", mock.patch("workshop.followups.failures", return_value=[ToolError("HTTP 502")])), ("no draft", None)):
            with self.subTest(name):
                self.setUp()
                self.start().raised()
                with patch or mock.patch.object(followups, "judged", return_value=[]):
                    self.both()
                    self.assertEqual((self.run_.stands, self.run_.current["id"], self.kind(), self.by()), ("working", "ai-review", "blocking", [{"by_test": ["F1"]}]))
                    self.assertIn("no work item", self.reasons()[-1])
                    asked = len(self.tools.asked)
                    self.raised()
                self.assertEqual((self.run_.current["id"], self.kind(), len(self.tools.asked) - asked), ("security", "blocking", 0))

    def test_a_run_on_a_pr_files_from_the_one_delivery_behind_it(self):
        self.start()
        self.run_.pr = "https://github.com/acme/repo/pull/1"
        self.engine.save(self.run_)
        reply = Run(repo=self.NAME, key="pr-1", repo_path=str(self.repo), base="main", branch="mine", pr=self.run_.pr, worktree=str(self.work), replying=True, pipeline={"steps": []})
        self.engine.store.save(reply)
        filed = lambda run: followups.file_old(self.engine, run, {"id": "ai-review"}, {"id": "F1", "summary": "An old fault"}, "a.py:3", "It drops a row.", TEST, {PATH: COPY})  # noqa: E731
        self.tools.replies[:] = [json.dumps(self.drafts_of())]
        self.assertEqual(filed(reply)["work_item"], self.held()[0].stem)
        self.assertIn("Taken over from old-bug", self.held()[0].read_text(encoding="utf-8"))
        reply.pr = "https://github.com/acme/repo/pull/2"
        with self.assertRaisesRegex(ToolError, "no single delivery run"):
            filed(reply)

    def test_a_drop_while_a_test_runs_puts_the_files_back_and_files_nothing(self):
        self.start().raised()
        self.engine._drop(self.run_, "not now", True)
        self.assertEqual((self.files(), self.tools.stopped, self.held()), (self.change, [4242], []))

    def test_a_note_workshop_wrote_under_a_finding_is_left_out_of_what_is_read(self):
        """The judge had a line of its own in it, `a.py:2`, which the branch changed."""
        self.start().raised(finding(body=f"It drops the row at a.py:3.\n\nBreaks: none\nTest: {TEST}\nFiles: {PATH}"))
        self.both("DIFFERENT | one stops at a.py:2")
        self.assertEqual((self.kind(), self.by()), ("pre-existing", [{"old": ["F1"]}]))
        self.assertIn("one stops at a.py:2", self.said())
        saved = json.loads((self.folder / CHECKED).read_text(encoding="utf-8"))
        with mock.patch.object(pre_existing, "asked", return_value=True):
            after, new = pre_existing.checked(self.engine, self.run_, self.run_.pipeline["steps"][2], self.said(), saved)
        self.assertEqual((findings(after)[0]["kind"], new), ("pre-existing", []))

    def test_a_later_round_keeps_the_work_item_and_the_line_still_wins(self):
        self.filed()
        for breaks, want in (("none", "pre-existing"), ("a done line", "blocking")):
            with self.subTest(breaks):
                text = f"## Findings\n\n{proven(breaks)}VERDICT: PASS\n"
                runs = len(self.tools.commands)
                self.assertFalse(pre_existing.begins(self.engine, self.run_, self.run_.pipeline["steps"][2]))
                with mock.patch.object(pre_existing, "asked", return_value=True):
                    after, _ = pre_existing.checked(self.engine, self.run_, self.run_.pipeline["steps"][2], text, [])
                self.assertEqual((findings(after)[0]["kind"], len(self.tools.commands), len(self.held())), (want, runs, 1))

    def test_the_pr_text_and_the_drafts_know_the_work_item(self):
        self.filed()
        (work_item,) = self.held()
        want = f"## Old faults\n\n- `{work_item.stem}`: Keep the last row"
        body = pre_existing.with_lines("## What\n\nx\n", pre_existing.lines(self.engine, self.run_))
        self.assertIn(want, body)
        self.assertEqual(pre_existing.with_lines(body, pre_existing.lines(self.engine, self.run_)), body)
        from workshop.features import protected_edit

        self.assertIn(want, protected_edit.with_files(self.engine, self.run_, "## What\n\nx\n"))
        self.run_.pr, self.tools.pr = "https://github.com/acme/repo/pull/1", {"body": "## What\n\nx\n"}
        protected_edit.list_files(self.engine, self.run_)
        self.assertIn(want, self.tools.pr_bodies[-1][1])
        entry = {"F1": self.finding("F1", "pre-existing", "An old fault"), "F2": self.finding("F2", "pre-existing", "Another")}
        (self.folder / "findings.json").write_text(json.dumps(entry), encoding="utf-8")
        self.assertEqual(list(followups.due(self.engine, self.run_, {})), ["F2"])
        self.assertIn(f"ai-review F1 pre-existing, in `{work_item.stem}`: An old fault", pre_existing.handover(self.engine, self.run_, []))

    def test_no_word_in_the_line_closes_the_work_item(self):
        rng = random.Random(1255)
        for _ in range(200):
            title = " ".join(rng.choice(["Fixes", "closes:", "RESOLVED", "fix", "#12", "acme/repo#3", "https://github.com/acme/repo/issues/4", "the", "rows"]) for _ in range(6))
            with mock.patch.object(followups, "old_faults", return_value=[{"link": "#99", "title": title}]):
                (line,) = pre_existing.lines(self.engine, None).values()
            self.assertNotRegex(line, r"(?i)\b(close[sd]?|fix(e[sd])?|resolve[sd]?):?\s+(#|\S+#|https:\S+/issues/)\d", title)

    def test_filing_twice_files_at_most_one(self):
        rng, step, one = random.Random(1255), {"id": "ai-review"}, {"id": "F1", "summary": "An old fault"}
        from workshop.sources import MarkdownSource

        real = MarkdownSource.hand_on_new
        for case in range(12):
            self.setUp()
            self.start()
            when = [rng.choice(["before", "after", "refused", "fine"]) for _ in range(rng.randint(1, 4))]

            def killed(source, *args, **more):
                now = when.pop(0) if when else "fine"
                if now == "refused":
                    raise ToolError("HTTP 500")
                if now == "before":
                    raise KeyboardInterrupt
                key = real(source, *args, **more)
                if now == "after":
                    raise KeyboardInterrupt
                return key

            with self.subTest(case=case, when=list(when)), mock.patch.object(MarkdownSource, "hand_on_new", killed):
                for _ in range(6):
                    self.tools.replies[:] = [json.dumps(self.drafts_of())]
                    try:
                        entry = followups.file_old(self.engine, self.run_, step, one, "a.py:3", "It drops a row.", TEST, {PATH: COPY})
                    except (KeyboardInterrupt, ToolError):
                        continue
                    break
                (work_item,) = self.held()
                self.assertEqual((entry["work_item"], [d["work_item"] for d in followups.old_faults(self.engine, self.run_)]), (work_item.stem, [work_item.stem]))


class OnGitHub(Old):
    VISIBILITY = "PUBLIC"

    def setUp(self):
        super().setUp()
        self.table = {"source": "github", "path": str(self.repo), "label": "ai"}

    def test_the_issue_has_its_labels_and_never_the_one_that_queues_it(self):
        run = Run(repo=self.NAME, key="7", repo_path=str(self.repo), base="main", worktree=str(self.work), pipeline=pipeline(*self.STEPS))
        self.engine.store.save(run)
        self.tools.replies[:] = [json.dumps(self.drafts_of())]
        with mock.patch("workshop.sources.GitHubSource.labels", return_value=["ai", "size-l", "risk-low"]):
            entry = followups.file_old(self.engine, run, {"id": "ai-review"}, {"id": "F1", "summary": "An old fault"}, "a.py:3", "It drops a row.", TEST, {PATH: COPY})
        self.assertEqual((entry["link"], entry["title"]), ("#99", "Keep the last row"))
        (made,) = [call for call in self.gh_calls() if call[:2] == ["issue", "create"]]
        labels = [made[at + 1] for at, word in enumerate(made) if word == "--label"]
        self.assertEqual(labels, ["size-m", "risk-high", "bug"])
        self.assertTrue(any(word.startswith("[ai] Taken over from #7") for word in made), made)

    def test_the_title_of_a_linked_issue_is_kept(self):
        run = Run(repo=self.NAME, key="7", repo_path=str(self.repo), base="main", worktree=str(self.work), pipeline=pipeline(*self.STEPS))
        self.engine.store.save(run)
        self.tools.replies[:] = [json.dumps(self.drafts_of(duplicate="12"))]
        with mock.patch.object(followups, "_backlog", return_value=[Item("12", "Rows go missing", [], False)]):
            entry = followups.file_old(self.engine, run, {"id": "ai-review"}, {"id": "F1", "summary": "An old fault"}, "a.py:3", "It drops a row.", TEST, {PATH: COPY})
        self.assertEqual((entry["link"], entry["title"]), ("#12", "Rows go missing"))

    def test_a_claimed_issue_past_the_newest_200_is_linked(self):
        run = Run(repo=self.NAME, key="7", repo_path=str(self.repo), base="main", worktree=str(self.work), pipeline=pipeline(*self.STEPS))
        self.engine.store.save(run)
        self.tools.replies[:] = [json.dumps(self.drafts_of(duplicate="12"))]
        issue = lambda n, *labels: {"number": n, "title": f"T{n}", "html_url": f"u/{n}", "labels": [{"name": name} for name in labels]}  # noqa: E731
        pages = [[issue(n) for n in range(500, 400, -1)], [issue(n) for n in range(400, 300, -1)], [issue(12, "ai-claimed"), issue(7, "ai-claimed")]]
        with mock.patch("workshop.etags.read", side_effect=pages):
            entry = followups.file_old(self.engine, run, {"id": "ai-review"}, {"id": "F1", "summary": "An old fault"}, "a.py:3", "It drops a row.", TEST, {PATH: COPY})
        self.assertEqual((entry["link"], entry["title"]), ("#12", "T12"))
        self.assertIn("- 12: T12\n", self.tools.asked[-1]["prompt"])
        self.assertNotIn("- 7: T7\n", self.tools.asked[-1]["prompt"])
        self.assertNotIn(["issue", "create"], [call[:2] for call in self.gh_calls()])


class Always(Old):
    def test_the_files_go_back_and_no_shown_fault_goes_without_a_work_item(self):
        rng = random.Random(1255)
        for case in range(14):
            self.setUp()
            self.start(rng.choice(["ai-review", "security"]))
            step, asked = self.run_.current["id"], len(self.tools.prompts)
            head = self.git("rev-parse", "HEAD")
            key = "security:F1" if step == "security" else "F1"
            self.tools.replies[:] = [rng.choice([SAME, "DIFFERENT | no"]), rng.choice([json.dumps(self.drafts_of(key)), "nothing", ToolError("down")])]
            owned, want = rng.random() < 0.5, self.change
            patched = mock.patch.object(type(self.engine), "_owned", return_value=owned)
            patched.start()
            self.addCleanup(patched.stop)
            if rng.random() < 0.5:  # a file from the time of the review
                (self.work / "late.txt").write_text("late\n", encoding="utf-8")
                want = want if owned else self.files()
            self.raised(place=f"(a.py:{rng.randint(1, 3)}) ")
            self.assertTrue(self.run_.phase.startswith("proof-old-base-"), (case, self.run_.phase))
            results, did = [], []
            with self.subTest(case=case, step=step, did=did, results=results):
                while self.run_.phase.startswith("proof-"):
                    self.assertEqual((len(self.tools.prompts), self.git("rev-parse", "HEAD")), (asked, head))  # nobody works on the swapped files
                    did.append(rng.choice(["end", "end", "end", "restart", "stop", "dead"]))
                    if did[-1] == "restart":
                        self.engine = type(self.engine)(self.tools, self.engine.store, self.engine.source_for, filing.Throttle(), lambda: self.now)
                        self.run_ = self.engine.advance(self.engine.store.load(self.NAME, "old-bug"))
                    elif did[-1] == "stop":
                        self.engine._restore_proof(self.run_)
                        self.run_.phase = ""
                    elif did[-1] == "dead":
                        self.tools.dead = {4242} if isinstance(self.tools.dead, set) else [4242]
                        self.now += 100_000
                        self.run_ = self.engine.advance(self.run_)
                        results.append("timeout")
                    else:
                        results.append(rng.choice(["0", "1", "1", "1"]))
                        self.ran(results[-1])
                self.assertEqual(self.files(), want)
                if results == ["1", "1"] and did[-1] == "end":
                    work_item = followups.old_faults(self.engine, self.run_)
                    self.assertTrue(self.kind(step) == "blocking" or work_item or self.by()[0].keys() <= {"old", "touched", "unchecked"})
                    self.assertEqual("by_test" in self.by()[0] and self.kind(step) == "pre-existing", bool(work_item))


if __name__ == "__main__":
    unittest.main()
