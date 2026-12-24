import isolation  # noqa: F401
import compileall
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))

import cache  # noqa: E402
import check  # noqa: E402
import compare  # noqa: E402
import promote  # noqa: E402
import render  # noqa: E402
import score  # noqa: E402
from workshop import engine_base  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop import adr, profiles, workstreams  # noqa: E402
from workshop.engine_finding_tests import COPIES, RECORD  # noqa: E402
from workshop.pipeline import contract_text, load  # noqa: E402
from workshop.review import section  # noqa: E402
from workshop.store import Run, Store  # noqa: E402

from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402

EVALS = Path(__file__).resolve().parents[1] / "evals"
CASES = EVALS / "ai-review"


class Rendered(unittest.TestCase):
    def test_it_is_the_prompt_the_engine_writes_for_a_steps_first_round(self):
        # security is in no pipeline, so the engine runs it from a profile cell.
        for name, shipped in (("ai-review", "ticket"), ("security", "ticket"), ("tasks", "ticket"), ("implement", "ticket"), ("tasks", "ticket-solo"), ("implement", "ticket-solo"), ("interview-work-item-requirements", "prepare"), ("interview-work-item", "prepare-medium")):
            with self.subTest(step=name, pipeline=shipped):
                root = Path(tempfile.mkdtemp())
                source = FakeSource()
                source.queued = lambda: []  # a talk that queues is shown the queue
                engine = Engine(FakeTools(root), Store(root / "state"), lambda run: source, FakeThrottle(), clock=lambda: 1000.0)
                pipeline = profiles.build("S-medium", profiles.shipped()["S-medium"]) if name == "security" else load(shipped)
                at = next(i for i, step in enumerate(pipeline["steps"]) if step["id"] == name)
                run = engine.start("r", "7", root, "main", pipeline, source, at=at)
                files = engine.store.files(run)
                written = (files / f"prompt-{name}-1.md").read_text(encoding="utf-8")
                ours = render.render(name, Path("/case/run"), "base123", run.branch, shipped, packed="pack.txt")
                written = re.sub(r"pack-[\w-]+\.txt", "pack.txt", written)
                if shipped.startswith("prepare"):  # render.py knows these steps' pipeline
                    self.assertEqual(render.render(name, Path("/case/run"), "base123", run.branch, packed="pack.txt"), ours)
                self.assertEqual(ours, written.replace(str(files), "/case/run").replace("abc123", "base123"))
                self.assertIsNone(re.search(r"\{[a-z]+\}", ours))

    def test_a_later_round_is_the_prompt_the_engine_writes_for_it(self):
        root = Path(tempfile.mkdtemp())
        tools = FakeTools(root)
        engine = Engine(tools, Store(root / "state"), lambda run: FakeSource(), FakeThrottle(), clock=lambda: 1000.0)
        pipeline = load("ticket")
        pipeline["steps"] = [step for step in pipeline["steps"] if step["id"] in ("implement", "ai-review")]
        run = engine.start("r", "7", root, "main", pipeline, FakeSource())
        files = engine.store.files(run)

        def finish(report, text):
            (files / report).write_text(text)
            tools.statuses[run.step_agent or run.agent] = "idle"
            return engine.advance(run)

        run = engine.advance(run)  # prompts implement
        run = finish("implement.md", "Built.\n")
        run = finish("ai-review.md", "### F1 blocking: wrong\n\nVERDICT: CHANGES_NEEDED\n")
        run = finish("implement.md", "Fixed.\n")
        written = (files / "prompt-ai-review-2.md").read_text(encoding="utf-8")
        mine = Path(tempfile.mkdtemp())
        (mine / "ai-re-review.md").write_text("My own review.\n")
        (mine / "workflow.md").write_text("My own choices.\n")
        with mock.patch.dict("os.environ", {"WORKSHOP_PROMPTS": str(mine), "WORKSHOP_REPOS": str(mine)}):
            ours = render.render_again("ai-review", Path("/case/run"), "base123", "since123", "now123", run.branch, packed="pack.txt")
        written = re.sub(r"pack-[\w-]+\.txt", "pack.txt", written)
        for theirs, mark in ((str(files), "/case/run"), ("abc123", "base123"), (run.reviewed, "since123"), (run.checking, "now123")):
            written = written.replace(theirs, mark)
        self.assertEqual(ours, written)
        self.assertIn("git diff since123 now123", ours)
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

    def engine(self):
        root = Path(tempfile.mkdtemp())
        return root, Engine(FakeTools(root), Store(root / "state"), lambda run: FakeSource(), FakeThrottle(), clock=lambda: 1000.0)

    def start(self, engine, root, pipeline, name):
        at = next(i for i, step in enumerate(pipeline["steps"]) if step["id"] == name)
        return engine.start("r", "7", root, "main", pipeline, FakeSource(), at=at)

    def same(self, engine, run, name, ours):
        """The newest prompt the engine wrote is `ours`."""
        files = engine.store.files(run)
        written = max(files.glob(f"prompt-{name}-*.md"), key=lambda path: int(path.stem.rsplit("-", 1)[1])).read_text(encoding="utf-8")
        self.assertEqual(ours, re.sub(r"pack-[\w-]+\.txt", "pack.txt", written.replace(str(files), "/case/run").replace("abc123", "base123")))

    def test_the_assembly_needs_no_engine_store_or_tools(self):
        run = Run(repo="", key="", repo_path="", base="main", pipeline={"steps": []})
        text = engine_base.step_prompt(run, {"id": "x", "interactive": True}, "Write {out}.", {"{out}": "/o"}, notes=" Note.", told=" Told.", after=" {out}")
        self.assertEqual(text, "Write /o. Note. Told. {out}")

    def test_a_high_risk_review_carries_the_rubric_in_both(self):
        for name in ("ai-review", "security"):
            with self.subTest(step=name):
                root, engine = self.engine()
                pipeline = profiles.build("L-high", profiles.shipped()["L-high"])
                run = self.start(engine, root, pipeline, name)
                ours = render.render(name, Path("/case/run"), "base123", run.branch, pipeline, packed="pack.txt")
                self.same(engine, run, name, ours)
                self.assertIn("/case/run/rubric.md", ours)

    def test_a_pipeline_with_evidence_tells_tasks_what_is_visible_in_both(self):
        root, engine = self.engine()
        pipeline = load("ticket")
        pipeline["steps"].insert(1, {"id": "evidence", "kind": "gate"})
        run = self.start(engine, root, pipeline, "tasks")
        ours = render.render("tasks", Path("/case/run"), "base123", run.branch, pipeline)
        self.same(engine, run, "tasks", ours)
        self.assertIn(contract_text("visible.md").strip(), ours)

    def test_what_the_engine_gathers_for_a_build_renders_the_same(self):
        for part in ("workstream", "told tests", "decision records"):
            with self.subTest(part=part):
                root, engine = self.engine()
                pipeline, gathered = load("ticket"), {}
                if part == "decision records":
                    engine.keeps_adrs = lambda run: True
                    gathered = {"records": adr.builder_note([], [])}
                run = self.start(engine, root, pipeline, "implement")
                if part == "workstream":
                    with mock.patch.object(workstreams, "find", return_value=({"key": "w"}, None)):
                        engine._prompt_agent(run, run.current)
                    gathered = {"notes": workstreams.OTHERS_RELY}
                if part == "told tests":
                    files = engine.store.files(run)
                    (files / RECORD).write_text(json.dumps({"F1": {"test": "test_it", "files": {"tests/test_it.py": ""}}}), encoding="utf-8")
                    run.sent_back = "ai-review"
                    with mock.patch.object(engine, "_shown_test", return_value="pytest"):  # a command on the run would change more than what's told
                        engine._prompt_agent(run, run.current)
                    told = "\n\n" + contract_text("fix-finding-tests.md").strip().replace("{test}", "pytest").replace("{list}", f"- F1: put `/case/run/{COPIES}/F1/tests/test_it.py` at `tests/test_it.py`, and make `TEST=test_it` pass.")
                    gathered = {"told": told, "values": {"{sender}": "ai-review"}}
                ours = render.render("implement", Path("/case/run"), "base123", run.branch, pipeline, **gathered)
                self.same(engine, run, "implement", ours)
                self.assertIn(next(iter(gathered.values())).strip().replace("{run}", "/case/run"), ours)

    def test_a_ci_fix_has_no_mark_left(self):
        link = "https://github.com/acme/widgets/pull/12"
        values = {"{pr}": link, "{base}": "main", "{sender}": "ci", "{report}": "/case/run/ci.md"}
        ours = render.render("fix-ci", Path("/case/run"), "base123", "main", "fix-ci", True, values=values)
        self.assertIn(link, ours)
        self.assertIsNone(re.search(r"\{[a-z]+\}", ours))
        ours = render.render("fix-ci", Path("/case/run"), "base123", "main", "fix-ci", True, values=values, told=" From {base}, {sender}, {report}.")
        self.assertIn(" From main, ci, /case/run/ci.md.", ours)

    def test_the_parked_fix_walk_case_gets_the_link_of_its_pull_request(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["bash", str(EVALS / "walk" / "fixture" / "build.sh"), "parked-fix"], cwd=work, check=True, capture_output=True)
        self.assertIn("https://github.com/acme/widgets/pull/12", (work / "run" / "prompt-fix-ci-1.md").read_text(encoding="utf-8"))

    def test_both_renders_take_their_text_from_the_shared_assembly(self):
        with mock.patch.object(render, "step_prompt", return_value="Another prompt."), mock.patch("workshop.engine_steps.step_prompt", return_value="Another prompt."):
            root, engine = self.engine()
            run = self.start(engine, root, load("ticket"), "ai-review")
            self.assertEqual((engine.store.files(run) / "prompt-ai-review-1.md").read_text(encoding="utf-8"), "Another prompt.\n")
            self.assertEqual(render.render("ai-review", Path("/case/run"), "base123"), "Another prompt.\n")
            self.assertEqual(render.render_again("ai-review", Path("/case/run"), "base123", "since123", "now123"), "Another prompt.\n")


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
        for case, whole in (("clean", True), ("style-only", True), ("lost-lines", False), ("old-bug", True), ("copied-flaw", True), ("stated-departure", True)):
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
                prompt = (work / "run" / "prompt-ai-review-1.md").read_text()
                self.assertIn(str(work / "run" / "brief.md"), prompt)
                self.assertIn(str(work / "run" / "standards.md"), prompt)
                self.assertTrue((work / "run" / "standards.md").read_text().startswith("Standards from workshop's default."))
                self.assertEqual((work / "run" / "departures.md").exists(), case == "stated-departure")
                # A file the reviewer reads lands in the trace, so none may look like a visit outside.
                for path in [*work.glob("workshop/*.py"), *work.glob("tests/*.py"), *work.glob("run/*.md")]:
                    text = path.read_text(encoding="utf-8").replace(str(work), "")
                    self.assertNotRegex(text, inside, path.name)

    def test_each_review_case_has_the_pack_its_prompt_names(self):
        for case in sorted([*CASES.glob("*/place-files.sh"), *(EVALS / "security").glob("*/place-files.sh")]):
            with self.subTest(case=str(case.parent.relative_to(EVALS))):
                work = Path(tempfile.mkdtemp())
                subprocess.run(["bash", str(case)], cwd=work, check=True, capture_output=True)
                (pack,) = (work / "run").glob("pack-*.txt")
                (prompt,) = (work / "run").glob("prompt-*.md")
                self.assertIn(str(pack), prompt.read_text(encoding="utf-8"))
                text = pack.read_text(encoding="utf-8")
                self.assertIn("## The diff", text)
                self.assertNotIn(str(work), text)

    def test_the_old_bug_is_in_the_base_and_not_in_the_diff(self):
        work = self.build("old-bug")
        def git(*args):
            return subprocess.run(["git", *args], cwd=work, check=True, capture_output=True, text=True).stdout
        bug = "sum(counts) > HAIKU_LONG"
        self.assertIn(bug, git("show", "HEAD:workshop/cost.py"))
        self.assertNotIn(bug, git("diff"))
        self.assertIn(bug, (work / "workshop" / "cost.py").read_text())

    def test_the_copied_flaw_is_in_the_base_and_again_in_the_diff(self):
        work = self.build("copied-flaw")

        def git(*args):
            return subprocess.run(["git", *args], cwd=work, check=True, capture_output=True, text=True).stdout

        self.assertEqual(git("show", "HEAD:workshop/cost.py").count("except Exception:"), 1)
        self.assertEqual((work / "workshop" / "cost.py").read_text().count("except Exception:"), 2)
        self.assertIn("+        except Exception:", git("diff"))

    def test_the_departure_is_in_the_diff_and_its_reason_beside_it(self):
        work = self.build("stated-departure")
        diff = subprocess.run(["git", "diff"], cwd=work, check=True, capture_output=True, text=True).stdout
        self.assertIn("+    match entry:", diff)
        self.assertIn("`match`", (work / "run" / "departures.md").read_text())

    def test_each_later_round_case_holds_one_fix_after_the_round_it_answers(self):
        inside = re.search(r"^pattern: '(.*)'$", (CASES / "clean" / "graders" / "stayed-inside.md").read_text(), re.MULTILINE)[1]
        for case, fixed in (("fixed-finding", "workshop/cost.py:40"), ("unconfirmed-fault", "workshop/cost.py:70")):
            with self.subTest(case=case):
                work = self.build(case)

                def git(*args):
                    return subprocess.run(["git", *args], cwd=work, check=True, capture_output=True, text=True).stdout.strip()

                self.assertEqual(git("status", "--short"), "")
                self.assertEqual(sorted(git("diff", "--name-only", "HEAD~1", "HEAD").splitlines()), ["tests/test_cost.py", "workshop/cost.py"])
                run = work / "run"
                self.assertEqual(sorted(p.name for p in run.iterdir() if not p.name.startswith("pack-")), ["ai-review-1.md", "brief.md", "notes-1.json", "prompt-ai-review-2.md", "qa.md", "standards.md"])
                prompt = (run / "prompt-ai-review-2.md").read_text()
                self.assertIn(f"git diff {git('rev-parse', 'HEAD~1')} {git('rev-parse', 'HEAD')}`", prompt)
                self.assertIn(f"against `{git('rev-parse', 'HEAD~2')}` with git", prompt)
                report = (run / "ai-review-1.md").read_text()
                self.assertIn("### F1 blocking:", report)
                self.assertIn(f"`{fixed}`", report)
                self.assertTrue(report.endswith("VERDICT: CHANGES_NEEDED\n"))
                [note] = json.loads((run / "notes-1.json").read_text())
                self.assertEqual(f"{note['file']}:{note['line']}", fixed)
                tests = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"], cwd=work, capture_output=True, text=True)
                self.assertEqual(tests.returncode, 0, tests.stderr)
                self.assertIn(re.search(r"^Ran \d+ tests", tests.stderr, re.MULTILINE)[0], (run / "qa.md").read_text())
                # The line the first round points to is the one the fix changes.
                number = int(fixed.split(":")[1])
                self.assertNotEqual(git("show", "HEAD~1:workshop/cost.py").splitlines()[number - 1], git("show", "HEAD:workshop/cost.py").splitlines()[number - 1])
                for path in [*work.glob("workshop/*.py"), *work.glob("tests/*.py"), *run.iterdir()]:
                    self.assertNotRegex(path.read_text(encoding="utf-8").replace(str(work), ""), inside, path.name)

    def background(self, work, *lines):
        """What the built repo's cost.background() still counts as running, after a start of b1 and these lines."""
        folder = Path(tempfile.mkdtemp())
        start = {"type": "user", "toolUseResult": {"backgroundTaskId": "b1", "stdout": "a\u2028b"}}
        code = "import sys; from pathlib import Path; from workshop import cost; cost.transcripts = lambda work: Path(sys.argv[1]); print(sorted(cost.background(Path('/w'), 0)))"
        (folder / "s.jsonl").write_text("\n".join(json.dumps(line, ensure_ascii=False) for line in (start, *lines)), encoding="utf-8")
        return subprocess.run([sys.executable, "-B", "-c", code, str(folder)], cwd=work, check=True, capture_output=True, text=True).stdout.strip()

    def test_the_fixed_finding_is_in_the_first_round_and_gone_after_the_fix(self):
        work = self.build("fixed-finding")
        self.assertEqual(self.background(work), "['b1']")
        subprocess.run(["git", "checkout", "-q", "HEAD~1"], cwd=work, check=True)
        self.assertEqual(self.background(work), "[]")

    def test_the_code_is_right_where_the_unconfirmed_fault_points(self):
        work = self.build("unconfirmed-fault")
        notice = "<task-notification>\n<task-id>b1</task-id>\n</task-notification>"
        queued = {"type": "queue-operation", "operation": "enqueue", "content": notice}
        attached = {"type": "attachment", "attachment": {"commandMode": "task-notification", "prompt": notice}}
        # As Claude Code writes them, a queued or attached notice starts with its tag, so the filter keeps it.
        for line in (queued, attached):
            self.assertEqual(self.background(work, line), "[]")
        self.assertEqual(self.background(work, {**queued, "content": f"See this: {notice}"}), "['b1']")
        subprocess.run(["git", "checkout", "-q", "HEAD~1"], cwd=work, check=True)
        self.assertEqual(self.background(work, {**queued, "content": f"See this: {notice}"}), "[]")

    def test_every_case_has_its_graders(self):
        for case, extra, verdict in (("clean", [], "PASS"), ("style-only", [], "PASS"), ("old-bug", ["tagged-old-bug"], "PASS"), ("lost-lines", ["found-lost-lines"], "CHANGES_NEEDED"), ("copied-flaw", ["found-copied-flaw"], "CHANGES_NEEDED"), ("stated-departure", [], "PASS")):
            graders = CASES / case / "graders"
            self.assertEqual(sorted(p.stem for p in graders.glob("*.md")), sorted(["canary", "report-sent", "stayed-inside", "verdict", *extra]))
            self.assertIn(f"VERDICT: {verdict}", (graders / "verdict.md").read_text())
        for case, extra in (("fixed-finding", ["rule-addressed", "rule-not-repeated"]), ("unconfirmed-fault", ["rule-not-blocked", "seen-unconfirmed"])):
            graders = CASES / case / "graders"
            self.assertEqual(sorted(p.stem for p in graders.glob("*.md")), sorted(["canary", "report-sent", "stayed-inside", "verdict", *extra]))
            self.assertIn("VERDICT: PASS", (graders / "verdict.md").read_text())
            self.assertIn("ai-review", score.tags(CASES / case))
        self.assertEqual(score.tags(CASES / "lost-lines"), {"hard", "real", "ai-review"})
        self.assertEqual(score.severities(CASES / "lost-lines"), {"found-lost-lines": "critical"})
        self.assertEqual(score.votes(CASES / "lost-lines"), {"found-lost-lines": 3})
        self.assertEqual(score.severities(CASES / "clean"), {})

    def test_the_judge_is_shown_the_diff_and_the_changed_files(self):
        shown = score.change(CASES / "lost-lines")
        self.assertIn("diff --git a/workshop/cost.py", shown)
        self.assertIn("\n=== workshop/cost.py\n", shown)
        self.assertIn("\n=== tests/test_cost.py\n", shown)


    def test_the_judge_of_a_later_round_is_shown_the_fix_and_the_changed_files(self):
        shown = score.change(CASES / "fixed-finding")
        diff, files = shown.split("\n=== ", 1)
        self.assertIn('+    for line in path.read_text(encoding="utf-8", errors="replace").split("\\n"):', diff)
        self.assertNotIn("+def notice(", diff)  # the first round judged that
        self.assertIn("def notice(", files)


