"""A finding keeps the kind `pre-existing` only where git blame agrees: features/pre_existing.md."""

import isolation  # noqa: F401
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_follow_ups_acceptance as filing  # noqa: E402
from fakes import Case  # noqa: E402
from workshop import scoring  # noqa: E402
from workshop.features import pre_existing  # noqa: E402
from workshop.pipeline import expand, validate  # noqa: E402
from workshop.review import finding_blocks, findings  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import Tools  # noqa: E402

TRIAL = {"prompt": "ai-review-light.md", "again": "ai-re-review-light.md", "share": 50}


def finding(place="(a.py:3) ", kind="pre-existing", id="F1", body="It waits.\n\nBreaks: none", summary="An old fault"):
    return f"### {id} {place}{kind}: {summary}\n\n{body}\n\n"


def report(*found, verdict="PASS"):
    return f"## Findings\n\n{''.join(found)}VERDICT: {verdict}\n"


def pipeline(*steps):
    return validate(expand({"steps": list(steps), "step": {"ai-review": {"model": "opus", "trial": TRIAL}} if "ai-review" in steps else {}}, "mine"))


class Runs(Case):
    writes_notes = True

    def setUp(self):
        super().setUp()
        none = str(self.root / "none")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": none, "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        private = mock.patch("workshop.followups.public", return_value=False)
        for one in (env, private):
            one.start()
            self.addCleanup(one.stop)

    def at(self, step="ai-review", arm="main"):
        self.engine.store.note("repo", "prep-DE-1", "rated", risk="low", by="you", suggested="")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline("implement", step, "pr-text"), self.source)
        with mock.patch.object(scoring.RNG, "random", return_value={"trial": 0.1, "main": 0.9}[arm]):
            return self.finish_agent(run, run.step_agent, "implement")

    def review(self, run, *found, verdict="PASS"):
        return self.finish_agent(run, run.step_agent, run.current["id"], report(*found, verdict=verdict))

    def written(self, step="ai-review"):
        return (self.kept() / f"{step}.md").read_text(encoding="utf-8")

    def looks(self):
        return [(e["step"], e["old"], e["touched"], e["unchecked"]) for e in self.engine.store.history() if e["type"] == "blamed"]

    def test_a_touched_line_goes_back_though_the_reviewer_repeats_its_report(self):
        for step, notes in (("ai-review", "`{}/notes.json`"), ("security", "`{}/security-notes.json`")):
            with self.subTest(step):
                self.setUp()
                self.tools.blames = {"a.py": [3]}
                run = self.review(self.at(step), finding())
                self.assertEqual((run.current["id"], self.tools.blamed_since), (step, "abc123"))
                told = self.tools.prompts[-1][1]
                for words in ("F1: Workshop turned this", "`a.py:3`", notes.format(self.engine.store.files(run)), "the verdict is `VERDICT: CHANGES_NEEDED`"):
                    self.assertIn(words, told)
                run = self.review(run, finding())
                self.assertEqual((run.current["id"], findings(self.written(step))[0]["kind"]), ("implement", "blocking"))
                self.assertIn("as the branch changed `a.py:3`.", finding_blocks(self.written(step))["F1"])
                self.assertTrue(self.written(step).endswith("VERDICT: CHANGES_NEEDED\n"))
                self.assertEqual(self.looks(), [(step, [], ["F1"], [])])
                self.assertEqual(len(self.tools.asked), 1)  # the usual check of a new blocking finding

    def test_a_reviewer_that_puts_its_report_right_goes_back_too(self):
        self.tools.blames = {"a.py": [3]}
        run = self.review(self.at(), finding())
        self.assertEqual(self.review(run, finding(kind="blocking"), verdict="CHANGES_NEEDED").current["id"], "implement")

    def test_the_check_of_blocking_findings_can_still_drop_one(self):
        self.tools.blames, self.tools.replies = {"a.py": [3]}, ["F1 | DROP | b.py:9 guards it"]
        run = self.review(self.at(), finding())
        self.assertEqual((run.current["id"], findings(self.written())), ("pr-text", []))

    def test_a_light_review_keeps_it_blocking_without_the_three_lines(self):
        self.tools.blames = {"a.py": [3]}
        run = self.at(arm="trial")
        self.assertEqual(run.arms["ai-review"]["arm"], "trial")
        run = self.review(run, finding(), finding("", "blocking", "F2", summary="No reason"))
        self.assertEqual([f["kind"] for f in findings(self.written())], ["blocking", "note"])
        run = self.review(run, finding())
        self.assertEqual((run.current["id"], findings(self.written())[0]["kind"]), ("implement", "blocking"))

    def test_an_old_line_keeps_the_label_and_passes(self):
        self.tools.blames = {"a.py": [4]}
        text = report(finding())
        run = self.review(self.at(), finding())
        self.assertEqual((run.current["id"], self.looks()), ("pr-text", [("ai-review", ["F1"], [], [])]))
        self.assertTrue(self.written().endswith(text))
        self.assertNotIn("could not check", self.engine.handover(run))

    def test_lines_workshop_cannot_check_keep_the_label_and_the_handover_says_so(self):
        broke = ToolError("git blame ran past 10 seconds")
        for name, blames, place, failed in (("no line", {}, "", []), ("no such line", {"a.py": None}, "(a.py:3) ", []), ("odd form", {}, "(a.py:3 to the end) ", []), ("failed", {"a.py": broke}, "(a.py:3) ", [f"pre-existing finding: {broke}"])):
            with self.subTest(name):
                self.setUp()
                self.tools.blames = blames
                run = self.review(self.at(), finding(place))
                self.assertEqual((run.current["id"], self.looks()), ("pr-text", [("ai-review", [], [], ["F1"])]))
                self.assertIn("- ai-review F1 pre-existing, but workshop could not check its lines: An old fault", self.engine.handover(run))
                self.assertEqual([e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"], failed)
                (entry,) = json.loads((self.kept() / "findings.json").read_text()).values()
                self.assertEqual((entry["kind"], entry["outcome"]), ("pre-existing", "open"))  # what a draft is made from

    def test_a_tick_killed_before_the_turn_is_sent_still_sends_it_back(self):
        self.tools.blames = {"a.py": [3]}
        run = self.at()
        with mock.patch.object(type(self.engine), "_new_turn", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.review(run, finding())
        left = self.written()
        self.engine = self.fresh_engine()
        run = self.engine.advance(self.engine.store.load("repo", "DE-1"))
        self.assertEqual((run.current["id"], self.written(), len(self.looks())), ("ai-review", left, 1))
        self.assertIn("F1: Workshop turned this", self.tools.prompts[-1][1])
        self.tools.statuses[run.step_agent] = "idle"
        self.assertEqual(self.engine.advance(run).current["id"], "implement")

    def test_a_later_round_looks_again(self):
        run = self.review(self.at(), finding(), finding("", "blocking", "F2", summary="New"), verdict="CHANGES_NEEDED")
        self.assertEqual((run.current["id"], len(self.tools.asked)), ("implement", 1))
        self.tools.blames = {"a.py": [3]}
        run = self.finish_agent(run, run.step_agent, "implement")
        run = self.review(run, finding())
        self.assertEqual((self.looks(), len(self.tools.asked)), ([("ai-review", ["F1"], [], []), ("ai-review", [], ["F1"], [])], 2))
        self.assertEqual(self.review(run, finding()).current["id"], "implement")

    def test_no_other_kind_or_verdict_changes(self):
        self.tools.blames = {"a.py": [3]}
        run = self.review(self.at(), finding(kind="note"))
        self.assertEqual((run.current["id"], self.looks()), ("pr-text", []))
        self.setUp()
        self.tools.blames = {"a.py": [3]}
        run = self.at()
        for _ in range(2):  # its own mismatch: told once, then its verdict stands
            self.assertEqual(run.current["id"], "ai-review")
            run = self.review(run, finding(kind="blocking"))
        self.assertEqual((run.current["id"], self.looks()), ("pr-text", []))

    def test_a_fix_on_an_open_pr_is_judged_from_the_branch_on_origin(self):
        run = Run(repo="repo", key="pr-1", repo_path=str(self.root), base="main", branch="mine", worktree=str(self.root), pipeline={"steps": []})
        with mock.patch.object(Run, "on_a_pr", True):
            self.assertEqual(self.engine._judged_from(run), "origin/mine")


class Places(unittest.TestCase):
    def test_the_heading_goes_first_and_else_each_place_in_the_text(self):
        for location, body, want in (
            ("a.py:3", "See b.py:4.", ["a.py:3"]),
            ("a.py:3-9, my dir/b.py:4 and c.py:5", "", ["a.py:3-9", "my dir/b.py:4", "c.py:5"]),
            ("", "See a.py:3-9, `my dir/b.py:4` and c.py:5, 7.", ["a.py:3-9", "my dir/b.py:4", "c.py:5", "c.py:7"]),
            ("a.py:3, 5-6 and `b.py:4`, 9", "", ["a.py:3", "a.py:5-6", "b.py:4", "b.py:9"]),
            ("a.py:3, :7 and `:9`", "", ["a.py:3", "a.py:7", "a.py:9"]),
            ("a.py:3 to :9", "", ["a.py:3-9"]),
            ("", "See `a.py:3` and `:7`. It runs (`:9`), and line 12 too.", ["a.py:3", "a.py:7", "a.py:9", "a.py:12"]),
            ("", "See `a.py:3` to `:9`, `b.py:4` to `b.py:6` and lines 7 to 8.", ["a.py:3-9", "b.py:4-6", "b.py:7-8"]),
            ("", "See `a.py:3, 7 and 9`, a.py:4, 5 and `b.py:6`.", ["a.py:3", "a.py:7", "a.py:9", "a.py:4", "a.py:5", "b.py:6"]),
            ("", "`a.py:3` reads `b.json`. The call is at `:7`.", ["a.py:3", "a.py:7"]),
            ("", "`a.py:3` is fine. In `b.py`, `:7` and `:9` break.", ["a.py:3", "b.py:7", "b.py:9"]),
            ("", "No place, at http://localhost:80, `x[:3]` or 2, 3 calls.", []),
        ):
            with self.subTest(location=location, body=body):
                self.assertEqual(pre_existing.places({"location": location}, body), want)

    def test_a_number_that_can_be_a_count_comes_as_no_place(self):
        for body, want in (
            ("At a.py:7, 2 callers read it.", ["a.py:7", None]),
            ("At a.py:7, 2-3 callers read it.", ["a.py:7", None]),
            ("At a.py:7, 8 and 9 callers read it.", ["a.py:7", None]),
            ("At a.py:7 to 9.", ["a.py:7", None]),
            ("At `a.py:7`. It stops at line 4 of 9.", ["a.py:7", None]),
            ("At a.py:7, 2.5 seconds in.", ["a.py:7"]),
        ):
            with self.subTest(body):
                self.assertEqual([place if pre_existing.PLACE.fullmatch(place) else None for place in pre_existing.places({"location": ""}, body)], want)

    def test_a_number_left_over_comes_as_no_place_however_it_is_joined(self):
        rng = random.Random(697)
        joins = [" as well as ", " & ", " or ", "/", "..", "+", "\u2014", " \u2192 ", "#L", " then the ", "\n", ".\n\nThe other is ", " (and ", " **", " _", "="]
        for _ in range(300):
            place, join, tail = rng.choice(["a.py:3", "`a.py:3`", "`a.py` line 3", "lines 3-4 in a.py:3"]), rng.choice(joins) + rng.choice(["", " ", "`"]), rng.choice(["9", "9th", "9-12", "L9"])
            with self.subTest(place + join + tail):
                named = pre_existing.places({"location": ""}, f"See {place}{join}{tail} there.")
                self.assertIn("a.py:3", named)
                self.assertIsNone(pre_existing.PLACE.fullmatch(named[-1]))

    def test_a_number_in_a_name_and_a_decimal_are_no_lines(self):
        self.assertEqual(pre_existing.places({"location": ""}, "### F1 pre-existing: x\n\nAt `a.py:7` in sha256, `86be40c1` and test_9_x, after 2.5 seconds or 30ms."), ["a.py:7"])

    def test_a_changed_line_that_was_read_blocks_beside_a_number_left_over(self):
        engine = SimpleNamespace(tools=SimpleNamespace(blamed=lambda work, since, path, first, last: [7]), _judged_from=lambda run: "base")
        text, (seen,) = pre_existing.checked(engine, SimpleNamespace(worktree=".", reviewing=False), {}, report(finding("", body="At a.py:7 it waits 30 seconds.")), [])
        self.assertEqual((findings(text)[0]["kind"], seen["lines"]), ("blocking", "touched"))

    def test_a_long_report_is_read_in_one_pass(self):
        for text in ("a" * 50000, "a." * 50000, "`a:" * 20000, "a.py:" + "3, " * 20000 + "x", "line 3 of " * 5000, "a.py:3 " + "9 " * 50000, "a.py:3 " + "_" * 50000, "a.py:3 " + "1." * 50000, "a.py:3, 2 and " * 5000):
            with self.subTest(text[:10]):
                code = f"import sys; sys.path[:0] = {sys.path[:2]!r}; from workshop.features import pre_existing; pre_existing.places({{'location': ''}}, sys.stdin.read())"
                subprocess.run([sys.executable, "-c", code], input=text, text=True, check=True, timeout=20)


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name) / "wt"
        self.work.mkdir()
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], cwd=self.work, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, name, *lines):
        (self.work / name).parent.mkdir(exist_ok=True)
        (self.work / name).write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "boundary", "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def blamed(self, path, first=1, last=4):
        return Tools().blamed(self.work, self.base, path, first, last)


