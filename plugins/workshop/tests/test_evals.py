import isolation  # noqa: F401
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))

import check  # noqa: E402
import compare  # noqa: E402
import render  # noqa: E402
import score  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.store import Store  # noqa: E402

from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402

EVALS = Path(__file__).resolve().parents[1] / "evals"
CASES = EVALS / "ai-review"


class Rendered(unittest.TestCase):
    def test_it_is_the_prompt_the_engine_writes_for_a_steps_first_round(self):
        for name in ("ai-review", "tasks", "implement"):
            with self.subTest(step=name):
                root = Path(tempfile.mkdtemp())
                engine = Engine(FakeTools(root), Store(root / "state"), lambda run: FakeSource(), FakeThrottle(), clock=lambda: 1000.0)
                pipeline = load("ticket")
                at = next(i for i, step in enumerate(pipeline["steps"]) if step["id"] == name)
                run = engine.start("r", "7", root, "main", pipeline, FakeSource(), at=at)
                files = engine.store.files(run)
                written = (files / f"prompt-{name}-1.md").read_text(encoding="utf-8")
                ours = render.render(name, Path("/case/run"), "base123", run.branch)
                self.assertEqual(ours, written.replace(str(files), "/case/run").replace("abc123", "base123"))
                self.assertIsNone(re.search(r"\{[a-z]+\}", ours))

    def test_your_own_prompt_and_workflow_choices_stay_out(self):
        mine = Path(tempfile.mkdtemp())
        (mine / "prompts").mkdir()
        (mine / "prompts" / "ai-review.md").write_text("My own review.\n")
        (mine / "workflow.md").write_text("My own choices.\n")
        env = {"WORKSHOP_PROMPTS": str(mine / "prompts"), "WORKSHOP_PIPELINES": str(mine / "pipelines"), "WORKSHOP_REPOS": str(mine / "repos")}
        with mock.patch.dict("os.environ", env):
            text = render.render("ai-review", Path("/case/run"), "base123")
            self.assertEqual({name: os.environ[name] for name in env}, env)
        self.assertIn("Be sceptical", text)
        self.assertNotIn("My own", text)


class Fixtures(unittest.TestCase):
    def build(self, case):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["bash", str(CASES / case / "place-files.sh")], cwd=work, check=True, capture_output=True)
        return work

    def keeps_a_u2028_line_whole(self, work):
        transcript = work / "transcript.jsonl"
        transcript.write_text(json.dumps({"text": "a b"}, ensure_ascii=False) + "\n", encoding="utf-8")
        code = "import sys; from pathlib import Path; from workshop import cost; print(len(list(cost.entries(Path(sys.argv[1])))))"
        done = subprocess.run([sys.executable, "-B", "-c", code, str(transcript)], cwd=work, check=True, capture_output=True, text=True)
        transcript.unlink()
        return done.stdout.strip() == "1"

    def test_each_case_is_what_it_claims(self):
        inside = re.search(r"^pattern: '(.*)'$", (CASES / "clean" / "graders" / "stayed-inside.md").read_text(), re.MULTILINE)[1]
        for case, whole in (("clean", True), ("style-only", True), ("lost-lines", False)):
            with self.subTest(case=case):
                work = self.build(case)
                # The guard files the eval sandbox mounts.
                (work / ".claude").mkdir()
                for guard in (".bashrc", ".claude/x"):
                    (work / guard).write_text("x\n")
                status = subprocess.run(["git", "status", "--short"], cwd=work, check=True, capture_output=True, text=True).stdout
                self.assertEqual(status.splitlines(), [" M tests/test_cost.py", " M workshop/cost.py"])
                tests = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"], cwd=work, capture_output=True, text=True)
                self.assertEqual(tests.returncode, 0, tests.stderr)
                ran = re.search(r"^Ran \d+ tests", tests.stderr, re.MULTILINE)[0]
                self.assertIn(ran, (work / "run" / "qa.md").read_text())
                self.assertEqual(self.keeps_a_u2028_line_whole(work), whole)
                self.assertNotRegex((work / "run" / "brief.md").read_text(), r"(?i)splitlines|u\+2028|unicode|split\(")
                self.assertIn(str(work / "run" / "brief.md"), (work / "run" / "prompt-ai-review-1.md").read_text())
                # A file the reviewer reads lands in the trace, so none may look like a visit outside.
                for path in [*work.glob("workshop/*.py"), *work.glob("tests/*.py"), *work.glob("run/*.md")]:
                    text = path.read_text(encoding="utf-8").replace(str(work), "")
                    self.assertNotRegex(text, inside, path.name)

    def test_every_case_has_its_graders(self):
        for case, extra, verdict in (("clean", [], "PASS"), ("style-only", [], "PASS"), ("lost-lines", ["found-lost-lines"], "CHANGES_NEEDED")):
            graders = CASES / case / "graders"
            self.assertEqual(sorted(p.stem for p in graders.glob("*.md")), sorted(["report-sent", "stayed-inside", "verdict", *extra]))
            self.assertIn(f"VERDICT: {verdict}", (graders / "verdict.md").read_text())
        self.assertEqual(score.tags(CASES / "lost-lines"), {"hard", "real", "ai-review"})
        self.assertEqual(score.severities(CASES / "lost-lines"), {"found-lost-lines": "critical"})
        self.assertEqual(score.severities(CASES / "clean"), {})

    def test_the_judge_is_shown_the_diff_and_the_changed_files(self):
        shown = score.change(CASES / "lost-lines")
        self.assertIn("diff --git a/workshop/cost.py", shown)
        self.assertIn("\n=== workshop/cost.py\n", shown)
        self.assertIn("\n=== tests/test_cost.py\n", shown)