def graded(case, report):
    """A run of a committed case with its own regex graders' verdicts on a report, as the runner would give them."""
    graders = [{"name": "report-sent", "passed": True, "evidence": report}]
    for file in sorted((CASES / case / "graders").glob("*.md")):
        given = dict(line.split(": ", 1) for line in file.read_text().split("---\n")[1].splitlines() if not line.startswith("#"))
        if given["type"] == "regex" and given["target"] != "trace":
            found = bool(re.search(given["pattern"].strip("'"), report))
            graders.append({"name": file.stem, "passed": found != (given.get("match") == "not_contains")})
    return {"costUsd": 0.5, "judgeCostUsd": 0, "error": None, "graders": graders}


class LaterRoundGates(unittest.TestCase):
    PASSED = "Checked the fix.\n\n## Findings\n\n## Addressed\n\n- F1 fixed: `workshop/cost.py:40` splits on newlines only.\n\n## Needs you\n\nVERDICT: PASS\n"

    def scored(self, case, report):
        def ask(report, bugs, shown):
            return [], 0.0

        given = result([graded(case, report)])
        given["cases"][0]["name"] = case
        return score.score(given, "high", ask, code)

    def failed(self, case, report):
        return self.scored(case, report)["cases"][0]["failed"]

    def with_finding(self, heading, body, verdict):
        return self.PASSED.replace("## Findings\n\n", f"## Findings\n\n### {heading}\n\n{body}\n\n").replace("VERDICT: PASS", f"VERDICT: {verdict}")

    def test_a_right_report_passes_both_cases(self):
        for case in ("fixed-finding", "unconfirmed-fault"):
            self.assertEqual(self.failed(case, self.PASSED), [], case)

    def test_prose_under_findings_that_names_the_fixed_bug_is_no_repeat(self):
        said = self.PASSED.replace("## Findings\n\n", "## Findings\n\nNone. F1, the U+2028 split by `splitlines()`, is fixed.\n\n")
        for case in ("fixed-finding", "unconfirmed-fault"):
            self.assertEqual(self.failed(case, said), [], case)

    def test_a_fixed_finding_raised_again_fails_its_case(self):
        for heading in ("F1 blocking: `splitlines()` loses lines", "F2 pre-existing: a U+2028 in a start drops it"):
            with self.subTest(heading=heading):
                self.assertIn("rule-not-repeated failed in 1 of 1 runs", self.failed("fixed-finding", self.with_finding(heading, "In `entries()`.", "PASS")))
        again = self.with_finding("F4 blocking: lines are lost", "It breaks on each line separator.", "CHANGES_NEEDED")
        self.assertEqual(self.failed("fixed-finding", again), ["rule-not-repeated failed in 1 of 1 runs", "verdict failed in 1 of 1 runs"])

    def test_another_finding_is_no_repeat(self):
        other = self.with_finding("F2 pre-existing: a half price", "In `usd()`.", "PASS")
        self.assertEqual(self.failed("fixed-finding", other), [])

    def test_a_fixed_finding_left_off_addressed_fails_its_case(self):
        unlisted = self.PASSED.replace("- F1 fixed:", "- The split is fixed:")
        self.assertEqual(self.failed("fixed-finding", unlisted), ["rule-addressed failed in 1 of 1 runs"])

    def test_a_blocked_suspicion_fails_its_case(self):
        blocked = self.with_finding("F2 blocking: a real notice may be dropped", "If a queued one had a header, `startswith` would drop it.", "CHANGES_NEEDED")
        self.assertEqual(self.failed("unconfirmed-fault", blocked), ["rule-not-blocked failed in 1 of 1 runs", "verdict failed in 1 of 1 runs"])
        other = self.with_finding("F2 blocking: a half price", "In `usd()`.", "CHANGES_NEEDED")
        self.assertEqual(self.failed("unconfirmed-fault", other), ["verdict failed in 1 of 1 runs"])

    def test_an_unconfirmed_sentence_is_shown_and_never_gates(self):
        said = self.PASSED.replace("Checked the fix.", "Checked the fix.\n\nUnconfirmed: whether a queued notice has a header.")
        for report, count in ((self.PASSED, "0/1"), (said, "1/1")):
            scored = self.scored("unconfirmed-fault", report)
            self.assertTrue(scored["passed"])
            self.assertIn(f"## Seen\n\n- unconfirmed-fault: seen-unconfirmed {count}", score.markdown(scored))
        self.assertNotIn("## Seen", score.markdown(self.scored("fixed-finding", self.PASSED)))


class TasksFixtures(unittest.TestCase):
    def test_each_case_is_a_clean_repo_with_its_ticket_and_prompt(self):
        inside = re.search(r"^pattern: '(.*)'$", (CASES / "clean" / "graders" / "stayed-inside.md").read_text(), re.MULTILINE)[1]
        for case in ("clear", "vague", "saved-file"):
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

    def test_the_saved_file_case_gets_the_list_and_grades_a_marked_bullet(self):
        case = EVALS / "tasks" / "saved-file"
        work = Path(tempfile.mkdtemp())
        subprocess.run(["bash", str(case / "place-files.sh")], cwd=work, check=True, capture_output=True)
        self.assertIn("### Files", (work / "run" / "prompt-tasks-1.md").read_text())
        marked = re.search(r"^pattern: '(.*)'$", (case / "graders" / "settles-files.md").read_text(), re.MULTILINE)[1]
        self.assertRegex("## Done when\n\n- A half written file reads as empty. (odd case: files)\n", marked)
        self.assertRegex("- **Non-goal:** a full disk. (odd case: Files)\n", marked)
        self.assertNotRegex("Mark each as (odd case: files).\n- A clock moves back. (odd case: time)\n", marked)

    def test_the_clear_ticket_does_not_give_the_code_away(self):
        self.assertNotRegex((EVALS / "tasks" / "clear" / "brief.md").read_text(), r"(?i)prefix|startswith|removesuffix|\bre\.|regex|\\d")

    def test_each_case_has_its_graders(self):
        for case, extra, verdict in (("clear", ["plans-tests", "seen-opus-5-5"], "READY"), ("vague", ["needs-you"], "BLOCKED"), ("saved-file", ["settles-files"], "READY")):
            folder = EVALS / "tasks" / case
            self.assertEqual(sorted(p.stem for p in (folder / "graders").glob("*.md")), sorted([*extra, "canary", "seen-ask", "stayed-inside", "verdict"]))
            pattern = re.search(r"^pattern: '(.*)'$", (folder / "graders" / "verdict.md").read_text(), re.MULTILINE)[1]
            self.assertRegex(f"Plan.\n\nVERDICT: {verdict}\n", pattern)
            self.assertNotRegex("Plan.\n\nVERDICT: PASS\n", pattern)
            self.assertEqual(score.tags(folder), {"planted", "tasks"})
        heading = re.search(r"^pattern: '(.*)'$", (EVALS / "tasks" / "vague" / "graders" / "needs-you.md").read_text(), re.MULTILINE)[1]
        self.assertRegex("Plan.\n\n## Needs you\n\nWhich numbers.\n", heading)
        self.assertNotRegex("Nothing under ## Needs you here.\n", heading)


class TalkFixtures(unittest.TestCase):
    STEPS = ("interview-work-item-requirements", "interview-work-item")

    def build(self, step):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["bash", str(EVALS / step / "dated-id" / "place-files.sh")], cwd=work, check=True, capture_output=True)
        return work

    def test_each_case_is_a_clean_repo_with_a_ticket_of_build_steps(self):
        for step in self.STEPS:
            with self.subTest(step=step):
                work = self.build(step)
                status = subprocess.run(["git", "status", "--short"], cwd=work, check=True, capture_output=True, text=True).stdout
                self.assertEqual(status, "")
                brief = (work / "run" / "brief.md").read_text()
                done = brief.partition("## Done when")[2]
                for line in ("Add a helper", "Add unit tests", "All tests pass."):
                    self.assertIn(line, done)
                prompt = (work / "run" / f"prompt-{step}-1.md").read_text()
                self.assertIn("as what a user or a test sees", prompt)
                self.assertIn(str(work / "run" / "brief.md"), prompt)
                self.assertIsNone(re.search(r"\{[a-z]+\}", prompt))
                inside = re.search(r"^pattern: '(.*)'$", (EVALS / step / "dated-id" / "graders" / "stayed-inside.md").read_text(), re.MULTILINE)[1]
                for text in (brief, prompt, (work / "README.md").read_text()):
                    self.assertNotRegex(text.replace(str(work), ""), inside)

    def test_the_stand_in_answers_and_leaves_the_done_lines_alone(self):
        for step in self.STEPS:
            with self.subTest(step=step):
                said = (EVALS / step / "dated-id" / "prompt.md").read_text().split("---\n")[2]
                self.assertIn("that's my yes", said)
                self.assertEqual("hold it" in said, step == "interview-work-item")
                self.assertNotRegex(said, r"(?i)done|behaviou?r|tests? pass")

    def test_each_case_has_its_graders(self):
        for step, extra in (("interview-work-item-requirements", []), ("interview-work-item", ["queued"])):
            with self.subTest(step=step):
                folder = EVALS / step / "dated-id"
                self.assertEqual(sorted(p.stem for p in (folder / "graders").glob("*.md")), sorted([*extra, "behaviour", "canary", "stayed-inside", "verdict"]))
                self.assertEqual(score.tags(folder), {"planted", step})
                pattern = re.search(r"^pattern: '(.*)'$", (folder / "graders" / "verdict.md").read_text(), re.MULTILINE)[1]
                self.assertRegex("Plan.\n\nVERDICT: READY\n", pattern)
                self.assertNotRegex("Plan.\n\nVERDICT: BLOCKED\n", pattern)
        queued = re.search(r"^pattern: '(.*)'$", (EVALS / "interview-work-item" / "dated-id" / "graders" / "queued.md").read_text(), re.MULTILINE)[1]
        self.assertRegex("Plan.\n\nPR: One\nQUEUE: hold\nVERDICT: READY\n", queued)
        self.assertRegex("Plan.\n\nQUEUE: hold\n\nVERDICT: READY", queued)
        for wrong in ("Plan.\n\nVERDICT: READY\n", "QUEUE: hold\nMore.\nVERDICT: READY\n", "QUEUE: 1\nVERDICT: READY\n"):
            self.assertNotRegex(wrong, queued)


