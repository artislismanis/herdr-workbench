"""No clash fix starts on a PR while the run that opened it is at work: docs/how-to/review-a-pr.md, "Keeping a PR green"."""

import isolation  # noqa: F401
import contextlib
import io
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import __main__ as cli  # noqa: E402
from workshop.engine_base import CANCELLED, CI_SETTLE, DROPPED, MERGING  # noqa: E402
from workshop.launch import begin_fix_conflict  # noqa: E402
from workshop.merging import finish_merges, fix_first  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import PrepareSource  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case, FakeSource  # noqa: E402

URL, OTHER = "https://github.com/o/r/pull/9", "https://github.com/o/r/pull/10"
SPELLINGS = (URL, f"{URL}/", "https://github.com/O/r/pull/9")
GREEN = [{"name": "ci", "state": "SUCCESS", "link": ""}]
GAP = {"behind": 1, "base": "b1", "branch": "main", "mergeable": "CONFLICTING"}

DELIVERS = {"pipeline": {"name": "ticket", "steps": []}}
KINDS = (DELIVERS, DELIVERS, {"pipeline": {"name": "analysis", "steps": []}}, *({**DELIVERS, kind: True} for kind in ("replying", "reviewing", "fixing", "preparing", "independent")), {**DELIVERS, "sweeping": "docs"})


class PrSource(FakeSource):
    def details(self, key):
        return {"baseRefName": "main"}