class Blame(Repo):
    def setUp(self):
        super().setUp()
        self.write("a.py", *"abcd")
        self.write("my dir/b c.py", *"abcd")
        self.write(".gitignore", "ignored.py")
        self.base = self.commit()

    def test_a_committed_an_uncommitted_and_a_renamed_change(self):
        self.assertEqual(self.blamed("a.py"), [])
        self.write("a.py", *"aBcd")
        self.commit()
        self.assertEqual(self.blamed("a.py"), [2])
        self.write("a.py", *"aBcD")
        self.assertEqual((self.blamed("a.py"), self.blamed("a.py", 1, 1), self.blamed("a.py", 3, 4)), ([2, 4], [], [4]))
        self.git("mv", "a.py", "z.py")
        self.assertEqual(self.blamed("z.py"), [2, 4])
        self.commit()
        self.assertEqual(self.blamed("z.py"), [2, 4])
        self.write("my dir/b c.py", *"abCd")
        self.assertEqual(self.blamed("my dir/b c.py"), [3])

    def test_each_line_of_a_new_file_is_touched(self):
        self.write("new[1].py", *"ab")
        self.assertEqual(self.blamed("new[1].py", 1, 2), [1, 2])
        self.git("add", "-A")
        self.assertEqual(self.blamed("new[1].py", 1, 2), [1, 2])
        self.commit()
        self.assertEqual(self.blamed("new[1].py", 1, 2), [1, 2])

    def test_a_place_the_worktree_does_not_hold_gives_no_answer(self):
        self.write("../out.py", *"abcd")
        (self.work / "link.py").symlink_to(self.work.parent / "out.py")
        (self.work / "loop.py").symlink_to("loop.py")
        self.write("empty.py")
        for path, first, last in (("../out.py", 1, 1), (str(self.work.parent / "out.py"), 1, 1), ("link.py", 1, 1), ("loop.py", 1, 1), ("gone.py", 1, 1), ("my dir", 1, 1), ("empty.py", 1, 1), ("a.py", 5, 5), ("a.py", 3, 5), ("a.py", 0, 1), ("a.py", 3, 2)):
            with self.subTest(path=path, first=first, last=last):
                self.assertIsNone(self.blamed(path, first, last))
        self.write("ignored.py", *"ab")
        with self.assertRaises(ToolError):
            self.blamed("ignored.py", 1, 1)

    def test_the_end_of_a_path_names_the_one_file_it_fits(self):
        self.write("pkg/x[1].py", *"ab")
        self.assertEqual((self.blamed("x[1].py", 1, 2), self.blamed("b c.py")), ([1, 2], []))
        self.write("other/x[1].py", *"ab")
        self.assertIsNone(self.blamed("x[1].py", 1, 2))
        self.assertIsNone(self.blamed("../b c.py"))

    def test_a_blame_that_runs_too_long_is_stopped(self):
        with mock.patch("workshop.tools.pack.SECONDS", 0), self.assertRaisesRegex(ToolError, "ran past 0 seconds"):
            self.blamed("a.py")

    def test_a_commit_cannot_forge_a_line_of_the_answer(self):
        self.write("a.py", *"aBcd")
        for author, subject in (("t", "fix\rboundary\rx"), ("x\rboundary\ry", "fix")):
            with self.subTest(author=author, subject=subject):
                self.git("reset", "-q", "--soft", self.base)
                self.git("add", "-A")
                self.git("commit", "-qm", subject, "--author", f"{author} <a@example.test>")
                self.assertIn("\rboundary\r", subprocess.run(["git", "log", "-1", "--format=%an%s"], cwd=self.work, check=True, capture_output=True).stdout.decode())
                self.assertEqual(self.blamed("a.py"), [2])

    def test_a_branch_cannot_hide_a_commit_from_blame(self):
        self.write("a.py", *"aBcd")
        self.write("skip", self.commit())
        self.git("config", "blame.ignoreRevsFile", "skip")
        self.assertEqual(self.blamed("a.py"), [2])