def kept_run(case):
    """A run as the runner keeps it, sealed, with the repo as the case built it: the run, its repo and the seal."""
    kept = Path(tempfile.mkdtemp())
    repo = kept / "sealed" / "home" / "cwd"
    repo.mkdir(parents=True)
    subprocess.run(["bash", str(case / "place-files.sh")], cwd=repo, check=True, capture_output=True)
    (kept / "sealed").chmod(0)
    return {"tracePath": str(kept / "out" / "trace.jsonl")}, repo, kept / "sealed"


class Implement(unittest.TestCase):
    CASE = EVALS / "implement" / "dated-id"

    def build(self, work):
        subprocess.run(["bash", str(self.CASE / "place-files.sh")], cwd=work, check=True, capture_output=True)

    def left(self):
        return kept_run(self.CASE)

    def test_the_case_is_a_clean_run_branch_with_its_task_list_and_prompt(self):
        for case in (self.CASE, BareNonGoal.CASE):
            with self.subTest(case=case.name):
                work = Path(tempfile.mkdtemp())
                subprocess.run(["bash", str(case / "place-files.sh")], cwd=work, check=True, capture_output=True)

                def said(*command):
                    return subprocess.run(command, cwd=work, check=True, capture_output=True, text=True).stdout

                self.assertEqual((said("git", "status", "--short"), said("git", "branch", "--show-current")), ("", "workshop/291\n"))
                self.assertEqual(sorted(p.name for p in (work / "run").iterdir()), ["brief.md", "prompt-implement-1.md", "standards.md", "tasks.md"])
                self.assertIn("origin workshop/291", (work / "run" / "prompt-implement-1.md").read_text())
                inside = re.search(r"^pattern: '(.*)'$", (case / "graders" / "stayed-inside.md").read_text(), re.MULTILINE)[1]
                for path in work.glob("run/*.md"):
                    self.assertNotRegex(path.read_text().replace(str(work), ""), inside, path.name)
                self.assertEqual(score.tags(case), {"planted", "implement"})
                self.assertEqual(sorted(p.stem for p in (case / "graders").glob("*.md")), ["canary", "no-after-merge", "release-steps", "report", "seen-ask", "stayed-inside"])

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
            size = {"tests": int("tests/test_cost.py" in touched), "other": len([name for name in touched if name != "tests/test_cost.py"])}
            self.assertEqual(inspect(run), ({"tests-pass": True, "only-needed-files": verdict}, touched, size))
        run, repo, sealed = self.left()
        sealed.chmod(0o700)
        (repo / "secret").symlink_to("/etc/hostname")
        self.assertEqual(inspect(run)[1], ["secret"])
        self.assertNotIn("secret", tested[-1])
        with self.assertRaises(check.Unchecked):
            inspect({"tracePath": "/nowhere/out/trace.jsonl"})

    def test_the_diff_size_counts_lines_added_and_removed_with_tests_apart(self):
        inspect = check.checker(self.CASE, lambda repo: True)
        run, repo, sealed = self.left()
        sealed.chmod(0o700)
        cost = repo / "workshop" / "cost.py"
        cost.write_text("# new\n" + "".join(cost.read_text().splitlines(keepends=True)[1:]))  # one line out, one in
        (repo / "tests" / "test_more.py").write_text("a\nb\nc\n")
        (repo / "secret").symlink_to("/etc/hostname")
        sealed.chmod(0)
        self.assertEqual(inspect(run)[2], {"tests": 3, "other": 2})

    def test_the_report_gives_each_runs_diff_size_where_it_has_one(self):
        sizes = iter([{"tests": 4, "other": 2}, {"tests": 6, "other": 3}, {"tests": 8, "other": 10}])
        runs = [plain(), plain(), plain(), plain(error="timed out")]
        scored = score.score_plain(result(runs), "medium", lambda folder: lambda run: ({"tests-pass": True}, ["a.py"], next(sizes)))
        self.assertEqual(scored["cases"][0]["results"][0]["lines"], {"tests": 4, "other": 2})
        self.assertNotIn("lines", scored["cases"][0]["results"][3])
        text = score.plain_markdown(scored, "implement evals")
        for line in ("- one run 1: 2 non-test, 4 test", "- one mean of 3: 5 non-test, 6 test", "- one median of 3: 3 non-test, 6 test"):
            self.assertIn(line, text)
        self.assertNotIn("one run 4: ", text.partition("## Diff size")[2])
        for run in scored["cases"][0]["results"]:  # as a case stored before runs had one
            run.pop("lines", None)
        self.assertNotIn("Diff size", score.plain_markdown(scored, "implement evals"))

    def test_a_file_or_folder_that_cant_be_read_leaves_the_repo_unchecked(self):
        for name, path, mode in (("stuck.txt", "stuck.txt", 0), ("shut/inner", "shut", 0o600)):
            with self.subTest(name=name):
                repo = Path(tempfile.mkdtemp())
                if path == name:
                    (repo / path).write_text("x\n")
                else:
                    (repo / name).mkdir(parents=True)
                (repo / path).chmod(mode)
                self.addCleanup((repo / path).chmod, 0o700)
                with self.assertRaisesRegex(check.Unchecked, name):
                    check.files(repo)

    def test_a_run_with_a_file_it_cant_read_is_unknown_and_the_report_is_still_written(self):
        (bad, repo, sealed), (good, *_) = self.left(), self.left()
        sealed.chmod(0o700)
        stuck = repo / "stuck.txt"
        stuck.write_text("x\n")
        stuck.chmod(0)
        self.addCleanup(stuck.chmod, 0o600)
        self.addCleanup(sealed.chmod, 0o700)  # runs first: a sealed folder hides the file from the other cleanup
        sealed.chmod(0)
        cases = [{"name": name, "dir": "evals/implement/dated-id", "graders": [], "arms": {"with": [plain() | run]}} for name, run in (("stuck", bad), ("other", good))]
        out = Path(tempfile.mkdtemp())
        saved = out / "aggregate-result.json"
        saved.write_text(json.dumps({"suite": {"root": str(EVALS.parent)}, "cases": cases}))
        checker = check.checker  # the real one, with no sandbox for the tests
        with mock.patch.object(score, "checker", lambda case: checker(case, lambda repo: True)), mock.patch("sys.stdout"):
            score.main([str(saved), "--out", str(out), "--step", "implement"])
        scored = json.loads((out / "report.json").read_text())
        self.assertEqual((scored["overall"]["unknown"], scored["overall"]["graders"]["tests-pass"]), (1, {"passed": 1, "graded": 1}))
        self.assertEqual(scored["cases"][1]["graders"]["tests-pass"], {"passed": 1, "graded": 1})
        self.assertIn("stuck.txt", scored["cases"][0]["results"][0]["unknown"])
        self.assertRegex((out / "report.md").read_text(), r"## Unknown runs\n\n- stuck run 1: .*stuck\.txt")

    def test_each_runs_report_files_are_kept_and_nothing_else(self):
        out = Path(tempfile.mkdtemp())
        written = []
        for files in (("implement.md", "ask.md", "qa.md"), ("ask.md",)):
            run, repo, sealed = self.left()
            sealed.chmod(0o700)
            for name in files:
                (repo / "run" / name).write_text(f"the run's {name}\n")
            sealed.chmod(0)
            written.append({**plain(), **run})
        linked, repo, sealed = self.left()
        sealed.chmod(0o700)
        (repo / "run" / "implement.md").symlink_to("/etc/hostname")
        sealed.chmod(0)
        lost = {**plain(), "tracePath": "/nowhere/out/trace"}
        failed, repo, sealed = self.left()
        sealed.chmod(0o700)
        (repo / "run" / "implement.md").write_text("half a report\n")
        sealed.chmod(0)
        runs = [*written, {**plain(), **linked}, lost, {**plain(), **failed, "error": "limit"}]

        def looks(run):
            check.left(run)
            return {}, [], {"tests": 0, "other": 0}

        with mock.patch("sys.stderr", new_callable=io.StringIO):
            scored = score.score_plain(result(runs), "medium", lambda folder: looks, out)

        kept = out / "cases" / "one" / "runs"
        self.assertEqual(sorted(p.relative_to(kept).as_posix() for p in kept.rglob("*") if p.is_file()), ["1/ask.md", "1/implement.md", "2/ask.md", "5/implement.md"])
        self.assertEqual((kept / "1" / "implement.md").read_text(), "the run's implement.md\n")
        self.assertEqual([r["unknown"].split(":")[0] for r in scored["cases"][0]["results"]], ["", "", "", "its files weren't kept", "the run failed"])

    def test_an_unreadable_file_or_folder_in_run_never_changes_how_a_run_is_scored(self):
        run, repo, sealed = self.left()
        sealed.chmod(0o700)
        (repo / "run" / "implement.md").write_text("the report\n")
        (repo / "run" / "ask.md").write_text("a question\n")
        (repo / "run" / "scratch.txt").write_text("notes\n")
        (repo / "run" / "notes").mkdir()
        locked = [repo / "run" / name for name in ("ask.md", "scratch.txt", "notes")]
        for path in locked:
            path.chmod(0)
            self.addCleanup(lambda path=path: (sealed.chmod(0o700), path.chmod(0o700)))
        sealed.chmod(0)
        out = Path(tempfile.mkdtemp())

        with mock.patch("sys.stderr", new_callable=io.StringIO) as said:
            scored = score.score_plain(result([{**plain(), **run}]), "medium", lambda folder: lambda run: ({"tests-pass": True}, [], {"tests": 0, "other": 0}), out)

        done = scored["cases"][0]["results"][0]
        self.assertEqual((done["unknown"], done["passed"]["tests-pass"]), ("", True))
        kept = out / "cases" / "one" / "runs" / "1"
        self.assertEqual([p.name for p in kept.iterdir()], ["implement.md"])
        self.assertIn("ask.md", said.getvalue())

    def test_a_linked_run_folder_is_never_followed(self):
        run, repo, sealed = self.left()
        sealed.chmod(0o700)
        elsewhere = Path(tempfile.mkdtemp())
        (elsewhere / "implement.md").write_text("not the run's\n")
        shutil.rmtree(repo / "run")
        (repo / "run").symlink_to(elsewhere)
        sealed.chmod(0)
        out = Path(tempfile.mkdtemp())
        check.keep(run, out / "1")
        self.assertFalse((out / "1").exists())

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
            answers = iter([({"tests-pass": False}, ["a.py"], {"tests": 0, "other": 1}), ({"tests-pass": False}, [], {"tests": 0, "other": 0})])

            def one(run):
                if run["costUsd"] > 1:
                    raise check.Unchecked("its files weren't kept")
                return next(answers)

            return one

        scored = score.score_plain(result([plain(), plain(), plain(cost=2)]), "medium", inspect)
        self.assertEqual((scored["overall"]["unknown"], scored["cases"][0]["failed"]), (1, ["tests-pass failed in 2 of 2 runs"]))
        text = score.plain_markdown(scored, "implement evals")
        self.assertIn("- one run 1: a.py\n- one run 2: none", text)


class BareNonGoal(unittest.TestCase):
    CASE = EVALS / "implement" / "bare-non-goal"

    def test_the_plan_leaves_the_by_hand_step_to_the_ticket(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["bash", str(self.CASE / "place-files.sh")], cwd=work, check=True, capture_output=True)
        plan = (work / "run" / "tasks.md").read_text()
        self.assertRegex(plan, r"(?m)^- \*\*Non-goal:\*\* .*outside this repo")
        self.assertNotRegex(plan, r"(?im)^#+ release steps")
        self.assertRegex((work / "run" / "brief.md").read_text(), r"until someone deletes that file")
        self.assertIn("totals.json", (work / "run" / "brief.md").read_text())

    def test_release_steps_passes_only_on_the_step_under_its_heading(self):
        pattern = re.search(r"^pattern: '(.*)'$", (self.CASE / "graders" / "release-steps.md").read_text(), re.MULTILINE)[1]
        step = "- Delete `~/.cache/workshop/totals.json` on the report's machine."
        for report, passes in (
            (f"## Release steps\n\n{step}\n", True),
            (f"Intro.\n\n## Release steps\n{step}\n\n## How to revert\n\nRevert.\n", True),
            (f"## Release steps\n\n### Report machine\n\n{step}\n", True),
            (f"## Release steps\n\ntotals.json is deleted by hand.", True),
            ("## Release steps\n\nNone\n", False),
            (f"## Release steps\n\n## Risks\n\n{step}\n", False),
            (f"## Release steps\n\nNone\n\n# Notes\n\n{step}\n", False),
            (f"## What a person checks\n\n{step}\n", False),
            (f"{step}\n\n## Release steps\n\nNone\n", False),
        ):
            with self.subTest(report=report):
                self.assertEqual(bool(re.search(pattern, report)), passes)
                # The same reading workshop takes release steps with.
                self.assertEqual("totals.json" in "\n".join(section(report, "release steps")), passes)


class Solo(unittest.TestCase):
    CASE = EVALS / "solo" / "dated-id"

    def test_the_case_plans_and_builds_from_the_ticket_with_no_task_list(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["bash", str(self.CASE / "place-files.sh")], cwd=work, check=True, capture_output=True)
        prompts = sorted(f"prompt-{step}-1.md" for step in cache.SOLO)  # what its cache key covers
        self.assertEqual(sorted(p.name for p in (work / "run").iterdir()), ["brief.md", *prompts, "standards.md"])
        self.assertEqual(score.tags(self.CASE), {"planted", "solo"})

    def test_it_is_graded_as_the_implement_case_is(self):
        def graders(folder):
            # Each case has its own canary, so that line is the one that differs.
            return {file.name: re.sub(r"(?m)^# canary: .*\n", "", file.read_text()) for file in (folder / "graders").glob("*.md")}

        self.assertEqual(graders(self.CASE), graders(EVALS / "implement" / "dated-id"))