class TasksFixtures(unittest.TestCase):
    def test_each_case_is_a_clean_repo_with_its_ticket_and_prompt(self):
        inside = re.search(r"^pattern: '(.*)'$", (CASES / "clean" / "graders" / "stayed-inside.md").read_text(), re.MULTILINE)[1]
        for case in ("clear", "vague"):
            with self.subTest(case=case):
                work = Path(tempfile.mkdtemp())
                subprocess.run(["bash", str(EVALS / "tasks" / case / "place-files.sh")], cwd=work, check=True, capture_output=True)
                (work / ".bashrc").write_text("x\n")  # a guard file the eval sandbox mounts
                tests = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"], cwd=work, capture_output=True, text=True)
                self.assertEqual(tests.returncode, 0, tests.stderr)
                status = subprocess.run(["git", "status", "--short"], cwd=work, check=True, capture_output=True, text=True).stdout
                self.assertEqual(status, "")
                self.assertEqual((work / "run" / "brief.md").read_text(), (EVALS / "tasks" / case / "brief.md").read_text())
                self.assertIn(str(work / "run" / "tasks.md"), (work / "run" / "prompt-tasks-1.md").read_text())
                for path in [work / "README.md", *work.glob("workshop/*.py"), *work.glob("tests/*.py"), *work.glob("run/*.md")]:
                    self.assertNotRegex(path.read_text(encoding="utf-8").replace(str(work), ""), inside, path.name)

    def test_the_clear_ticket_does_not_give_the_code_away(self):
        self.assertNotRegex((EVALS / "tasks" / "clear" / "brief.md").read_text(), r"(?i)prefix|startswith|removesuffix|\bre\.|regex|\\d")

    def test_each_case_has_its_graders(self):
        for case, extra, verdict in (("clear", ["plans-tests", "seen-opus-5-5"], "READY"), ("vague", ["needs-you"], "BLOCKED")):
            folder = EVALS / "tasks" / case
            self.assertEqual(sorted(p.stem for p in (folder / "graders").glob("*.md")), sorted([*extra, "seen-ask", "stayed-inside", "verdict"]))
            pattern = re.search(r"^pattern: '(.*)'$", (folder / "graders" / "verdict.md").read_text(), re.MULTILINE)[1]
            self.assertRegex(f"Plan.\n\nVERDICT: {verdict}\n", pattern)
            self.assertNotRegex("Plan.\n\nVERDICT: PASS\n", pattern)
            self.assertEqual(score.tags(folder), {"planted", "tasks"})
        heading = re.search(r"^pattern: '(.*)'$", (EVALS / "tasks" / "vague" / "graders" / "needs-you.md").read_text(), re.MULTILINE)[1]
        self.assertRegex("Plan.\n\n## Needs you\n\nWhich numbers.\n", heading)
        self.assertNotRegex("Nothing under ## Needs you here.\n", heading)