class Always(Repo):
    def look(self, blamed, text, saved):
        engine = SimpleNamespace(tools=SimpleNamespace(blamed=blamed), _judged_from=lambda run: self.base)
        return pre_existing.checked(engine, SimpleNamespace(worktree=str(self.work), reviewing=False), {}, text, saved)

    def test_a_finding_on_old_lines_alone_never_blocks(self):
        rng = random.Random(697)
        for case in range(25):
            lines = [(f"old {case} {n}", True) for n in range(rng.randint(3, 12))]
            name = f"f{case}.py"
            self.write(name, *(line for line, _ in lines))
            self.base = self.commit()
            for edit in range(rng.randint(0, 5)):
                at, new = rng.randrange(len(lines)), (f"new {case} {edit}", False)
                lines[at : at + rng.choice([0, 1])] = [new] if len(lines) < 3 or rng.random() < 0.7 else []
                self.write(name, *(line for line, _ in lines))
                if rng.random() < 0.5:
                    self.commit()
            found, want = [], []
            for n in range(8):
                first = rng.randint(1, len(lines))
                last = rng.randint(first, min(first + 2, len(lines)))
                place, count = f"{name}:{first}-{last}", rng.randint(1, len(lines))
                body = rng.choice([f"See `{place}`.", f"See `{name}:{first}` to `:{last}`.", f"See `{name}:{first}`, `:{first}-{last}`.", f"At {place}, {count} callers read it."])
                found.append(finding(f"({place}) ", id=f"F{n + 1}") if rng.random() < 0.3 else finding("", id=f"F{n + 1}", body=body))
                want.append("pre-existing" if all(old for _, old in lines[first - 1 : last]) else "blocking")
            text, _ = self.look(Tools().blamed, report(*found), [])
            with self.subTest(case=case):
                self.assertEqual([f["kind"] for f in findings(text)], want)

    def test_an_old_line_beside_a_number_in_doubt_is_not_checked(self):
        self.write("a.py", *"abcdefgh")
        self.base = self.commit()
        _, (seen,) = self.look(Tools().blamed, report(finding("", body="At a.py:7, 2 callers read it.")), [])
        self.assertEqual(seen["lines"], "unchecked")

    def test_a_second_check_changes_neither_the_report_nor_the_log(self):
        rng, self.base = random.Random(697), "base"
        for case in range(300):
            blames = {f"{name}.py": rng.choice([[], [3], [2, 5], None, ToolError("blame failed")]) for name in "abc"}

            def blamed(work, since, path, first, last):
                changed = blames[path]
                if isinstance(changed, Exception):
                    raise changed
                return None if changed is None else [n for n in changed if first <= n <= last]

            some = lambda: f"{rng.choice('abc')}.py:{rng.randint(1, 3)}{rng.choice(['', '-5'])}"  # noqa: E731
            text = report(*(finding(rng.choice(["", f"({some()}) ", f"({some()}, {some()}) "]), rng.choice(["pre-existing", "pre-existing", "note", "blocking", "needs you"]), f"F{n}", rng.choice(["Nothing.", f"At {some()}.", f"At `{some()}` and {some()}."])) for n in range(1, rng.randint(2, 6))))
            once, new = self.look(blamed, text, [])
            with self.subTest(case=case):
                self.assertEqual(self.look(blamed, once, new), (once, []))
                self.assertEqual(self.look(blamed, text, new), (once, []))  # the reviewer wrote its report again
                self.assertEqual([f["kind"] for f in findings(once) if f["kind"] not in ("pre-existing", "blocking")], [f["kind"] for f in findings(text) if f["kind"] not in ("pre-existing", "blocking")])