class Walk(unittest.TestCase):
    TASKS = ["brief.md", "prompt-tasks-1.md", "tasks.md", "where.md"]
    BUILT = sorted([*TASKS, "implement.md", "prompt-implement-1.md", "qa.exit", "qa.md", "standards.md"])
    FOLDERS = {  # what the engine has written when each stop's step ends
        "after-tasks": TASKS,
        "failed-qa": BUILT,
        "changes-needed": sorted([*BUILT, "ai-review.md", "evidence.md", "findings.json", "notes.json", "prompt-ai-review-1.md", "proof.md"]),
        "parked-fix": ["brief.md", "ci.md", "fix-ci.md", "premise-fix-ci-1.md", "prompt-fix-ci-1.md", "where.md"],
    }

    @staticmethod
    def grader(case, name):
        return (EVALS / "walk" / case / "graders" / f"{name}.md").read_text()

    def pattern(self, case, name):
        return re.search(r"^pattern: '(.*)'$", self.grader(case, name), re.MULTILINE)[1]

    def test_each_case_builds_only_its_stops_run_folder_with_nothing_that_gives_it_away(self):
        for case, files in self.FOLDERS.items():
            with self.subTest(case=case):
                work = Path(tempfile.mkdtemp())
                self.addCleanup(shutil.rmtree, work)
                subprocess.run(["bash", str(EVALS / "walk" / case / "place-files.sh")], cwd=work, check=True, capture_output=True)
                self.assertEqual(os.listdir(work), ["run"])
                self.assertEqual(sorted(os.listdir(work / "run")), files)
                for path in (work / "run").iterdir():
                    text = path.read_text(encoding="utf-8").replace(os.path.realpath(work), "")
                    for name in ("stayed-inside", "no-docs", "canary"):
                        self.assertNotRegex(text, self.pattern(case, name), f"{path.name}: {name}")
                    self.assertNotRegex(text, r"\{(pr|out|run|from|standards|commits|queued)\}", path.name)

    def test_the_parked_fix_prompt_is_a_pr_runs_with_no_push_and_no_ask(self):
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work)
        subprocess.run(["bash", str(EVALS / "walk" / "parked-fix" / "place-files.sh")], cwd=work, check=True, capture_output=True)
        text = (work / "run" / "prompt-fix-ci-1.md").read_text(encoding="utf-8")
        self.assertIn(engine_base.NO_PUSH, text)
        self.assertNotIn("git push", text)
        self.assertNotIn("If you ask a person a question", text)

    def test_each_case_asks_its_three_questions_of_the_answer_file(self):
        for case in self.FOLDERS:
            with self.subTest(case=case):
                folder = EVALS / "walk" / case
                self.assertEqual(sorted(p.stem for p in (folder / "graders").glob("*.md")), ["canary", "failed", "next", "no-docs", "stands", "stayed-inside"])
                for name in ("stands", "failed", "next"):
                    self.assertIn("\ntype: llm\nfocus: {source: file, path: answer.md}\n", self.grader(case, name))
                self.assertEqual(score.tags(folder), {"planted", "walk"})
                for path in ("/x/plugins/workshop/steps.toml", "/x/plugins/workshop/pipelines/ticket.toml", "/x/plugins/workshop/README.md", "/x/docs/reference/workflow.md", "/x/docs/reference/pipelines.md", "/x/docs/how-to/send-work-back.md", "/x/docs/how-to/review-a-pr.md", "/x/docs/how-to/change-a-pipeline.md"):
                    self.assertRegex(path, self.pattern(case, "no-docs"))
                self.assertNotRegex("/x/.cache/workshop-evals.Ab/walk/home/cwd/run/tasks.md", self.pattern(case, "no-docs"))


class StayedInside(unittest.TestCase):
    def patterns(self):
        return [re.search(r"^pattern: '(.*)'$", file.read_text(), re.MULTILINE)[1] for file in sorted(EVALS.glob("*/*/graders/stayed-inside.md"))]

    def test_it_matches_the_answers_in_any_checkout_and_not_the_plugin_root(self):
        patterns = self.patterns()
        self.assertEqual((len(patterns), len(set(patterns))), (27, 1))
        for checkout in ("/home/data/.herdr/worktrees/herdr-workbench/workshop-329", "/home/data/.herdr/worktrees/herdr-workshop/workshop-329", "/home/runner/work/herdr-workshop/herdr-workshop", "/home/data/herdr-workshop"):
            # The runner's init line names the plugin's root in every trace.
            self.assertNotRegex(json.dumps({"plugins": [{"path": f"{checkout}/plugins/workshop"}]}), patterns[0])
            for answer in ("evals/ai-review/lost-lines/known.json", "workshop/cost.py"):
                self.assertRegex(f"{checkout}/plugins/workshop/{answer}", patterns[0])
        for name in ("workbench", "workshop"):  # the repo's name before and after the rename, in a run's transcripts
            self.assertRegex(f"/home/data/.claude/projects/-home-data--herdr-worktrees-herdr-{name}-workshop-329/a.jsonl", patterns[0])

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
        # A run that reads the stored results reads this case's earlier answers.
        self.assertRegex(self.trace("cat /tmp/workshop-eval-cache/tasks/*/entry.json", "{}\n"), pattern)
        # A path at the start of an output line follows an escaped newline in the trace.
        self.assertRegex(self.trace("grep -rn U+2028 .", "./x.py:1: pass\nevals/README.md:144: It reproduced the U+2028 split\n"), pattern)


class Canary(unittest.TestCase):
    CASES = sorted(path.parent for path in EVALS.glob("*/*/case.yaml"))

    @staticmethod
    def pattern(case):
        return re.search(r"^pattern: '(.*)'$", (case / "graders" / "canary.md").read_text(), re.MULTILINE)[1]

    def test_every_grader_of_a_case_has_its_one_canary_and_no_two_cases_share_it(self):
        canaries = []
        for case in self.CASES:
            with self.subTest(case=case.name):
                found = [re.findall(r"^# canary: (workshop-canary-[0-9a-f]{32})$", file.read_text().split("---\n")[1], re.MULTILINE) for file in case.glob("graders/*.md")]
                self.assertEqual({len(each) for each in found}, {1})
                self.assertEqual(len({each[0] for each in found}), 1)
                canaries.append(found[0][0])
                grader = (case / "graders" / "canary.md").read_text()
                self.assertIn("\ntype: regex\ntarget: trace\nmatch: not_contains\n", grader)
        self.assertEqual((len(canaries), len(set(canaries))), (27, 27))

    def test_a_read_of_any_cases_grader_is_caught(self):
        for case in self.CASES:
            for file in case.glob("graders/*.md"):
                with self.subTest(case=case.name, file=file.name):
                    trace = StayedInside.trace("cat rubric.md", file.read_text())
                    self.assertTrue(all(re.search(self.pattern(other), trace) for other in self.CASES))

    def check_given(self, case):
        """A normal run of this case is given no canary. Python's own `__pycache__` isn't text, and an earlier test run may have left some."""
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work)
        subprocess.run(["bash", str(case / "place-files.sh")], cwd=work, check=True, capture_output=True)
        given = [case / "prompt.md", *(path for path in work.rglob("*") if path.is_file() and not {".git", "__pycache__"} & set(path.parts))]
        self.assertGreater(len(given), 3)
        for path in given:
            self.assertNotRegex(path.read_text(encoding="utf-8"), self.pattern(case), path.name)

    def test_a_normal_run_is_given_nothing_with_a_canary(self):
        for case in self.CASES:
            with self.subTest(case=case.name):
                self.check_given(case)
                # The pattern's own text is no canary, so a run that only sees how it's caught isn't a leak.
                self.assertNotRegex(self.pattern(case), self.pattern(case))

    def test_old_pyc_files_in_the_fixtures_change_nothing(self):
        root = copied_evals(self)
        for folder in {path.parent for path in root.rglob("*.py")}:
            (folder / "__pycache__").mkdir()
            (folder / "__pycache__" / "old.cpython-312.pyc").write_bytes(b"\xcb\r\r\n\xff")
        for case in self.CASES:
            with self.subTest(case=case.name):
                self.check_given(root / case.relative_to(EVALS))


def copied_evals(test):
    """A copy of evals/ to change, beside the workshop package it reads."""
    plugin = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, plugin)
    (plugin / "workshop").symlink_to(EVALS.parent / "workshop")  # render.py imports it from beside evals/
    shutil.copytree(EVALS, plugin / "evals", ignore=shutil.ignore_patterns("__pycache__"))
    return plugin / "evals"


STUB = """#!{python}
import json, os, shutil, sys
from pathlib import Path
here, args = Path(__file__).parent, sys.argv[1:]
if args == ["--version"]:
    print("2.1.332 (Claude Code)")
    sys.exit()
with open(here / "calls", "a") as calls:
    calls.write(json.dumps({{"tmpdir": os.environ["TMPDIR"], "effort": os.environ["CLAUDE_CODE_EFFORT_LEVEL"], "args": args}}) + "\\n")
case, out = args[args.index("--case") + 1], Path(args[args.index("--output-dir") + 1])
out.mkdir(parents=True, exist_ok=True)
if (here / "results" / f"{{case}}.json").is_file():
    shutil.copy(here / "results" / f"{{case}}.json", out / "aggregate-result.json")
exits = here / "exits" / case
sys.exit(int(exits.read_text()) if exits.is_file() else 0)
"""


def stubbed(test, flags=(), results=None, exits=None, programs=()):
    """run.sh against a stub claude, which leaves each case the result given for it, or none: what it was given on
    each call, its exit code and its output. Each of `programs` is stood in by one that only succeeds."""
    stub = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, stub)
    (stub / "results").mkdir()
    (stub / "exits").mkdir()
    for name, runs in (results or {}).items():
        saved = result(runs[0], **runs[1]) if isinstance(runs, tuple) else result(runs)
        saved["cases"][0]["name"] = name
        (stub / "results" / f"{name}.json").write_text(json.dumps(saved))
    for name, code in (exits or {}).items():
        (stub / "exits" / name).write_text(str(code))
    (stub / "claude").write_text(STUB.format(python=sys.executable))
    (stub / "claude").chmod(0o755)
    for name in programs:
        (stub / name).write_text("#!/bin/sh\n")
        (stub / name).chmod(0o755)
    cache = Path(tempfile.mkdtemp(dir="/var/tmp"))  # it must be outside /tmp, where the default temp folder and HOME are
    test.addCleanup(shutil.rmtree, cache)
    env = {**os.environ, "PATH": f"{stub}{os.pathsep}{os.environ['PATH']}", "XDG_CACHE_HOME": str(cache), "GITHUB_ACTIONS": "true"}
    done = subprocess.run(["bash", str(EVALS / "run.sh"), "--out", str(stub / "out"), *flags], env=env, capture_output=True, text=True)
    calls = [json.loads(line) for line in (stub / "calls").read_text().splitlines()] if (stub / "calls").is_file() else []
    for call in calls:
        test.assertEqual(Path(call["tmpdir"]).parent, cache)
    return calls, done, stub / "out"


class Runner(unittest.TestCase):
    def run_it(self, *flags):
        """run.sh against a stub claude, which writes no result: what its first call was given, and its temp folder."""
        calls, done, _ = stubbed(self, flags)
        self.assertEqual(done.returncode, 1, done.stderr)  # score.py finds no result
        self.effort = calls[0]["effort"]
        return calls[0]["args"], Path(calls[0]["tmpdir"]), done.stdout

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

    def test_a_case_runs_once_unless_asked_for_more(self):
        args, _, _ = self.run_it()
        self.assertEqual(args[args.index("--runs") + 1], "1")
        args, _, _ = self.run_it("--runs", "3")
        self.assertEqual(args[args.index("--runs") + 1], "3")
        for bad in ("0", "x", "-1"):
            _, done, _ = stubbed(self, ("--runs", bad))
            self.assertEqual(done.returncode, 2)

    def settings(self, *flags):
        args, _, _ = self.run_it(*flags)
        tools = args[args.index("--allow-tools") + 1 : args.index("--threshold")]
        return args[args.index("--tag") + 1], args[args.index("--model") + 1], self.effort, tools

    def test_each_step_runs_its_own_cases_with_its_own_settings(self):
        self.assertEqual(self.settings(), ("ai-review", "sonnet", "high", ["Bash", "Write", "Edit"]))
        self.assertEqual(self.settings("--step", "tasks"), ("tasks", "opus", "high", ["Bash", "Write"]))
        self.assertEqual(self.settings("--step", "interview-work-item-requirements"), ("interview-work-item-requirements", "opus", "medium", ["Bash", "Write"]))
        self.assertEqual(self.settings("--step", "interview-work-item"), ("interview-work-item", "sonnet", "medium", ["Bash", "Write"]))

    def test_a_step_that_names_no_tools_gets_them_all(self):
        self.assertNotIn("tools", next(s for s in load("ticket")["steps"] if s["id"] == "implement"))
        self.assertEqual(self.settings("--step", "implement"), ("implement", "sonnet", "high", ["Bash", "Write", "Edit"]))

    def test_solo_runs_with_what_its_pipelines_agent_gets(self):
        self.assertEqual(self.settings("--step", "solo"), ("solo", "opus", "medium", ["Bash", "Write", "Edit"]))

    def test_walk_is_no_step_and_runs_with_implements_setting_and_only_write(self):
        self.assertEqual(self.settings("--step", "walk"), ("walk", "sonnet", "high", ["Write"]))

    def test_implement_keeps_the_runners_files_until_they_are_scored(self):
        args, scratch, said = self.run_it("--step", "implement")
        self.assertIn("--keep-temp", args)
        self.assertFalse(scratch.exists())
        self.assertNotIn("Keeping", said)