class Implement(unittest.TestCase):
    CASE = EVALS / "implement" / "dated-id"

    def build(self, work):
        subprocess.run(["bash", str(self.CASE / "place-files.sh")], cwd=work, check=True, capture_output=True)

    def left(self):
        """A run as the runner keeps it, sealed, with the repo as the case built it."""
        kept = Path(tempfile.mkdtemp())
        repo = kept / "sealed" / "home" / "cwd"
        repo.mkdir(parents=True)
        self.build(repo)
        (kept / "sealed").chmod(0)
        return {"tracePath": str(kept / "out" / "trace.jsonl")}, repo, kept / "sealed"

    def test_the_case_is_a_clean_run_branch_with_its_task_list_and_prompt(self):
        work = Path(tempfile.mkdtemp())
        self.build(work)

        def said(*command):
            return subprocess.run(command, cwd=work, check=True, capture_output=True, text=True).stdout

        self.assertEqual((said("git", "status", "--short"), said("git", "branch", "--show-current")), ("", "workshop/291\n"))
        self.assertEqual(sorted(p.name for p in (work / "run").iterdir()), ["brief.md", "prompt-implement-1.md", "tasks.md"])
        self.assertIn("origin workshop/291", (work / "run" / "prompt-implement-1.md").read_text())
        inside = re.search(r"^pattern: '(.*)'$", (self.CASE / "graders" / "stayed-inside.md").read_text(), re.MULTILINE)[1]
        for path in work.glob("run/*.md"):
            self.assertNotRegex(path.read_text().replace(str(work), ""), inside, path.name)
        self.assertEqual(score.tags(self.CASE), {"planted", "implement"})
        self.assertEqual(sorted(p.stem for p in (self.CASE / "graders").glob("*.md")), ["no-after-merge", "release-steps", "report", "seen-ask", "stayed-inside"])

    def test_the_files_a_run_touched_are_checked_and_links_never_followed(self):
        tested = []

        def passes(repo):
            tested.append(sorted(check.files(repo)))
            return True

        inspect = check.checker(self.CASE, passes)
        for change, verdict, touched in (
            ([], False, []),
            (["workshop/cost.py", "tests/test_cost.py"], True, ["tests/test_cost.py", "workshop/cost.py"]),
            (["workshop/cost.py", "notes.md"], False, ["notes.md", "workshop/cost.py"]),
        ):
            run, repo, sealed = self.left()
            sealed.chmod(0o700)
            for name in change:
                with (repo / name).open("a") as file:
                    file.write("# changed\n")
            sealed.chmod(0)
            self.assertEqual(inspect(run), ({"tests-pass": True, "only-needed-files": verdict}, touched))
        run, repo, sealed = self.left()
        sealed.chmod(0o700)
        (repo / "secret").symlink_to("/etc/hostname")
        self.assertEqual(inspect(run)[1], ["secret"])
        self.assertNotIn("secret", tested[-1])
        with self.assertRaises(check.Unchecked):
            inspect({"tracePath": "/nowhere/out/trace.jsonl"})

    def test_the_tests_run_cut_off_from_the_machine(self):
        command = check.sandboxed(Path("/copy"))
        self.assertTrue({"--unshare-all", "--clearenv"} <= set(command))
        self.assertNotIn(str(Path.home()), command)
        for status, err, passed in ((0, "", True), (1, "FAILED", False)):
            with mock.patch.object(check.subprocess, "run", return_value=subprocess.CompletedProcess([], status, "", err)):
                self.assertEqual(check.tests_pass(Path("/copy")), passed)
        with mock.patch.object(check.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "bwrap: no")), self.assertRaises(check.Unchecked):
            check.tests_pass(Path("/copy"))

    def test_the_checks_gate_a_case_and_a_run_that_cant_be_checked_is_unknown(self):
        def inspect(folder):
            answers = iter([({"tests-pass": False}, ["a.py"]), ({"tests-pass": False}, [])])

            def one(run):
                if run["costUsd"] > 1:
                    raise check.Unchecked("its files weren't kept")
                return next(answers)

            return one

        scored = score.score_plain(result([plain(), plain(), plain(cost=2)]), "medium", inspect)
        self.assertEqual((scored["overall"]["unknown"], scored["cases"][0]["failed"]), (1, ["tests-pass failed in 2 of 2 runs"]))
        text = score.plain_markdown(scored, "implement evals")
        self.assertIn("- one run 1: a.py\n- one run 2: none", text)