class Filed(filing.FollowUps):
    """From the review to the ticket, on a real repo."""

    def test_a_review_that_ended_before_this_check_still_gets_its_draft(self):
        self.drafted()
        self.assertEqual([e for e in self.engine.store.history() if e["type"] == "blamed"], [])
        self.assertIn("security:F1", [d["finding"] for d in self.waiting()])

    def test_an_old_fault_becomes_a_held_ticket_once_the_run_merges(self):
        work = self.tools.work
        work.mkdir()
        git = lambda *args: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], cwd=work, check=True, capture_output=True)  # noqa: E731
        git("init", "-q", "-b", "main")
        (work / "a.py").write_text("a\nb\nc\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-qm", "base")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        (work / "a.py").write_text("a\nb\nc\nd\n", encoding="utf-8")
        self.engine.store.write("follow-ups.json", {"since": "2000-01-01T00:00:00Z"})
        run = self.engine.start(self.NAME, "old-bug", self.repo, "main", pipeline("implement", "ai-review", "pr-text"), self.engine.source_for(Run(repo=self.NAME, key="old-bug", repo_path=str(self.repo), base="main", pipeline={"steps": []})))
        for step, text in (("implement", "done"), ("ai-review", report(finding()))):
            (self.engine.store.files(run) / f"{step}.md").write_text(text, encoding="utf-8")
            self.tools.statuses[run.step_agent] = "idle"
            with mock.patch.object(self.engine, "_judged_from", return_value="HEAD"):
                run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "pr-text")
        self.assertEqual([(e["old"], e["touched"]) for e in self.engine.store.history() if e["type"] == "blamed"], [(["F1"], [])])
        run.status, run.landed, run.merged_by = "done", "merged", "someone"
        self.engine.store.save(run)
        self.engine.store.event(run, "merged", by="someone", approved=True)
        self.tick({"drafts": [filing.draft("F1", "Fix the old fault")]})
        self.assertEqual([d["finding"] for d in self.waiting("old-bug")], ["F1"])
        ready = self.ready()
        code, _, err = self.cli("follow-ups", "file", "1")
        self.assertEqual((code, self.ready()), (0, ready), err)
        (held,) = (self.inbox / "held").glob("*.md")
        self.assertIn("Fix the old fault", held.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