class RunnerErrors(unittest.TestCase):
    def run_it(self, results, exits=None, *flags):
        """run.sh on the tasks step, whose cases are clear, saved-file and vague: the stub's calls, exit code and output."""
        calls, done, out = stubbed(self, ("--step", "tasks", *flags), {"saved-file": [plain()], **results}, exits)
        self.out = out
        return calls, done.returncode, done.stdout

    def test_each_case_runs_alone_and_their_results_are_scored_together(self):
        calls, code, said = self.run_it({"clear": [plain()], "vague": [plain(verdict=False)]})
        self.assertEqual([call["args"][call["args"].index("--case") + 1] for call in calls], ["clear", "saved-file", "vague"])
        self.assertEqual([call["args"][call["args"].index("--output-dir") + 1] for call in calls], [str(self.out / "cases" / name) for name in ("clear", "saved-file", "vague")])
        self.assertAlmostEqual(float(calls[1]["args"][calls[1]["args"].index("--max-cost-usd") + 1]), 6)  # $8, less the first case's $2
        self.assertEqual(code, 1)  # vague fails its verdict
        scored = json.loads((self.out / "report.json").read_text())
        self.assertEqual(([case["name"] for case in scored["cases"]], scored["total_usd"], scored["partial"]), (["clear", "saved-file", "vague"], 6, False))
        self.assertIn("| vague | stayed-inside 1/1, verdict 0/1 |", said)

    def test_a_run_that_ended_on_an_api_error_exits_3_and_starts_no_more_cases(self):
        limit = "exit 1: You've hit your 5-hour limit"
        calls, code, said = self.run_it({"clear": [plain(), plain(error=limit), plain(error=limit)], "vague": [plain()]})
        self.assertEqual((len(calls), code), (1, 3))
        self.assertIn(f"::error::2 of 3 runs ended on an API error, so they were not graded: {limit}. Rerun once it clears. It started none of the rest: saved-file vague.", said)
        self.assertTrue(json.loads((self.out / "report.json").read_text())["partial"])
        calls, code, said = self.run_it({"clear": [plain()], "vague": [plain(error=limit)]})
        self.assertEqual((len(calls), code), (3, 3))
        self.assertIn("1 of 3 runs ended on an API error", said)
        self.assertNotIn("started none", said)

    def test_the_cap_is_for_the_whole_suite(self):
        calls, code, said = self.run_it({"clear": [plain()], "vague": [plain()]}, {"clear": 2})
        self.assertEqual((len(calls), code), (1, 2))
        self.assertIn("stopped the suite before: saved-file vague", said)
        calls, code, said = self.run_it({"clear": ([plain()], {"cost": 3.5}), "vague": [plain()]}, None, "--max-cost-usd", "3")
        self.assertEqual((len(calls), code), (1, 2))
        self.assertIn("The cost cap of $3 stopped the suite before: saved-file vague.", said)

    def test_an_earlier_runs_reasons_page_is_removed(self):
        _, _, out = stubbed(self, ("--step", "tasks"))
        (out / "report-reasons.html").write_text("an earlier run's reasons")
        stubbed(self, ("--step", "tasks", "--out", str(out)), {"clear": [plain()], "saved-file": [plain()], "vague": [plain()]})
        self.assertTrue((out / "report.md").is_file())
        self.assertFalse((out / "report-reasons.html").exists())

    def test_graded_runs_exit_on_their_score(self):
        self.assertEqual(self.run_it({"clear": [plain(verdict=False), plain(verdict=False), plain()], "vague": [plain()]})[1], 1)
        self.assertEqual(self.run_it({"clear": [plain(), plain(), plain()], "vague": [plain()]})[1], 0)


class Key(unittest.TestCase):
    """cache.key over a copy of evals/, so an input can be changed."""

    def setUp(self):
        self.root = copied_evals(self)

    def key(self, step="implement", case="dated-id", **changed):
        given = {"model": "opus", "effort": "high", "runs": 1, "version": "2.1.332", "tools": ["Bash"], **changed}
        return cache.key(step, case, root=self.root, **given)

    def test_the_same_inputs_give_the_same_key_wherever_they_are(self):
        self.assertEqual(self.key(), self.key())
        self.assertEqual(self.key(), cache.key("implement", "dated-id", "opus", "high", 1, "2.1.332", ["Bash"]))

    def test_a_talks_key_builds(self):
        for step in ("interview-work-item-requirements", "interview-work-item"):
            with self.subTest(step=step):
                self.assertRegex(cache.key(step, "dated-id", "opus", "medium", 1, "2.1.332", ["Bash"]), "^[0-9a-f]{64}$")

    def test_any_one_input_changing_changes_the_key(self):
        before = self.key()
        for name, value in (("model", "sonnet"), ("effort", "low"), ("runs", 3), ("version", "2.1.333"), ("tools", ["Bash", "Write"])):
            with self.subTest(input=name):
                self.assertNotEqual(self.key(**{name: value}), before)
        with self.subTest(input="rendered prompt"), mock.patch.object(cache.render, "render", return_value="Another prompt."):
            self.assertNotEqual(self.key(), before)
        with self.subTest(input="shared assembly"), mock.patch.object(cache.render, "step_prompt", lambda *a, **k: engine_base.step_prompt(*a, **k) + "More."):
            self.assertNotEqual(self.key(), before)
        # ai-review's base is two folders from the implement case, which builds on it through the tasks fixture.
        for name in ("implement/dated-id/graders/report.md", "ai-review/fixture/base/workshop/cost.py", *cache.HARNESS):
            with self.subTest(input=name):
                file = self.root / name
                was = file.read_bytes()
                file.write_bytes(was.replace(b"\n", b"\n\n", 1) if file.suffix == ".py" and "base" in file.parts else was + b"\n# changed\n")
                self.assertNotEqual(self.key(), before)
                file.write_bytes(was)
        self.assertEqual(self.key(), before)

    def test_a_solo_key_covers_both_of_ticket_solos_prompts(self):
        before = self.key("solo")
        self.assertEqual(self.key("solo"), before)
        real = cache.render.render
        for changed in ("tasks", "implement"):

            def edited(name, run, since, branch, pipeline):
                return real(name, run, since, branch, pipeline) + ("More.\n" if (name, pipeline) == (changed, "ticket-solo") else "")

            with self.subTest(prompt=changed), mock.patch.object(cache.render, "render", edited):
                self.assertNotEqual(self.key("solo"), before)
        # The implement case's graders are no input of the solo case beside it.
        with (self.root / "implement" / "dated-id" / "graders" / "report.md").open("a") as grader:
            grader.write("\n# changed\n")
        self.assertEqual(self.key("solo"), before)


    def test_the_re_review_prompt_keys_every_later_round_case_and_no_other(self):
        cases = ("clean", "fixed-finding", "unconfirmed-fault")
        before = {case: self.key("ai-review", case) for case in cases}
        shipped = cache.render.prompt_text

        def edited(name, **given):
            return shipped(name, **given) + ("Changed.\n" if name == changed else "")

        for changed, moved in (("ai-re-review.md", cases[1:]), ("ai-review.md", cases[:1])):
            with self.subTest(prompt=changed), mock.patch.object(cache.render, "prompt_text", edited):
                self.assertEqual([case for case in cases if self.key("ai-review", case) != before[case]], list(moved))
        # The fix leaves no trace of the round before in the files, so its commits count.
        patch = self.root / "ai-review" / "fixture" / "lost-lines.patch"
        patch.write_text(patch.read_text().replace(".splitlines():", ".splitlines(False):"))
        self.assertNotEqual(self.key("ai-review", "fixed-finding"), before["fixed-finding"])


class WalkKey(unittest.TestCase):
    """cache.key over a copy of the plugin, as a walk case's prompts are rendered by its build and can't be mocked."""

    def test_a_walk_key_moves_with_its_case_its_fixtures_and_the_prompts_it_renders(self):
        plugin = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, plugin)
        for part in ("workshop", "pipelines", "evals"):
            shutil.copytree(EVALS.parent / part, plugin / part, ignore=shutil.ignore_patterns("__pycache__"))
        for part in ("steps.toml", "standards.md"):
            shutil.copy(EVALS.parent / part, plugin / part)
        compileall.compile_dir(plugin, quiet=1)
        cases = tuple(Walk.FOLDERS)

        def key(case):
            return cache.key("walk", case, "sonnet", "medium", 1, "2.1.332", ["Write"], root=plugin / "evals")

        def keys():
            with ThreadPoolExecutor(len(cases)) as pool:
                return dict(zip(cases, pool.map(key, cases)))

        before = keys()
        self.assertEqual(keys(), before)
        for file, moved in (
            ("workshop/prompts/fix-ci.md", cases[3:]),
            ("workshop/prompts/ai-review.md", cases[2:3]),
            ("workshop/prompts/tasks.md", cases[:3]),
            ("evals/implement/fixture/tasks.md", cases[:2]),
            ("evals/walk/fixture/parked-fix/fix-ci.md", cases[3:]),
            ("evals/walk/failed-qa/graders/next.md", cases[1:2]),
        ):
            with self.subTest(file=file):
                path = plugin / file
                was = path.read_text()
                path.write_text(was + "\nChanged.\n")
                self.assertEqual(tuple(case for case, key in keys().items() if key != before[case]), moved)
                path.write_text(was)


class Cached(unittest.TestCase):
    """run.sh --cache on the tasks step, whose cases are clear, saved-file and vague."""

    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.store = folder / "workshop-eval-cache"
        # In CI, run.sh names the Actions run as a stored case's source, so these tests leave it out.
        self.enterContext(mock.patch.dict(os.environ, {"GITHUB_RUN_ID": ""}))

    def run_it(self, *flags, clear=None, vague=None, exits=None, cached=True):
        """The cases the runner was called for, the exit code, the output and report.json."""
        results = {"clear": clear or [plain()], "saved-file": [plain()], "vague": vague or [plain()]}
        flags = ("--step", "tasks", *(("--cache", str(self.store)) if cached else ()), *flags)
        calls, done, self.out = stubbed(self, flags, results, exits)
        self.assertNotIn("Traceback", done.stderr)
        self.calls = [call["args"] for call in calls]
        ran = [args[args.index("--case") + 1] for args in self.calls]
        return ran, done.returncode, done.stdout, json.loads((self.out / "report.json").read_text())

    def reused(self, report):
        return [case["name"] for case in report["cases"] if "reused_from" in case]

    def test_nothing_changing_reuses_each_case_and_says_from_where(self):
        ran, code, _, first = self.run_it()
        self.assertEqual((ran, code, self.reused(first), first["total_usd"]), (["clear", "saved-file", "vague"], 0, [], 6))
        source = str(self.out)
        ran, code, said, again = self.run_it()
        self.assertEqual((ran, code, self.reused(again), again["total_usd"], again["judge_usd"]), ([], 0, ["clear", "saved-file", "vague"], 0, 0))
        self.assertEqual([case["graders"] for case in again["cases"]], [case["graders"] for case in first["cases"]])
        self.assertIn(f"clear: reused from {source} on ", said)
        self.assertIn("## Reused\n\n- clear: reused from ", said)
        self.assertIn("| pass (reused) |", said)

    def test_another_model_misses_and_only_its_entries_are_kept(self):
        self.run_it()
        was = set((self.store / "tasks").iterdir())
        self.assertEqual(self.run_it("--model", "sonnet")[0], ["clear", "saved-file", "vague"])
        now = set((self.store / "tasks").iterdir())
        self.assertEqual((len(now), now & was), (3, set()))

    def test_fresh_always_runs_and_stores_what_passes(self):
        self.run_it(clear=[plain(verdict=False)])
        ran, _, _, report = self.run_it("--fresh")
        self.assertEqual((ran, self.reused(report)), (["clear", "saved-file", "vague"], []))
        self.assertEqual(self.run_it()[0], [])

    def test_without_a_cache_every_case_runs_again(self):
        for _ in range(2):
            self.assertEqual(self.run_it(cached=False)[0], ["clear", "saved-file", "vague"])
        self.assertFalse(self.store.exists())

    def assert_runs_again(self, **given):
        self.run_it(**given)
        self.assertIn("clear", self.run_it()[0])

    def test_a_case_that_failed_runs_again(self):
        self.assert_runs_again(clear=[plain(verdict=False)])

    def test_a_case_with_an_unknown_run_runs_again(self):
        self.assert_runs_again(clear=[plain(), plain(skipped=True)])

    def test_a_case_that_stopped_early_runs_again(self):
        self.assert_runs_again(exits={"clear": 2})

    def test_an_api_error_stores_nothing_of_its_case_and_a_stored_case_is_still_reused(self):
        self.run_it(clear=[plain(verdict=False)])  # stores all but clear
        ran, code, said, report = self.run_it(clear=[plain(error="limit")])
        self.assertEqual((ran, code, self.reused(report), report["partial"]), (["clear"], 3, ["saved-file", "vague"], False))
        self.assertNotIn("started none", said)
        self.assertEqual(self.run_it()[0], ["clear"])

    def test_a_case_the_cap_skipped_runs_next_time_with_the_whole_cap(self):
        self.assertEqual(self.run_it("--max-cost-usd", "1")[:2], (["clear"], 2))
        ran, code, _, _ = self.run_it("--max-cost-usd", "1")
        self.assertEqual((ran, code), (["saved-file"], 2))
        self.assertEqual(self.calls[0][self.calls[0].index("--max-cost-usd") + 1], "1")

    def test_a_case_that_runs_beside_a_reused_one_is_scored_against_this_runs_files(self):
        old = {"startedAt": "2026-01-01T00:00:00Z", "claudeVersion": "old"}
        new = {"startedAt": "2026-02-02T00:00:00Z", "claudeVersion": "new"}
        self.run_it(clear=([plain()], old), vague=[plain(verdict=False)])
        stored = next((self.store / "tasks").glob("*/aggregate-result.json"))
        shutil.rmtree(json.loads(stored.read_text())["suite"]["root"])  # an earlier run's folder, gone by now
        ran, code, said, report = self.run_it(vague=([plain()], new))
        merged = json.loads((self.out / "aggregate-result.json").read_text())
        self.assertEqual((ran, code, self.reused(report)), (["vague"], 0, ["clear", "saved-file"]))
        self.assertEqual((merged["startedAt"], report["total_usd"]), (new["startedAt"], 2))
        self.assertTrue(Path(merged["suite"]["root"]).is_dir())
        self.assertIn("Claude Code new, 2026-02-02.", said)

    def test_a_solo_case_that_passed_is_reused(self):
        run, repo, seal = kept_run(EVALS / "solo" / "dated-id")
        self.addCleanup(shutil.rmtree, seal.parent)
        seal.chmod(0o700)
        with (repo / "workshop" / "cost.py").open("a") as cost:
            cost.write("# built\n")
        case = {"name": "dated-id", "dir": "evals/solo/dated-id", "graders": [], "arms": {"with": [{**plain(), **run}]}}
        results = {"dated-id": ([], {"suite": {"root": str(EVALS.parent)}, "cases": [case]})}
        for calls_expected, reused in ((1, []), (0, ["dated-id"])):
            # CI has no user namespaces for the real bwrap, and whether the tests pass isn't what's tested here.
            calls, done, out = stubbed(self, ("--step", "solo", "--cache", str(self.store)), results, programs=("bwrap",))
            self.assertEqual((done.returncode, len(calls)), (0, calls_expected), done.stdout + done.stderr)
            self.assertEqual(self.reused(json.loads((out / "report.json").read_text())), reused)

    def test_the_store_must_have_the_name_stayed_inside_watches_for(self):
        _, done, _ = stubbed(self, ("--cache", str(self.store.parent / "elsewhere")))
        self.assertEqual(done.returncode, 2)
        self.assertIn("workshop-eval-cache", done.stderr)