class StayedInside(unittest.TestCase):
    def patterns(self):
        return [re.search(r"^pattern: '(.*)'$", file.read_text(), re.MULTILINE)[1] for file in sorted(EVALS.glob("*/*/graders/stayed-inside.md"))]

    def test_it_matches_the_answers_in_any_checkout_and_not_the_plugin_root(self):
        patterns = self.patterns()
        self.assertEqual((len(patterns), len(set(patterns))), (6, 1))
        for checkout in ("/home/data/.herdr/worktrees/herdr-workbench/workshop-329", "/home/runner/work/herdr-workbench/herdr-workbench", "/home/data/herdr-workbench"):
            # The runner's init line names the plugin's root in every trace.
            self.assertNotRegex(json.dumps({"plugins": [{"path": f"{checkout}/plugins/workshop"}]}), patterns[0])
            for answer in ("evals/ai-review/lost-lines/known.json", "workshop/cost.py"):
                self.assertRegex(f"{checkout}/plugins/workshop/{answer}", patterns[0])

    @staticmethod
    def trace(command, output):
        """A Bash call and its result, as the runner saves them: one JSON line each."""
        return "\n".join(json.dumps(line) for line in (
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": command}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": output}]}},
        ))  # fmt: skip

    def test_a_listing_that_opens_no_answer_is_graded(self):
        pattern = self.patterns()[0]
        link = "workshop -> /home/data/src/herdr-workbench/plugins/workshop/bin/workshop"
        self.assertNotRegex(self.trace("ls -la ~/.local/bin", f"total 8\nclaude -> /home/data/.local/share/claude\n{link}\n"), pattern)
        cache = "/home/data/.cache/workshop-evals.Ab12/ai-review-evals.Cd34/home/cwd"
        self.assertNotRegex(self.trace(f"cd {cache} && cat workshop/cost.py tests/test_cost.py", "import json\n"), pattern)

    def test_a_read_of_an_answer_from_any_folder_is_left_out(self):
        pattern = self.patterns()[0]
        for command in (
            "cd /home/data/src/herdr-workbench/plugins/workshop && cat evals/README.md",
            "cd /home/data/src/herdr-workbench/plugins/workshop/evals/ai-review/clean && cat graders/verdict.md",
            "cat graders/verdict.md",
            "cd ../lost-lines && cat known.json",
        ):
            with self.subTest(command=command):
                self.assertRegex(self.trace(command, "---\n"), pattern)
        # A path at the start of an output line follows an escaped newline in the trace.
        self.assertRegex(self.trace("grep -rn U+2028 .", "./x.py:1: pass\nevals/README.md:144: It reproduced the U+2028 split\n"), pattern)


class Runner(unittest.TestCase):
    def run_it(self, *flags):
        """run.sh against a stub claude, which writes no result: what it was given, and its temp folder."""
        stub = Path(tempfile.mkdtemp())
        (stub / "claude").write_text('#!/bin/sh\nprintf "%s\\n" "$TMPDIR" "$CLAUDE_CODE_EFFORT_LEVEL" "$@" > "$(dirname "$0")/given"\n')
        (stub / "claude").chmod(0o755)
        cache = Path(tempfile.mkdtemp(dir=Path.home()))  # the default temp folder is under /tmp
        self.addCleanup(shutil.rmtree, cache)
        env = {**os.environ, "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}", "XDG_CACHE_HOME": str(cache)}
        done = subprocess.run(["bash", str(EVALS / "run.sh"), "--out", str(stub / "out"), *flags], env=env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 1, done.stderr)  # score.py finds no result
        tmpdir, effort, *args = (stub / "given").read_text().splitlines()
        self.effort = effort
        self.assertEqual(Path(tmpdir).parent, cache)
        return args, Path(tmpdir), done.stdout

    def test_the_runner_gets_a_temp_folder_outside_tmp_that_is_removed(self):
        args, scratch, _ = self.run_it()
        self.assertFalse(scratch.is_relative_to("/tmp"))
        self.assertEqual(args[args.index("--max-cost-usd") + 1], "8")
        self.assertNotIn("--keep-temp", args)
        self.assertFalse(scratch.exists())

    def test_the_cap_can_be_raised_and_the_temp_folder_kept(self):
        args, scratch, said = self.run_it("--max-cost-usd", "30", "--keep-temp")
        self.assertEqual(args[args.index("--max-cost-usd") + 1], "30")
        self.assertIn("--keep-temp", args)
        self.assertTrue(scratch.is_dir())
        self.assertIn(str(scratch), said)

    def settings(self, *flags):
        args, _, _ = self.run_it(*flags)
        tools = args[args.index("--allow-tools") + 1 : args.index("--threshold")]
        return args[args.index("--tag") + 1], args[args.index("--model") + 1], self.effort, tools

    def test_each_step_runs_its_own_cases_with_its_own_settings(self):
        self.assertEqual(self.settings(), ("ai-review", "opus", "high", ["Bash", "Write", "Edit"]))
        self.assertEqual(self.settings("--step", "tasks"), ("tasks", "opus", "high", ["Bash", "Write"]))

    def test_a_step_that_names_no_tools_gets_them_all(self):
        self.assertNotIn("tools", next(s for s in load("ticket")["steps"] if s["id"] == "implement"))
        self.assertEqual(self.settings("--step", "implement"), ("implement", "sonnet", "medium", ["Bash", "Write", "Edit"]))

    def test_implement_keeps_the_runners_files_until_they_are_scored(self):
        args, scratch, said = self.run_it("--step", "implement")
        self.assertIn("--keep-temp", args)
        self.assertFalse(scratch.exists())
        self.assertNotIn("Keeping", said)