class OwnRunCase(Case):
    def setUp(self):
        super().setUp()
        self.source = PrSource()
        self.cfg = {"lead": {"act": ["fix", "merge"]}, "repos": {"repo": {"path": str(self.root), "merge": "admin", "without_me": {"merge": ["S-low"], "admin": ["S-low"]}}}}
        work_item = mock.Mock(**{"labels.return_value": ["size-s", "risk-low"]})
        for patch in (
            mock.patch("workshop.launch.github_repo", return_value="o/r"),
            mock.patch("workshop.launch.CiSource", return_value=self.source),
            mock.patch("workshop.launch.tag_cell", return_value=""),
            mock.patch("workshop.without_me.prepare_source", return_value=PrepareSource(work_item, {})),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def save(self, key="DE-1", **fields):
        self.engine.store.save(Run(**{"repo": "repo", "key": key, "repo_path": str(self.root), "base": "main", "pipeline": {"steps": []}, "state": "working", "pr": URL, "cell": "S-low", **fields}))

    def fixes(self):
        return [run.key for run in self.engine.store.all() if run.resolving]

    def fix_conflict(self, url=URL):
        """`workshop fix-conflict`, as typed. Returns its exit code and what it said."""
        settings = self.root / "config.toml"
        settings.write_text(f'[repos.repo]\npath = "{self.root}"\n', encoding="utf-8")
        said, wrong = io.StringIO(), io.StringIO()
        with mock.patch.dict("os.environ", {"WORKSHOP_CONFIG": str(settings), "XDG_STATE_HOME": str(self.root)}), cli_patch("Engine", return_value=self.engine), contextlib.redirect_stdout(said), contextlib.redirect_stderr(wrong):
            return cli.main(["fix-conflict", url]), said.getvalue() + wrong.getvalue()

    def runs(self):
        folder = self.engine.store.root / "runs"
        return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


class Command(OwnRunCase):
    def test_it_refuses_while_the_run_that_opened_the_pr_is_at_work(self):
        self.save()
        code, said = self.fix_conflict()
        self.assertEqual((code, self.fixes()), (1, []))
        self.assertIn(f"repo/DE-1 opened {URL} and is at work, so it fixes the clash itself. Try again once that run has finished or stopped.", said)

    def test_a_run_that_waits_for_a_time_is_at_work(self):
        for field in ("wake_at", "resumes_at"):
            with self.subTest(field):
                self.save(**{field: self.now + 3600})
                code, said = self.fix_conflict()
                self.assertEqual((code, self.fixes()), (1, []))
                self.assertIn("fixes the clash itself", said)

    def test_it_starts_a_fix_where_that_run_has_finished_or_stopped(self):
        for status in ("finished", "stop", "wait"):
            with self.subTest(status):
                self.setUp()
                self.save(stands=status)
                code, said = self.fix_conflict()
                self.assertEqual((code, self.fixes()), (0, ["conflict-9"]), said)

    def test_it_starts_a_fix_where_no_run_opened_the_pr(self):
        self.save(pr=OTHER)
        self.save("reply-9", replying=True)
        code, said = self.fix_conflict()
        self.assertEqual((code, self.fixes()), (0, ["conflict-9"]), said)

    def test_a_run_with_no_link_is_matched_by_the_pr_of_its_branch(self):
        for found, there, refused in ((URL, "o/r", True), (URL, "O/R", True), (OTHER, "o/r", False), ("", "o/r", False), (URL, "o/other", False)):
            with self.subTest(found=found, there=there):
                self.setUp()
                self.tools.find_pr = mock.Mock(return_value=found)
                self.save(repo="copy", repo_path="/copy", pr="", branch="workshop/DE-1")
                with mock.patch("workshop.launch.github_repo", side_effect=lambda path, there=there: there if path == Path("/copy") else "o/r"):
                    code, said = self.fix_conflict()
                self.assertEqual((code, self.fixes()), (1, []) if refused else (0, ["conflict-9"]), said)
                self.assertEqual(self.tools.find_pr.called, there != "o/other")

    def test_a_pr_from_a_fork_with_the_same_branch_name_doesnt_hide_the_run(self):
        self.tools.find_pr = Tools().find_pr
        self.save(pr="", branch="workshop/DE-1")
        with mock.patch("workshop.tools.run_json", return_value=[{"url": OTHER, "isCrossRepository": True}, {"url": URL, "isCrossRepository": False}]):
            code, said = self.fix_conflict()
        self.assertEqual((code, self.fixes()), (1, []), said)
        self.assertIn("fixes the clash itself", said)

    def test_no_fix_starts_where_github_cannot_say_which_pr_a_branch_has(self):
        self.tools.find_pr = mock.Mock(side_effect=ToolError("no answer"))
        self.save(pr="", branch="workshop/DE-1")
        code, said = self.fix_conflict()
        self.assertEqual((code, self.fixes()), (1, []))
        self.assertIn("no answer", said)

    def test_a_second_try_is_refused_the_same_way_and_the_last_fix_is_untouched(self):
        self.save("conflict-9", stands="finished", fixing=True, resolving=True)
        folder = self.engine.store.files(self.engine.store.load("repo", "conflict-9"))
        for name in ("fix-conflict.md", "answers.md"):
            (folder / name).write_text("From the last fix.", encoding="utf-8")
        self.save()
        before = self.runs()
        first, second = self.fix_conflict(), self.fix_conflict()
        self.assertEqual((first[0], second), (1, first))
        self.assertIn("fixes the clash itself", first[1])
        self.assertEqual(self.runs(), before)

    def test_each_spelling_of_the_link_finds_the_run(self):
        for typed in SPELLINGS[:2]:
            for saved in SPELLINGS:
                with self.subTest(typed=typed, saved=saved):
                    self.save(pr=saved)
                    code, said = self.fix_conflict(typed)
                    self.assertEqual((code, self.fixes()), (1, []))
                    self.assertIn("fixes the clash itself", said)

    def test_a_spelling_that_names_no_repo_is_still_refused_for_that(self):
        self.save()
        code, said = self.fix_conflict(SPELLINGS[2])
        self.assertEqual(code, 1)
        self.assertIn("needs a [repos] table", said)


class SavedMerge(OwnRunCase):
    def go(self, **fields):
        return {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now - CI_SETTLE - 1, "rounds": 0, "run": "", "ready": True, **fields}

    def refused(self):
        with self.assertRaisesRegex(ToolError, "fixes the clash itself"):
            fix_first(self.engine, self.cfg, URL, "a1", GREEN, GAP, None, "")
        self.assertEqual(self.fixes(), [])

    def test_a_refusal_leaves_a_saved_go_as_it_was(self):
        self.save()
        for saved in ({}, {URL: self.go(), OTHER: self.go()}):
            with self.subTest(saved=list(saved)):
                self.engine.store.write(MERGING, saved)
                self.refused()
                self.assertEqual(self.engine.store.read(MERGING), saved)

    def test_a_refusal_leaves_a_cancelled_merge_cancelled(self):
        self.save()
        self.engine.store.write(CANCELLED, {URL: "you cancelled it"})
        self.refused()
        self.assertEqual(self.engine.store.read(CANCELLED), {URL: "you cancelled it"})

    def test_a_refusal_ends_that_go_alone_and_the_tick_looks_at_the_next(self):
        self.save(pr=SPELLINGS[2])  # as the look before the merge matches the link as saved
        self.save("DE-2", pr=OTHER, stands="finished")
        self.tools.pr, self.tools.ci, self.tools.ci_head = {"isDraft": False, "reviewDecision": "", "baseRefName": "main"}, GREEN, "a1"
        self.tools.open_threads, self.tools.closes = lambda url: 0, lambda url: {"1": ["size-s", "risk-low"]}
        self.tools.commit_checks = lambda repo, sha: GREEN
        self.tools.against_base = lambda url, head: GAP if url == URL else GAP | {"behind": 0, "mergeable": "MERGEABLE"}
        merged = []
        self.tools.merge = lambda url, admin, sha: merged.append(url)
        self.engine.store.write(MERGING, {URL: self.go(), OTHER: self.go()})
        with contextlib.redirect_stdout(io.StringIO()):
            finish_merges(self.engine, self.cfg)
        self.assertEqual((self.engine.store.read(MERGING), merged, self.fixes()), ({}, [OTHER], []))
        self.assertIn("fixes the clash itself", self.engine.store.read(DROPPED)[URL]["why"])


class AnyRuns(OwnRunCase):
    def test_a_fix_starts_only_where_no_run_that_opened_the_pr_is_at_work(self):
        rng, refused = random.Random(1186), 0
        for case in range(300):
            made = [(rng.choice(KINDS), rng.choice(("working", "working", "wait", "stop", "finished")), rng.choice((*SPELLINGS, OTHER, ""))) for _ in range(rng.randrange(6))]
            runs = [Run(repo=rng.choice(("repo", "copy")), key=f"DE-{at}", repo_path=str(self.root), base="main", stands=status, pr=pr, **kind) for at, (kind, status, pr) in enumerate(made)]
            at_work = any(kind == DELIVERS and status == "working" and pr in SPELLINGS for kind, status, pr in made)
            with self.subTest(case=case, made=made), mock.patch.object(self.engine.store, "all", return_value=runs), mock.patch.object(self.engine, "start") as start:
                with self.assertRaises(ToolError) if at_work else contextlib.nullcontext():
                    begin_fix_conflict(self.engine, self.cfg, rng.choice(SPELLINGS[:2]))
                self.assertEqual(start.called, not at_work)
            refused += at_work
        self.assertTrue(30 < refused < 270, refused)  # both answers were tried


if __name__ == "__main__":
    unittest.main()