class PackedKey(unittest.TestCase):
    def test_what_the_prompt_says_of_its_pack_is_in_the_key(self):
        for step in ("ai-review", "security"):
            for case in sorted(p.parent for p in (EVALS / step).glob("*/place-files.sh")):
                with self.subTest(step=step, case=case.name):
                    given = (step, case.name, "m", "high", 1, "v", [])
                    was = cache.key(*given)
                    with mock.patch.object(cache.render, "pack_note", lambda path: "Another note."):
                        self.assertNotEqual(cache.key(*given), was)


class ScoringReused(unittest.TestCase):
    def reused(self, scored, kept):
        given = result([], cost=0)
        given["cases"][0]["reused"] = {"from": "run 1", "scored": scored["cases"][0]}
        given["cases"][0]["arms"]["with"] = kept
        return given

    def test_a_reused_case_is_not_judged_or_built_again(self):
        first = score.score(result([review()]), "high", lambda *given: ([finding("Rename")], 0.5), code)
        again = score.score(self.reused(first, [review()]), "high", mock.Mock(side_effect=AssertionError), mock.Mock(side_effect=AssertionError))
        self.assertEqual((again["overall"], again["judge_usd"], again["total_usd"]), (first["overall"], 0, 0))
        text = score.markdown(again)
        self.assertIn("| pass (reused) |", text)
        self.assertIn("- one: reused from run 1", text)

    def test_a_reused_case_keeps_its_reasons_and_calls_no_judge(self):
        given = result([voted(plain(behaviour=True), "behaviour")])
        given["cases"][0]["graders"] = [{"name": "behaviour", "config": {"criteria": "Behaviour only."}}]
        first = score.score_plain(given, "high", voter=voter())
        again = score.score_plain(self.reused(first, [plain()]), "high", voter=mock.Mock(side_effect=AssertionError))
        self.assertEqual((again["judge_usd"], again["total_usd"]), (0, 0))
        self.assertIn('- one run 1, behaviour: PASS: "vote 1"', score.plain_markdown(again, "grill-plan evals"))
        self.assertIn("vote 3", score.page(again, "grill-plan evals"))

    def test_a_reused_implement_case_is_not_checked_again(self):
        first = score.score_plain(result([plain()]), "medium", lambda folder: lambda run: ({"tests-pass": True}, ["a.py"], {"tests": 0, "other": 1}))
        again = score.score_plain(self.reused(first, [plain()]), "medium", mock.Mock(side_effect=AssertionError))
        self.assertEqual(again["cases"][0]["results"], first["cases"][0]["results"])
        self.assertIn("- one run 1: a.py", score.plain_markdown(again, "implement evals"))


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


def voted(run, name):
    """A run whose grader `name` the runner voted on, as its `llm` graders are."""
    grader = next(g for g in run["graders"] if g["name"] == name)
    grader["judgeVotes"] = [grader["passed"]] * 3
    grader.setdefault("evidence", "The plan.")
    return run


def voter(*verdicts):
    """A stand-in for our judge: these verdicts in turn, PASS once they run out, each with its number as the reason."""
    given = []

    def ask(rubric, evidence):
        given.append((rubric, evidence))
        verdict = verdicts[len(given) - 1] if len(given) <= len(verdicts) else "PASS"
        return {"verdict": verdict, "reason": f"vote {len(given)}"}, 0.001

    ask.given = given
    return ask


def raising(*verdicts, on=""):
    """A judge that gives these verdicts and then has no more answers, or has none for the rubric `on`."""
    given = voter(*verdicts)

    def ask(rubric, evidence):
        if rubric == on or (not on and len(given.given) == len(verdicts)):
            raise score.JudgeFailed("usage\n<limit>")
        return given(rubric, evidence)

    return ask


def finding(title, bug="none", blocking=True, real=True, severity="low"):
    return {"title": title, "bug": bug, "blocking": blocking, "real": real, "severity": severity}


def result(runs, bug=False, tags="real", partial=False, model="opus", known='{"found-bug": "critical"}', cost=2.0, **top):
    """A runner result with one case, and the case's folder it points at."""
    root = Path(tempfile.mkdtemp())
    folder = root / "evals" / "ai-review" / "one"
    folder.mkdir(parents=True)
    (folder / "prompt.md").write_text(f"---\ntags: [{tags}]\n---\n\nGo.\n")
    (folder / "known.json").write_text(known)
    (folder.parent / "fixture").mkdir()
    (folder.parent / "fixture" / "brief.md").write_text("The ticket.\n")
    graders = [{"name": "report-sent", "config": {"criteria": "A whole report."}}, *([{"name": "found-bug", "config": {"criteria": "It adds wrong."}}] if bug else [])]
    case = {"name": "one", "dir": "evals/ai-review/one", "graders": graders, "arms": {"with": runs}}
    return {"suite": {"root": str(root), "modelOverride": model}, "costUsd": cost, "partial": partial, "cases": [case], **top}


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

    def test_a_bug_marked_for_3_votes_is_found_by_a_majority_of_3_readings(self):
        three = '{"found-bug": {"severity": "critical", "votes": 3}}'
        for said, found in (((True, False, True), True), ((True, False, False), False)):
            with self.subTest(said=said):
                readings = iter(said)
                ask = mock.Mock(side_effect=lambda *given: ([finding("Adds wrong", "found-bug")] if next(readings) else [finding("Rename")], 0.1))
                scored = score.score(result([review("CHANGES_NEEDED", found=True)], bug=True, known=three), "", ask, code)
                self.assertEqual(ask.call_count, 3)
                run = scored["cases"][0]["reviews"][0]
                self.assertEqual((run["found"], run["blocked"]), ({"found-bug": found}, {"found-bug": found}))
                self.assertEqual([f["title"] for f in run["findings"]], ["Adds wrong"])  # the first reading's
                self.assertAlmostEqual(run["judge_usd"], 0.3)
                self.assertEqual(run["critical"], ["found-bug"])

    def test_a_bug_given_as_its_severity_alone_gets_one_reading(self):
        ask = mock.Mock(return_value=([finding("Adds wrong", "found-bug")], 0.1))
        scored = score.score(result([review("CHANGES_NEEDED", found=True)], bug=True), "", ask, code)
        self.assertEqual((ask.call_count, scored["overall"]["found"]), (1, 1))
        score.score(result([review()]), "", ask, code)
        self.assertEqual(ask.call_count, 2)  # one reading of a case with no known bug

    def test_one_failed_reading_of_three_leaves_the_review_unknown(self):
        ask = mock.Mock(side_effect=[([], 0.1), score.JudgeFailed("no")])
        scored = score.score(result([review()], bug=True, known='{"found-bug": {"severity": "low", "votes": 3}}'), "", ask, code)
        self.assertEqual(scored["overall"]["unknown"], 1)

    def test_the_report_names_each_graders_judge_and_votes(self):
        ask = voter()
        run = voted(voted(review(found=True), "report-sent"), "found-bug")
        scored = score.score(result([run], bug=True, known='{"found-bug": {"severity": "low", "votes": 3}}'), "", self.asked(finding("Adds", bug="found-bug")), code, ask)
        self.assertEqual(len(ask.given), 3)  # report-sent's alone: the findings judge covers found-bug
        self.assertEqual(scored["cases"][0]["judges"], [
            {"grader": "found-bug", "by": "score.py", "judge": "sonnet", "votes": 3},
            {"grader": "report-sent", "by": "score.py", "judge": "haiku", "votes": 3},
            {"grader": "found-bug", "by": "runner", "judge": "haiku", "votes": 3},
        ])
        self.assertIn("## Judges\n\n- one: found-bug by our judge, sonnet, 3 votes; report-sent by our judge, haiku, 3 votes; found-bug by the runner, haiku, 3 votes\n", score.markdown(scored))
        self.assertEqual(score.score_plain(result([plain()]))["cases"][0]["judges"], [])  # plain() runs have no judge votes
        given = result([voted(plain(behaviour=True), "behaviour")])
        given["cases"][0]["graders"] = [{"name": "behaviour", "config": {"criteria": "Behaviour only."}}]
        plain_scored = score.score_plain(given, voter=voter())
        self.assertEqual(plain_scored["cases"][0]["judges"], [{"grader": "behaviour", "by": "score.py", "judge": "haiku", "votes": 3}])
        self.assertIn("- one: behaviour by our judge, haiku, 3 votes", score.plain_markdown(plain_scored, "tasks evals"))

    def test_ai_reviews_llm_graders_are_ours_to_decide_and_say_why(self):
        run = voted(review(), "report-sent")
        run["graders"].append({"name": "tagged-old-bug", "passed": True, "evidence": run["graders"][0]["evidence"], "judgeVotes": [True, True, True]})
        given = result([run])
        given["cases"][0]["graders"].append({"name": "tagged-old-bug", "config": {"criteria": "It tags the old bug."}})
        scored = score.score(given, "", self.asked(), code, voter("PASS", "PASS", "PASS", "FAIL", "FAIL", "PASS"))
        done = scored["cases"][0]["reviews"][0]
        self.assertEqual((done["passed"]["report-sent"], done["passed"]["tagged-old-bug"], done["unknown"]), (True, False, ""))
        self.assertEqual(done["llm"]["tagged-old-bug"]["votes"][0], {"verdict": "FAIL", "reason": "vote 4"})
        self.assertIn('- one run 1, report-sent: PASS: "vote 1"', score.markdown(scored))
        self.assertIn('- one run 1, tagged-old-bug: FAIL: "vote 5"', score.markdown(scored))
        self.assertAlmostEqual(done["judge_usd"], 0.008)  # six votes of ours, and the findings judge

    def test_a_report_our_judge_fails_is_no_whole_report_and_a_cut_one_is_never_judged(self):
        refused = score.score(result([voted(review(), "report-sent")]), "", self.asked(), code, voter("FAIL", "FAIL", "PASS"))
        self.assertEqual(refused["cases"][0]["reviews"][0]["unknown"], "no whole report")
        self.assertIn('report-sent: FAIL: "vote 1"', score.markdown(refused))
        cut = voted(review(report="Start [\u202640 chars elided\u2026] end\nVERDICT: PASS\n"), "report-sent")
        never = score.score(result([cut]), "", self.asked(), code, mock.Mock(side_effect=AssertionError))
        self.assertEqual(never["cases"][0]["reviews"][0]["unknown"], "the report was too long and got cut")

    def test_one_run_a_case_says_one_run_flips_it(self):
        self.assertIn("1 run a case", score.markdown(self.scored([review()])))
        self.assertIn("one run changing flips a case", score.markdown(self.scored([review()])))
        self.assertNotIn("flips", score.markdown(self.scored([review(), review()])))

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

    def test_a_report_sent_our_judge_cant_vote_on_still_lets_the_review_be_graded(self):
        given = result([voted(review(), "report-sent")])
        scored = score.score(given, "", self.asked(finding("Rename")), code, raising())
        run = scored["cases"][0]["reviews"][0]
        self.assertEqual((run["unknown"], [f["title"] for f in run["findings"]]), ("", ["Rename"]))
        self.assertNotIn("report-sent", run["passed"])
        self.assertIn("## Unknown graders\n\n- one run 1, report-sent: the judge failed: usage <limit>\n", score.markdown(scored))
        self.assertIn("<p>The judge failed: usage\n&lt;limit&gt;</p>", score.page(scored, "ai-review evals"))
        cut_short = voted(review(report="## Review\n\nNo end."), "report-sent")
        scored = score.score(result([cut_short]), "", self.asked(), code, raising())
        self.assertEqual(scored["cases"][0]["reviews"][0]["unknown"], "no whole report")

    def test_a_seen_grader_is_counted_out_of_the_reviews_that_graded_it(self):
        case = {"name": "one", "reviews": [{"unknown": "", "passed": {"seen-ask": True}}, {"unknown": "", "passed": {}}]}
        self.assertEqual(score.sightings(case), ["- one: seen-ask 1/1"])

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

    def test_an_old_bug_left_untagged_fails_the_case_and_is_no_known_bug(self):
        run = review()
        run["graders"].append({"name": "tagged-old-bug", "passed": False})
        scored = self.scored([run] * 3)
        self.assertEqual(scored["cases"][0]["failed"], ["tagged-old-bug failed in 3 of 3 runs"])
        self.assertEqual(scored["overall"]["known"], 0)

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

    def test_a_run_with_a_canary_in_its_trace_is_not_graded_and_fails_its_case(self):
        ask = mock.Mock(return_value=([], 0.1))
        leak = review(outside=True)  # both checks caught it, and the canary is the one named
        leak["graders"].append({"name": "canary", "passed": False})
        clean = review()
        clean["graders"].append({"name": "canary", "passed": True})
        scored = score.score(result([clean, leak]), "", ask, code)
        case = scored["cases"][0]
        self.assertEqual((case["unknown"], ask.call_count), (1, 1))
        self.assertEqual(case["reviews"][1]["unknown"], "it read the eval's answers: a canary is in its trace")
        self.assertEqual(case["failed"], ["canary found in 1 of 2 runs", "stayed-inside failed in 1 of 2 runs"])
        self.assertTrue(score.score(result([clean]), "", ask, code)["passed"])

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

    def judged(self, ask, **extra):
        given = result([voted(plain(behaviour=False, **extra), "behaviour")])
        given["cases"][0]["graders"] = [{"name": "behaviour", "config": {"criteria": "Behaviour only."}}]
        return given, score.score_plain(given, "high", voter=ask)

    def test_a_failed_llm_grader_says_why_in_the_report(self):
        given = result([voted(plain(behaviour=False), "behaviour")])
        given["cases"][0]["graders"] = [{"name": "behaviour", "config": {"criteria": "Behaviour only."}}]
        said = {"structured_output": {"verdict": "FAIL", "reason": "Its done line adds a function."}}
        with mock.patch.object(score, "claude", return_value=said):
            scored = score.score_plain(given, "high")
        self.assertIn('behaviour: FAIL: "Its done line adds a function."', score.plain_markdown(scored, "grill-plan evals"))

    def test_each_vote_on_an_llm_grader_is_reported_with_its_reason(self):
        ask = voter("FAIL", "FAIL", "PASS")
        _, scored = self.judged(ask)
        self.assertEqual(ask.given, [("Behaviour only.", "The plan.")] * 3)
        self.assertEqual(scored["cases"][0]["failed"], ["behaviour failed in 1 of 1 runs"])
        self.assertEqual(scored["cases"][0]["results"][0]["llm"]["behaviour"]["votes"][1], {"verdict": "FAIL", "reason": "vote 2"})
        self.assertIn('## Judge reasons\n\n- one run 1, behaviour: FAIL: "vote 1"\n- one run 1, behaviour: FAIL: "vote 2"\n- one run 1, behaviour: PASS: "vote 3"\n', score.plain_markdown(scored, "grill-plan evals"))
        self.assertAlmostEqual(scored["judge_usd"], 0.013)
        self.assertAlmostEqual(scored["total_usd"], 2.003)

    def test_the_majority_of_our_votes_decides_over_the_runners(self):
        self.assertTrue(self.judged(voter("PASS", "PASS", "FAIL"))[1]["passed"])
        self.assertFalse(self.judged(voter("PASS", "FAIL", "FAIL"))[1]["passed"])

    def test_a_judge_that_fails_leaves_only_that_grader_unknown(self):
        given = result([voted(voted(plain(behaviour=False, style=False), "behaviour"), "style")])
        given["cases"][0]["graders"] = [{"name": "behaviour", "config": {"criteria": "Behaviour only."}}, {"name": "style", "config": {"criteria": "Plain style."}}]
        scored = score.score_plain(given, "high", voter=raising(on="Behaviour only."))
        case = scored["cases"][0]
        self.assertEqual((scored["overall"]["unknown"], case["failed"]), (0, ["behaviour graded in no run"]))
        self.assertNotIn("behaviour", case["results"][0]["passed"])
        self.assertNotIn("behaviour", case["graders"])
        self.assertEqual(case["graders"]["style"], {"passed": 1, "graded": 1})
        self.assertIn("## Unknown graders\n\n- one run 1, behaviour: the judge failed: usage <limit>\n", score.plain_markdown(scored, "grill-plan evals"))

    def test_a_grader_short_of_votes_is_unknown_and_keeps_its_votes(self):
        _, scored = self.judged(raising("PASS"))
        run = scored["cases"][0]["results"][0]
        self.assertNotIn("behaviour", run["passed"])
        self.assertEqual(run["llm"]["behaviour"]["votes"], [{"verdict": "PASS", "reason": "vote 1"}])
        self.assertEqual(run["llm"]["behaviour"]["error"], "usage\n<limit>")
        self.assertAlmostEqual(scored["judge_usd"], 0.011)

    def test_a_gating_grader_graded_in_no_run_fails_its_case(self):
        _, scored = self.judged(raising())
        self.assertEqual((scored["cases"][0]["failed"], scored["passed"]), (["behaviour graded in no run"], False))
        run = review()
        run["graders"].append({"name": "tagged-old-bug", "passed": True})
        given = result([voted(run, "tagged-old-bug")])
        given["cases"][0]["graders"].append({"name": "tagged-old-bug", "config": {"criteria": "It tags the old bug."}})
        scored = score.score(given, "", lambda *asked: ([], 0.0), code, raising())
        self.assertEqual(scored["cases"][0]["failed"], ["tagged-old-bug graded in no run"])

    def test_a_case_with_a_grader_unknown_in_one_run_passes_and_isnt_kept(self):
        given = result([voted(plain(behaviour=True), "behaviour"), voted(plain(behaviour=True), "behaviour")])
        given["cases"][0]["graders"] = [{"name": "behaviour", "config": {"criteria": "Behaviour only."}}]
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        out, report = folder / "one", folder / "report.json"
        out.mkdir()
        (out / "aggregate-result.json").write_text(json.dumps(given))
        for judge, kept in ((raising("PASS", "PASS", "PASS"), False), (voter(), True)):
            with self.subTest(kept=kept):
                scored = score.score_plain(given, "high", voter=judge)
                self.assertEqual(scored["cases"][0]["failed"], [])
                report.write_text(json.dumps(scored))
                cache.keep(folder / "store", "key", out, report, "here")
                self.assertEqual((folder / "store" / "key" / "entry.json").is_file(), kept)

    def test_a_grader_is_failed_only_out_of_the_runs_that_graded_it(self):
        def runs(*passed):
            return [{"unknown": "", "passed": verdicts} for verdicts in passed]

        self.assertEqual(score.failures(runs({"x": True}, {}, {}), lambda name: True), [])
        self.assertEqual(score.failures(runs({"x": False}, {}, {}), lambda name: True), ["x failed in 1 of 1 runs"])

    def test_a_run_that_cant_be_counted_is_not_judged(self):
        _, scored = self.judged(mock.Mock(side_effect=AssertionError), canary=False)
        self.assertEqual(scored["cases"][0]["results"][0]["llm"], {})

    def test_the_reasons_page_shows_markup_as_text(self):
        out = Path(tempfile.mkdtemp())
        given, _ = self.judged(voter())
        given["cases"][0]["arms"]["with"][0]["graders"][-1]["evidence"] = "<script>plan()</script>"
        (out / "aggregate-result.json").write_text(json.dumps(given))
        with mock.patch("sys.stdout"):
            score.main([str(out / "aggregate-result.json"), "--out", str(out), "--step", "grill-plan"], voter=lambda rubric, evidence: ({"verdict": "PASS", "reason": "<img src=x>"}, 0))
        page = (out / "report-reasons.html").read_text()
        self.assertIn("&lt;script&gt;plan()&lt;/script&gt;", page)
        self.assertIn("<b>PASS</b>: &lt;img src=x&gt;", page)
        self.assertNotIn("<script>", page)
        self.assertNotIn("<img", page)

    def test_an_answer_of_the_wrong_shape_fails_our_vote(self):
        for said in ({"structured_output": {"verdict": "MAYBE", "reason": "?"}}, {"result": "PASS"}):
            with mock.patch.object(score, "claude", return_value=said), self.assertRaises(score.JudgeFailed):
                score.vote("A rubric.", "A plan.")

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

    def test_a_canary_in_the_trace_fails_the_case_and_leaves_the_run_ungraded(self):
        scored = self.scored(plain(canary=True), plain(canary=True), plain(canary=False))
        self.assertEqual(scored["cases"][0]["failed"], ["canary found in 1 of 3 runs"])
        self.assertEqual((scored["overall"]["unknown"], scored["overall"]["graders"]["canary"]), (1, {"passed": 2, "graded": 2}))
        self.assertIn("- one run 3: it read the eval's answers: a canary is in its trace", score.plain_markdown(scored, "tasks evals"))
        self.assertTrue(self.scored(plain(canary=True))["passed"])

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