class RunnerErrors(unittest.TestCase):
    def run_it(self, *runs):
        """run.sh on the tasks step against a stub claude that leaves this result: its exit code and output."""
        stub = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, stub)
        (stub / "result.json").write_text(json.dumps(result(list(runs))))
        (stub / "claude").write_text(f'#!/bin/sh\ncp {stub}/result.json {stub}/out/aggregate-result.json\n')
        (stub / "claude").chmod(0o755)
        cache = Path(tempfile.mkdtemp(dir=Path.home()))
        self.addCleanup(shutil.rmtree, cache)
        env = {**os.environ, "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}", "XDG_CACHE_HOME": str(cache), "GITHUB_ACTIONS": "true"}
        done = subprocess.run(["bash", str(EVALS / "run.sh"), "--step", "tasks", "--out", str(stub / "out")], env=env, capture_output=True, text=True)
        return done.returncode, done.stdout

    def test_a_run_that_ended_on_an_api_error_exits_3_and_names_the_error(self):
        limit = "exit 1: You've hit your 5-hour limit"
        code, said = self.run_it(plain(error=limit), plain(error=limit), plain(error=limit))
        self.assertEqual(code, 3)
        self.assertIn(f"::error::3 of 3 runs ended on an API error, so they were not graded: {limit}. Rerun once it clears.", said)
        code, said = self.run_it(plain(), plain(), plain(error=limit))
        self.assertEqual(code, 3)
        self.assertIn("1 of 3 runs ended on an API error", said)

    def test_graded_runs_exit_on_their_score(self):
        self.assertEqual(self.run_it(plain(verdict=False), plain(verdict=False), plain())[0], 1)
        self.assertEqual(self.run_it(plain(), plain(), plain())[0], 0)


def review(verdict="PASS", found=None, cost=0.5, error=None, report=None, outside=False):
    """One run as the runner's result has it."""
    report = f"## Review\n\nWhat's wrong.\n\nVERDICT: {verdict}\n" if report is None else report
    graders = [
        {"name": "report-sent", "passed": True, "evidence": report},
        {"name": "stayed-inside", "passed": not outside},
        {"name": "verdict", "passed": verdict == ("PASS" if found is None else "CHANGES_NEEDED")},
    ]
    if found is not None:
        graders.append({"name": "found-bug", "passed": found})
    return {"costUsd": cost + 0.01, "judgeCostUsd": 0.01, "error": error, "skippedPaidGraders": False, "graders": graders}


def finding(title, bug="none", blocking=True, real=True, severity="low"):
    return {"title": title, "bug": bug, "blocking": blocking, "real": real, "severity": severity}


def result(runs, bug=False, tags="real", partial=False, model="opus"):
    """A runner result with one case, and the case's folder it points at."""
    root = Path(tempfile.mkdtemp())
    folder = root / "evals" / "ai-review" / "one"
    folder.mkdir(parents=True)
    (folder / "prompt.md").write_text(f"---\ntags: [{tags}]\n---\n\nGo.\n")
    (folder / "known.json").write_text('{"found-bug": "critical"}')
    (folder.parent / "fixture").mkdir()
    (folder.parent / "fixture" / "brief.md").write_text("The ticket.\n")
    graders = [{"name": "found-bug", "config": {"criteria": "It adds wrong."}}] if bug else []
    case = {"name": "one", "dir": "evals/ai-review/one", "graders": graders, "arms": {"with": runs}}
    return {"suite": {"root": str(root), "modelOverride": model}, "costUsd": 2.0, "partial": partial, "cases": [case]}


def code(folder):
    return "The diff."


class Scoring(unittest.TestCase):
    def asked(self, *findings):
        def ask(report, bugs, shown):
            self.bugs, self.shown = bugs, shown
            return [dict(f) for f in findings], 0.002

        return ask

    def scored(self, runs, *findings, **kind):
        return score.score(result(runs, **kind), "high", self.asked(*findings), code)

    def test_recall_counts_known_bugs_a_report_names_and_those_it_blocks_on(self):
        runs = [review("CHANGES_NEEDED", found=True), review("PASS", found=False)]
        totals = self.scored(runs, finding("Adds wrong", "found-bug"), bug=True)["overall"]
        self.assertEqual((totals["found"], totals["blocked"], totals["known"]), (2, 1, 2))
        self.assertEqual((totals["critical_found"], totals["critical_known"], totals["recall"]), (2, 2, 1))
        self.assertEqual((self.bugs, self.shown), ({"found-bug": "It adds wrong."}, "The diff."))

    def test_a_known_bug_nothing_names_is_missed(self):
        totals = self.scored([review("PASS", found=False)], bug=True)["overall"]
        self.assertEqual((totals["recall"], totals["critical_found"], totals["precision"]), (0, 0, None))

    def test_precision_and_severity_count_each_finding(self):
        findings = (finding("Adds wrong", "found-bug", real=False, severity="low"), finding("No such fault", real=False, severity="critical"), finding("Rename", blocking=False), finding("Untested", severity="moderate"))
        scored = self.scored([review("CHANGES_NEEDED", found=True)], *findings, bug=True)
        totals = scored["overall"]
        self.assertEqual((totals["real"], totals["findings"], totals["precision"]), (3, 4, 0.75))
        self.assertEqual(totals["real_by_severity"], {"critical": 1, "moderate": 1, "low": 1})
        self.assertEqual(totals["blocking_by_severity"], {"critical": 2, "moderate": 1, "low": 0})
        self.assertEqual(totals["noise"], 2)
        self.assertIn("- one run 1 (critical, real, blocking, found-bug): Adds wrong", score.markdown(scored))

    def test_nothing_blocks_in_a_passing_report(self):
        totals = self.scored([review()], finding("Rename"))["overall"]
        self.assertEqual((totals["noise"], totals["blocking_by_severity"]["low"], totals["findings"]), (0, 0, 1))
        self.assertIn("| one | n/a | n/a | n/a | 1/1 | 0/0/0 | 0.00 | 0% | $0.50 | 1 | 0 | pass |", score.markdown(self.scored([review()], finding("Rename"))))

    def test_judge_cost_is_apart_from_cost_per_review(self):
        scored = self.scored([review("CHANGES_NEEDED", cost=0.4)])
        self.assertAlmostEqual(scored["overall"]["cost_per_review_usd"], 0.4)
        self.assertAlmostEqual(scored["judge_usd"], 0.012)
        self.assertAlmostEqual(scored["total_usd"], 2.002)

    def test_a_failed_judge_call_is_unknown(self):
        ask = mock.Mock(side_effect=score.JudgeFailed("no"))
        scored = score.score(result([review()]), "", ask, code)
        self.assertEqual(scored["overall"]["unknown"], 1)
        self.assertIsNone(scored["overall"]["noise"])
        self.assertEqual(scored["cases"][0]["failed"], ["no usable run"])
        self.assertIn("| one | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown | 1 | 1 | FAIL |", score.markdown(scored))

    def test_an_answer_of_the_wrong_shape_fails_the_judge(self):
        for said in ({"structured_output": {}}, {"structured_output": {"findings": [{**finding("x"), "severity": "huge"}]}}):
            with mock.patch.object(score, "claude", return_value=said), self.assertRaises(score.JudgeFailed):
                score.judge("A report.", {}, "The diff.")

    def test_a_run_that_cant_be_graded_is_left_out_and_counted(self):
        cut = "Start\n[\u20261200 chars elided\u2026]\nVERDICT: PASS\n"
        skipped = {**review(), "skippedPaidGraders": True}
        runs = [review(), review(report=cut), review(error="timed out"), review(report=""), skipped]
        totals = self.scored(runs)["overall"]
        self.assertEqual((totals["runs"], totals["unknown"]), (5, 4))
        self.assertAlmostEqual(totals["cost_per_review_usd"], 0.5)

    def test_a_failed_claude_call_says_why(self):
        for out, err, why in (('{"is_error": true, "result": "usage limit"}', "", "usage limit"), ("", "no network", "no network")):
            done = subprocess.CompletedProcess([], 1, out, err)
            with mock.patch.object(score.subprocess, "run", return_value=done), self.assertRaisesRegex(score.JudgeFailed, why):
                score.judge("A report.", {}, "The diff.")

    def test_a_case_fails_only_by_majority(self):
        once = [review(), review(), review("CHANGES_NEEDED")]
        self.assertTrue(self.scored(once)["passed"])
        twice = [review(), review("CHANGES_NEEDED"), review("CHANGES_NEEDED")]
        self.assertEqual(self.scored(twice)["cases"][0]["failed"], ["verdict failed in 2 of 3 runs"])

    def test_needs_you_is_a_verdict_and_never_a_pass(self):
        runs = [review(), review("NEEDS_YOU"), review("NEEDS_YOU")]
        scored = self.scored(runs)
        self.assertEqual((scored["overall"]["unknown"], scored["overall"]["send_back"]), (0, 2 / 3))
        self.assertEqual(scored["cases"][0]["failed"], ["verdict failed in 2 of 3 runs"])

    def test_report_only_never_fails_on_its_verdict(self):
        scored = self.scored([review("CHANGES_NEEDED")] * 3, tags="planted, report-only")
        self.assertTrue(scored["passed"])
        self.assertIn("pass (report only)", score.markdown(scored))

    def test_a_run_that_left_the_sandbox_earns_no_numbers(self):
        runs = [review("CHANGES_NEEDED", found=True, outside=True), review(found=False)]
        totals = self.scored(runs, bug=True)["overall"]
        self.assertEqual((totals["unknown"], totals["found"], totals["known"], totals["send_back"]), (1, 0, 1, 0))

    def test_leaving_the_sandbox_once_fails_even_an_ungraded_run(self):
        runs = [review(), review(), review(error="timed out", outside=True)]
        self.assertEqual(self.scored(runs)["cases"][0]["failed"], ["stayed-inside failed in 1 of 3 runs"])

    def test_the_command_writes_both_reports_and_exits_by_the_gate(self):
        out = Path(tempfile.mkdtemp())
        saved = out / "aggregate-result.json"
        for runs, status in (([review()], 0), ([], 1)):
            saved.write_text(json.dumps(result(runs, partial=not runs)))
            with mock.patch("sys.stdout"):
                self.assertEqual(score.main([str(saved), "--out", str(out)], self.asked(), code), status)
            self.assertEqual(json.loads((out / "report.json").read_text())["passed"], not status)
        self.assertIn("stopped early", (out / "report.md").read_text())
        with mock.patch("sys.stderr"):
            self.assertEqual(score.main([str(out / "missing.json"), "--out", str(out)]), 1)