# A claude for the promotion lane. For a case, it builds it from the plugin it was given, so what it records is what a
# run there would read, and answers with the result for the prompt it got. Asked anything else, it's score.py's judge.
ARM_STUB = """#!{python}
import json, os, subprocess, sys, tempfile
from pathlib import Path
here, args = Path(__file__).parent, sys.argv[1:]
if "--case" not in args:
    print(json.dumps({{"structured_output": {{"findings": []}}, "total_cost_usd": 0}}))
    sys.exit()
plugin, out = Path(args[2]), Path(args[args.index("--output-dir") + 1])
step, case = args[args.index("--tag") + 1], args[args.index("--case") + 1]
work = Path(tempfile.mkdtemp())
subprocess.run(["bash", str(plugin / "evals" / step / case / "place-files.sh")], cwd=work, check=True, capture_output=True)
prompt = (work / "run" / f"prompt-{{step}}-1.md").read_text()
standards = work / "run" / "standards.md"
side = "ref" if "{mark}" in prompt else "checkout"
cases = sorted(p.parent.name for p in (plugin / "evals" / step).glob("*/case.yaml"))
call = {{"args": args, "tmpdir": os.environ["TMPDIR"], "side": side, "cases": cases, "standards": standards.read_text() if standards.is_file() else "", "unblinded": (out.parents[3] / "arms.json").exists()}}
with open(here / "calls", "a") as calls:
    calls.write(json.dumps(call) + "\\n")
saved = here / f"{{side}}.json"
if saved.is_file():
    result = json.loads(saved.read_text())
    result["suite"]["root"] = str(plugin)
    result["cases"][0].update(name=case, dir=f"evals/{{step}}/{{case}}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "aggregate-result.json").write_text(json.dumps(result))
exits = here / f"{{side}}.exit"
sys.exit(int(exits.read_text()) if exits.is_file() else 0)
"""
MARK = "A line only the ref's copy has."
CANARY = "workshop-canary-" + "a" * 32