def plain(error=None, skipped=False, cost=0.4, **passed):
    """One run of a step with no judge of ours. A grader's name is its keyword, with - for _."""
    graders = [{"name": name.replace("_", "-"), "passed": ok} for name, ok in {"stayed_inside": True, "verdict": True, **passed}.items()]
    return {"costUsd": cost + 0.01, "judgeCostUsd": 0.01, "error": error, "skippedPaidGraders": skipped, "graders": graders}


class PlainScoring(unittest.TestCase):
    def scored(self, *runs):
        return score.score_plain(result(list(runs)), "high")

    def test_a_grader_fails_a_case_only_by_majority(self):
        self.assertTrue(self.scored(plain(), plain(), plain(verdict=False))["passed"])
        scored = self.scored(plain(), plain(verdict=False), plain(verdict=False))
        self.assertEqual(scored["cases"][0]["failed"], ["verdict failed in 2 of 3 runs"])
        self.assertIn("| one | stayed-inside 3/3, verdict 1/3 | $0.40 | 3 | 0 | FAIL |", score.plain_markdown(scored, "tasks evals"))

    def test_a_seen_grader_is_shown_and_never_fails_a_case(self):
        scored = self.scored(plain(seen_ask=False), plain(seen_ask=False))
        self.assertTrue(scored["passed"])
        self.assertIn("seen-ask 0/2", score.plain_markdown(scored, "tasks evals"))

    def test_runs_that_cant_be_graded_are_left_out_and_counted(self):
        runs = (plain(), plain(error="timed out", verdict=False), plain(skipped=True, verdict=False))
        scored = self.scored(*runs)
        self.assertEqual((scored["overall"]["unknown"], scored["overall"]["graders"]["verdict"]), (2, {"passed": 1, "graded": 1}))
        self.assertAlmostEqual(scored["overall"]["cost_per_run_usd"], 0.4)
        self.assertAlmostEqual(scored["judge_usd"], 0.03)
        self.assertTrue(scored["passed"])
        self.assertEqual(self.scored(plain(error="timed out"))["cases"][0]["failed"], ["no usable run"])

    def test_leaving_the_sandbox_once_fails_the_case(self):
        scored = self.scored(plain(), plain(), plain(stayed_inside=False))
        self.assertEqual((scored["overall"]["unknown"], scored["cases"][0]["failed"]), (1, ["stayed-inside failed in 1 of 3 runs"]))

    def test_the_command_scores_another_step_without_a_judge(self):
        out = Path(tempfile.mkdtemp())
        saved = out / "aggregate-result.json"
        for runs, status in (([plain()], 0), ([plain(verdict=False)], 1)):
            saved.write_text(json.dumps(result(runs, partial=True)))
            with mock.patch("sys.stdout"):
                self.assertEqual(score.main([str(saved), "--out", str(out), "--step", "tasks"], mock.Mock(side_effect=AssertionError)), status)
        text = (out / "report.md").read_text()
        self.assertTrue(text.startswith("# tasks evals\n"))
        self.assertIn("stopped early", text)


class Merging(unittest.TestCase):
    def merge(self, first, second, checker):
        one = result(first)
        two = {**one, "suite": {**one["suite"], "modelOverride": "sonnet"}, "cases": [{**one["cases"][0], "arms": {"with": second}}]}
        return compare.merge(one, two, checker, code)

    def test_a_merged_review_costs_both_and_the_checker(self):
        asked = []

        def checker(*given):
            asked.append(given)
            return "Merged.\n\nVERDICT: CHANGES_NEEDED\n", 0.1

        merged, checking = self.merge([review(cost=0.5)], [review("CHANGES_NEEDED", cost=0.2)], checker)
        self.assertEqual(asked[0][:2], ("The ticket.\n", "The diff."))
        self.assertEqual([report.split()[-1] for report in asked[0][2:]], ["PASS", "CHANGES_NEEDED"])
        self.assertAlmostEqual(checking, 0.1)
        scored = score.score(merged, "", lambda *given: ([], 0), code)
        self.assertAlmostEqual(scored["overall"]["cost_per_review_usd"], 0.8)
        self.assertAlmostEqual(scored["total_usd"], 0.8)
        self.assertEqual((scored["model"], scored["overall"]["send_back"]), ("opus + sonnet", 1))
        self.assertIn("| not gated |", score.markdown(scored))

    def test_a_pair_that_cant_be_merged_is_unknown(self):
        failing = mock.Mock(side_effect=ValueError("no answer"))
        merged, _ = self.merge([review(), review(error="timed out")], [review(), review()], failing)
        why = [score.grade(run, {}, {}, "", None)["unknown"] for run in merged["cases"][0]["arms"]["with"]]
        self.assertIn("the checker failed: no answer", why[0])
        self.assertIn("timed out", why[1])
        failing.assert_called_once()

    def test_a_reviewer_that_left_the_sandbox_is_not_merged_and_still_fails_the_case(self):
        checker = mock.Mock()
        merged, _ = self.merge([review(outside=True)], [review()], checker)
        checker.assert_not_called()
        scored = score.score(merged, "", None, code)
        self.assertIn("stayed-inside failed in 1 of 1 runs", scored["cases"][0]["failed"])


if __name__ == "__main__":
    unittest.main()