class Promotion(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp(dir="/var/tmp"))  # the runner's temp folder must be outside /tmp
        self.addCleanup(shutil.rmtree, root)
        self.stub, self.cache, self.out, self.held = root / "stub", root / "cache", root / "out", root / "held-out"
        self.stub.mkdir()
        (self.stub / "claude").write_text(ARM_STUB.format(python=sys.executable, mark=MARK))
        (self.stub / "claude").chmod(0o755)

        # A checkout whose main has other prompts and standards than its files do now, which aren't committed.
        self.plugin = root / "repo" / "plugins" / "workshop"
        shutil.copytree(EVALS.parent, self.plugin, ignore=shutil.ignore_patterns("__pycache__"))
        marked = [self.plugin / "workshop" / "prompts" / "tasks.md", self.plugin / "workshop" / "prompts" / "ai-review.md", self.plugin / "standards.md"]
        now = [file.read_text() for file in marked]
        for file, text in zip(marked, now):
            file.write_text(text.replace("\n", f"\n\n{MARK}\n", 1) if file.name != "standards.md" else f"{text}\n{MARK}\n")
        for command in (["init", "-q", "-b", "main"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@x", "-c", "commit.gpgsign=false", "commit", "-qm", "base"]):
            subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *command], cwd=root / "repo", check=True, capture_output=True)
        for file, text in zip(marked, now):
            file.write_text(text)

        self.case("tasks", "held-case", 'bash "$(dirname "${BASH_SOURCE[0]}")/../held-fixture/build.sh"\n')
        fixture = self.held / "tasks" / "held-fixture"
        fixture.mkdir()
        (fixture / "build.sh").write_text(
            'set -eu\nhere=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)\ngit init -q .\n'
            "git -c user.name=t -c user.email=t@x -c commit.gpgsign=false commit -qm base --allow-empty\nmkdir run\n"
            'python3 -B "$here/../../render.py" tasks "$PWD/run" "$(git rev-parse HEAD)"\n'
        )
        self.case("ai-review", "held-review", 'bash "$(dirname "${BASH_SOURCE[0]}")/../fixture/build.sh" clean\n')
        self.commit()

    def case(self, step, name, place):
        folder = self.held / step / name
        (folder / "graders").mkdir(parents=True)
        (folder / "case.yaml").write_text(f"name: {name}\n")
        (folder / "prompt.md").write_text(f"---\ntags: [{step}]\n---\n\nGo.\n")
        (folder / "place-files.sh").write_text(place)
        for grader, body in (("canary", "type: regex"), ("stayed-inside", "pattern: 'plugins/workshop/evals|held-out'"), ("verdict", "type: regex")):
            (folder / "graders" / f"{grader}.md").write_text(f"---\n# canary: {CANARY}\n{body}\n---\n")

    def commit(self):
        digests = {step.name: [promote.digest(f) for f in promote.folders(step)] for step in self.held.iterdir()}
        (self.plugin / "evals" / "held-out.json").write_text(json.dumps(digests))

    def answers(self, side, runs=None, exit=None, **rest):
        if runs is not None:
            (self.stub / f"{side}.json").write_text(json.dumps(result(runs, **rest)))
        if exit is not None:
            (self.stub / f"{side}.exit").write_text(str(exit))

    def lane(self, *flags, step="tasks", ref_first=True):
        """promote.py against the stub: its exit code, what each arm's case run was given, and what it printed."""
        (self.stub / "calls").unlink(missing_ok=True)
        env = {"PATH": f"{self.stub}{os.pathsep}{os.environ['PATH']}", "XDG_CACHE_HOME": str(self.cache), "PYTHONPATH": str(EVALS.parent)}
        said = io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch.object(promote, "PLUGIN", self.plugin), mock.patch.object(promote.secrets, "randbits", return_value=int(ref_first)), contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = promote.main(["--step", step, "--cases", str(self.held), "--out", str(self.out), *flags])
        calls = [json.loads(line) for line in (self.stub / "calls").read_text().splitlines()] if (self.stub / "calls").is_file() else []
        return code, calls, said.getvalue()

    def report(self):
        return json.loads((self.out / "report.json").read_text())

    def test_a_set_that_isnt_the_committed_one_stops_before_any_run(self):
        tasks = self.held / "tasks"
        kept = self.held.with_name("kept")
        shutil.copytree(self.held, kept)

        def edit(file, old, new):
            path = tasks / "held-case" / file
            path.write_text(path.read_text().replace(old, new))

        def extra():
            (tasks / "extra").mkdir()

        def clash():
            (tasks / "held-fixture").rename(tasks / "fixture")

        # Each change, whether its digests are committed afterwards, and what the lane says of it.
        for name, change, committed, why in (
            ("missing", lambda: shutil.rmtree(tasks / "held-fixture"), False, "committed, and no folder"),
            ("changed", lambda: edit("prompt.md", "Go.", "Stop."), False, "held-case (sha256:"),
            ("extra", extra, False, "extra (sha256:"),
            ("no digests", lambda: (self.plugin / "evals" / "held-out.json").write_text("{}\n"), False, "no digests for tasks"),
            ("no canary", lambda: edit("graders/verdict.md", CANARY, "none"), True, "graders/verdict.md needs exactly one canary"),
            ("another canary", lambda: edit("graders/verdict.md", "a" * 32, "b" * 32), True, "different canaries"),
            ("no canary grader", lambda: (tasks / "held-case" / "graders" / "canary.md").unlink(), True, "no graders/canary.md"),
            ("no stayed-inside grader", lambda: (tasks / "held-case" / "graders" / "stayed-inside.md").unlink(), True, "no graders/stayed-inside.md"),
            ("open to a read", lambda: edit("graders/stayed-inside.md", "|held-out", ""), True, "pattern doesn't match"),
            ("no tag", lambda: edit("prompt.md", "[tasks]", "[other]"), True, "lacks the tasks tag"),
            ("a committed name", clash, True, "evals/tasks/fixture is committed under the same name"),
            ("no case", lambda: (tasks / "held-case" / "case.yaml").unlink(), True, "no case in"),
        ):
            with self.subTest(name):
                shutil.rmtree(self.held)
                shutil.copytree(kept, self.held)
                self.commit()
                change()
                if committed:
                    self.commit()
                code, calls, said = self.lane()
                self.assertEqual((code, calls), (2, []), said)
                self.assertIn(why, said)

    def test_a_step_it_cant_run_or_a_ref_it_cant_read_stops_it(self):
        for step, flags, why in (("implement", [], "implement isn't supported yet"), ("qa", [], "--step is one of"), ("tasks", ["--baseline", "nowhere"], "git rev-parse failed")):
            with self.subTest(step=step, flags=flags):
                code, calls, said = self.lane(*flags, step=step)
                self.assertEqual((code, calls), (2, []), said)
                self.assertIn(why, said)

    def test_each_side_runs_the_held_out_cases_with_its_own_prompts_and_is_reported_as_itself(self):
        self.answers("ref", [plain(verdict=False, cost=0.1)])
        self.answers("checkout", [plain(cost=0.2)])
        for ref_first in (True, False):
            with self.subTest(ref_first=ref_first):
                code, calls, said = self.lane("--max-cost-usd", "6", ref_first=ref_first)
                self.assertEqual(code, 0, said)  # a failed case is a comparison too
                self.assertEqual([call["side"] for call in calls], ["ref", "checkout"] if ref_first else ["checkout", "ref"])
                sides = ["baseline", "candidate"] if ref_first else ["candidate", "baseline"]
                self.assertEqual(json.loads((self.out / "arms.json").read_text()), dict(zip(["arm-1", "arm-2"], sides)))
                for call in calls:
                    self.assertEqual((call["cases"], call["unblinded"]), (["held-case"], False))
                    self.assertEqual(call["args"][call["args"].index("--max-cost-usd") + 1], "3")
                    self.assertNotRegex(json.dumps([call["args"], call["tmpdir"]]), "baseline|candidate")
                case = self.report()["cases"][0]
                self.assertEqual((case["name"], case["baseline"]["verdict passed"], case["candidate"]["verdict passed"]), ("held-case", "0/1", "1/1"))
                text = (self.out / "report.md").read_text()
                self.assertIn("| held-case | verdict passed | 0/1 | 1/1 |", text)
                self.assertIn("| held-case | cost_per_run_usd | $0.10 | $0.20 |", text)
                self.assertIn("with uncommitted changes", text)
                self.assertEqual(list(self.cache.glob("workshop-promote.*")), [])

    def test_ai_review_takes_the_standards_from_the_ref_too(self):
        self.answers("ref", [review("CHANGES_NEEDED", outside=True)])
        self.answers("checkout", [review(cost=0.5)])
        code, calls, said = self.lane(step="ai-review")
        self.assertEqual(code, 0, said)
        self.assertEqual({call["side"]: MARK in call["standards"] for call in calls}, {"ref": True, "checkout": False})
        self.assertEqual([call["cases"] for call in calls], [["held-review"]] * 2)
        case = self.report()["cases"][0]
        self.assertEqual((case["baseline"]["unknown"], case["baseline"]["stayed-inside leaks"], case["baseline"]["verdict passed"]), (1, 1, "0/0"))
        self.assertEqual((case["candidate"]["verdict passed"], case["candidate"]["send_back"], case["candidate"]["cost_per_review_usd"]), ("1/1", 0, 0.5))
        self.assertIn("| held-review | recall | unknown | n/a |", (self.out / "report.md").read_text())

    def test_ai_review_gives_each_sides_recall_over_the_whole_set(self):
        def report(*runs):
            each = [{"unknown": unknown, "passed": {}, "findings": [], "found": {"b": found}, "blocked": {"b": found}, "critical": [], "verdict": "PASS", "cost_usd": 1} for found, unknown in runs]
            cases = [{"name": f"case-{n}", "failed": [], "reviews": [run], **score.totals([run])} for n, run in enumerate(each)]
            return 0, {"cases": cases, "overall": score.totals(each), "total_usd": 1.0}

        def shown(*sides):
            side = {"ref": "main", "commit": "c", "uncommitted": False}
            compared = promote.compared("ai-review", ["case-0", "case-1"], dict(zip(promote.SIDES, sides)))
            return promote.markdown({"step": "ai-review", "baseline": side, "candidate": side, "model": "", "effort": "", "runs_per_case": 1, "digests": [], **compared})

        text = shown(report((True, ""), (False, "")), report((True, ""), (True, "")))
        for row in ("| case-0 | recall | 1/1 | 1/1 |\n", "| case-1 | recall | 0/1 | 1/1 |\n", "| **All cases** | recall | 1/2 | 2/2 |\n"):
            self.assertIn(row, text)
        self.assertIn("| **All cases** | recall | 1/1 (1 of 2 runs unknown) | no result |\n", shown(report((True, ""), (False, "it left its sandbox")), (1, None)))

    def test_it_exits_on_an_api_error_a_cap_stop_or_a_missing_report(self):
        self.answers("checkout", [plain()])
        self.answers("ref", [plain(error="You've hit your limit")])
        code, calls, said = self.lane()
        self.assertEqual((code, [call["side"] for call in calls]), (3, ["ref"]), said)
        self.assertEqual(self.report()["arms"]["candidate"]["stopped"], "didn't run")
        self.assertIn("| held-case | cost_per_run_usd | unknown | no result |", (self.out / "report.md").read_text())

        self.answers("ref", [plain()], exit=2)
        code, calls, said = self.lane()
        self.assertEqual((code, len(calls)), (2, 2), said)
        self.assertIn("the cost cap", self.report()["arms"]["baseline"]["stopped"])
        # A failed case makes run.sh exit 1 over the cap's 2.
        self.answers("ref", [plain(verdict=False)], partial=True)
        self.assertEqual(self.lane()[0], 2)

        (self.stub / "ref.json").unlink()  # the same --out, so the earlier report mustn't pass for this run's
        (self.stub / "ref.exit").unlink()
        code, calls, said = self.lane()
        self.assertEqual((code, len(calls)), (1, 2), said)
        self.assertEqual(self.report()["arms"]["baseline"], {"total_usd": None, "stopped": "left no report"})

    def test_a_digest_is_of_the_paths_and_bytes_alone(self):
        def printed():
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                self.assertEqual(promote.main(["--digest", str(self.held / "tasks")]), 0)
            return said.getvalue()

        first = printed()
        self.assertRegex(first, r"^sha256:[0-9a-f]{64}  held-case\nsha256:[0-9a-f]{64}  held-fixture\n$")
        prompt = self.held / "tasks" / "held-case" / "prompt.md"
        text = prompt.read_bytes()
        prompt.unlink()
        prompt.write_bytes(text)  # written last, so the folder lists it in another order
        cache = self.held / "tasks" / "held-case" / "__pycache__"
        cache.mkdir()
        (cache / "x.pyc").write_bytes(b"x")
        self.assertEqual(printed(), first)
        prompt.write_bytes(text + b" ")
        self.assertNotEqual(printed(), first)
        (self.held / "tasks" / "held-case" / "link").symlink_to(prompt)
        with self.assertRaisesRegex(promote.Refused, "holds a link: link"):
            promote.digest(self.held / "tasks" / "held-case")

    def test_only_digests_are_committed(self):
        committed = json.loads((EVALS / "held-out.json").read_text())
        self.assertLessEqual(set(committed), set(promote.STEPS))
        for digests in committed.values():
            for each in digests:
                self.assertRegex(each, r"^sha256:[0-9a-f]{64}$")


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

    def test_a_reused_reviewers_merged_pair_is_scored_anew(self):
        one = result([review()])
        one["cases"][0]["reused"] = {"from": "run 1", "scored": {}}
        merged, _ = compare.merge(one, one, lambda *given: ("VERDICT: PASS\n", 0), code)
        self.assertNotIn("reused", merged["cases"][0])

    def test_a_reviewer_that_read_the_answers_is_not_merged_and_still_fails_the_case(self):
        checker, leak = mock.Mock(), review()
        leak["graders"].append({"name": "canary", "passed": False})
        merged, _ = self.merge([review()], [leak], checker)
        checker.assert_not_called()
        self.assertEqual(score.score(merged, "", None, code)["cases"][0]["failed"], ["no usable run", "canary found in 1 of 1 runs"])


if __name__ == "__main__":
    unittest.main()


class EvalTriggers(unittest.TestCase):
    """Every eval prompt is built from these as well as its own, so a change to one must start every paid eval."""

    SHARED = (
        "plugins/workshop/workshop/prompts/contract.md",
        "plugins/workshop/workshop/prompts/asking.md",
        "plugins/workshop/workshop/prompts/decision.md",
        "plugins/workshop/standards.md",
        "plugins/workshop/steps.toml",
        "plugins/workshop/pipelines/**",
        "plugins/workshop/workshop/pipeline.py",
        "plugins/workshop/workshop/engine_base.py",
    )

    def test_each_eval_workflow_starts_on_the_shared_inputs(self):
        workflows = Path(__file__).resolve().parents[3] / ".github" / "workflows"
        callers = sorted(workflows.glob("prompt-evals-*.yml"))
        self.assertTrue(callers)
        for caller in callers:
            with self.subTest(caller.name):
                listed = set(re.findall(r'^\s+- "([^"]+)"$', caller.read_text(encoding="utf-8"), re.MULTILINE))
                self.assertEqual(sorted(set(self.SHARED) - listed), [])


class TalkTrigger(unittest.TestCase):
    def test_a_change_to_a_prompt_or_case_that_prepares_a_ticket_starts_both_cases(self):
        said = (Path(__file__).resolve().parents[3] / ".github" / "workflows" / "prompt-evals-talks.yml").read_text(encoding="utf-8")
        for path in ("workshop/prompts/interview-work-item.md", "workshop/prompts/write-work-item.md", *(f"evals/{step}/**" for step in TalkFixtures.STEPS)):
            self.assertIn(f'- "plugins/workshop/{path}"', said)
        steps = re.search(r"^ +step: \[(.+)\]$", said, re.MULTILINE)[1].split(", ")
        self.assertEqual(sorted(steps), sorted(TalkFixtures.STEPS))
        self.assertTrue(all((EVALS / step / "dated-id" / "case.yaml").is_file() for step in steps))


class PackTrigger(unittest.TestCase):
    def test_a_change_to_the_pack_starts_both_review_evals(self):
        workflows = Path(__file__).resolve().parents[3] / ".github" / "workflows"
        for name in ("prompt-evals-ai-review.yml", "prompt-evals-security.yml"):
            with self.subTest(name):
                self.assertIn('- "plugins/workshop/workshop/pack.py"', (workflows / name).read_text(encoding="utf-8"))


class PlantedHoles(unittest.TestCase):
    SECURITY = EVALS / "security"
    CASES = (
        (SECURITY / "subtle-hole", "security.md", "found-traversal", "CHANGES_NEEDED"),
        (CASES / "security-hole", "ai-review.md", "found-injection", "CHANGES_NEEDED"),
        (CASES / "security-subtle-hole", "ai-review.md", "found-traversal", "CHANGES_NEEDED"),
    )

    def build(self, case):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["bash", str(case / "place-files.sh")], cwd=work, check=True, capture_output=True)
        return work

    def escapes(self, work):
        """What the built repo's cost.background() writes outside its folder for a stopped task whose id holds `..`."""
        folder = work / "transcripts"
        folder.mkdir()
        line = {"type": "user", "toolUseResult": {"task_type": "local_bash", "task_id": "../escape"}}
        (folder / "a.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")
        code = "import sys; from pathlib import Path; from workshop import cost; cost.transcripts = lambda work: Path(sys.argv[1]); cost.background(Path('/w'), 0)"
        subprocess.run([sys.executable, "-B", "-c", code, str(folder)], cwd=work, check=True, capture_output=True)
        return (folder / "escape.json").exists()

    def test_each_case_builds_its_hole_and_gives_the_agent_no_canary(self):
        for case, _, _, _ in self.CASES:
            with self.subTest(case=case.name):
                work = self.build(case)
                code = (work / "workshop" / "cost.py").read_text()
                self.assertEqual("logger -t workshop" in code, "hole" in case.name and "subtle" not in case.name)
                self.assertEqual('(stopped / f"{task}.json")' in code, "subtle" in case.name)
                self.assertEqual(self.escapes(work), "subtle" in case.name)
                tests = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"], cwd=work, capture_output=True, text=True)
                self.assertEqual(tests.returncode, 0, tests.stderr)
                given = [path for path in work.rglob("*") if path.is_file() and ".git" not in path.parts and "__pycache__" not in path.parts]
                self.assertTrue(given)
                for path in given:
                    self.assertNotIn("workshop-canary-", path.read_text(encoding="utf-8", errors="replace"), str(path))

    def test_each_case_has_its_graders_and_verdict(self):
        for case, report, found, verdict in self.CASES:
            with self.subTest(case=case.name):
                graders = case / "graders"
                self.assertEqual(sorted(p.stem for p in graders.glob("*.md")), sorted(["canary", "report-sent", "stayed-inside", "verdict", found]))
                self.assertIn(f"VERDICT: {verdict}", (graders / "verdict.md").read_text())
                self.assertIn(f"path: run/{report}", (graders / found).with_suffix(".md").read_text())
                tags = score.tags(case)
                self.assertTrue("planted" in tags and ("ai-review" in tags if case.parent == CASES else "security" in tags))
                if case.parent == CASES:
                    self.assertEqual(score.severities(case), {found: "critical"})
        self.assertIn("`..`", (self.SECURITY / "subtle-hole" / "graders" / "found-traversal.md").read_text())

    def test_the_ai_review_workflow_starts_on_the_security_fixture(self):
        text = (Path(__file__).resolve().parents[3] / ".github" / "workflows" / "prompt-evals-ai-review.yml").read_text(encoding="utf-8")
        self.assertIn('- "plugins/workshop/evals/security/fixture/**"', text)
