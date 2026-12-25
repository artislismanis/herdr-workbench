import isolation  # noqa: F401
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_engine_planning import Learning
from test_learn import DAY, NOW, Gathering, a_run, log

from workshop.merging import required_by
from workshop.shell import Offline, ToolError
from workshop.tools import Tools

PRS = {n: f"https://github.com/o/r/pull/{n}" for n in (1, 2)}
FIX = "https://github.com/o/r/pull/9"


class Counting(unittest.TestCase):
    setUp, gather, linked, followed = Gathering.setUp, Gathering.gather, Gathering.linked, Gathering.followed

    def answers(self, found):
        self.read.side_effect = lambda repo, kind, by: found[by]

    def reverted(self, key, number, commit, at=NOW - DAY):
        log(self.store, key, "reverted", at, pr=PRS[number], commit=commit)

    def test_two_reverts_on_clean_runs_make_a_key_for_each_shared_file(self):
        for key in ("11", "12"):
            a_run(self.store, self.root, key, pr=PRS[int(key) - 10], files=[("ai-review.md", "All good.\n\nVERDICT: PASS\n", NOW - 2 * DAY)])
        self.reverted("11", 1, "c1")
        self.reverted("12", 2, "c2")
        self.answers({"c1": ("It drops the tenant.", ["a.py", "b.py"]), "c2": ("No tenant check.", ["a.py", "b.py", "c.py"])})
        new, _, index = self.gather()
        self.assertEqual(list(self.corrections), ["escape:a.py", "escape:b.py"])
        self.assertEqual(sorted(self.corrections["escape:a.py"]["prs"]), [PRS[1], PRS[2]])
        self.assertEqual(index["11"], {"pr": PRS[1], "new": True})
        for said in (f"{PRS[1]} was reverted by commit c1.", "It drops the tenant.", f"{PRS[2]} was reverted by commit c2.", "No tenant check."):
            self.assertIn(said, new)

    def test_one_pr_reverted_and_fixed_is_no_key(self):
        self.reverted("11", 1, "c1")
        log(self.store, "11", "followed_up", NOW - DAY, pr=PRS[1], fix=FIX)
        self.answers({"c1": ("", ["a.py"]), FIX: ("Fix it", ["a.py"])})
        new = self.gather()[0]
        self.assertEqual(self.corrections, {})
        self.assertIn(f"{PRS[1]} was followed by the fix {FIX}.", new)

    def test_two_prs_of_one_restarted_work_item_count_as_two(self):
        a_run(self.store, self.root, "11", pr=PRS[2], files=[("ai-review.md", "Wrong.\n\nVERDICT: CHANGES_NEEDED\n", NOW - DAY)])
        self.reverted("11", 1, "c1")
        log(self.store, "11", "followed_up", NOW - DAY, pr=PRS[2], fix=FIX)
        self.answers({"c1": ("", ["a.py"]), FIX: ("Fix it", ["a.py"])})
        index = self.gather()[2]
        self.assertEqual(sorted(self.corrections["escape:a.py"]["prs"]), [PRS[1], PRS[2]])
        self.assertEqual({one["pr"] for one in index.values()}, {PRS[1], PRS[2]})

    def test_an_escape_older_than_90_days_isnt_read(self):
        self.reverted("11", 1, "c1", at=NOW - 91 * DAY)
        self.gather()
        self.read.assert_not_called()

    def test_one_that_cant_be_read_is_told(self):
        self.reverted("11", 1, "c1")
        self.read.side_effect = ToolError("bad object c1")
        new = self.gather()[0]
        self.assertIn("c1 couldn't be read, so it counts toward no key: bad object c1", new)
        self.assertEqual([e["reason"] for e in self.store.history() if e["type"] == "check_failed"], ["c1 couldn't be read, so it counts toward no key: bad object c1"])


    def test_a_fault_that_passes_stops_before_anything_is_saved(self):
        self.reverted("11", 1, "c1")
        self.reverted("12", 2, "c2")
        for said in ("HTTP 403: You have exceeded a secondary rate limit.", "read tcp: connection reset by peer"):
            self.read.side_effect = [ToolError("bad object c1"), ToolError(f"gh pr view failed: {said}")]
            with self.assertRaisesRegex(ToolError, "gh pr view failed"):
                self.gather()
        self.assertEqual([e for e in self.store.history() if e["type"] == "check_failed"], [])


class Proposing(unittest.TestCase):
    setUp, start, agent_writes, swept, logged, refused = Learning.setUp, Learning.start, Learning.agent_writes, Learning.swept, Learning.logged, Learning.refused

    def reverts(self, *keys):
        self.tools.escapes = {f"c{key}": ("No tenant check.", ["a.py", "b.py"]) for key in keys}
        for key in keys:
            self.engine.store.note("r", key, "reverted", pr=f"https://x/pull/{key}", commit=f"c{key}")

    def guard(self, file):
        return {**Learning.SAME, "key": f"escape:{file}", "title": f"Guard {file}"}

    def test_two_reverts_that_share_two_files_are_asked_as_one_guard(self):
        self.reverts("21", "22")
        run = self.swept(self.guard("a.py"), self.guard("b.py"))
        self.assertEqual(run.reason, "1 of 1: Create a work item: Guard a.py?")
        self.assertEqual(self.refused(), ["another proposal here is for the same PRs"])
        self.work_item.create.assert_not_called()
        self.engine.approve(run)
        self.work_item.create.assert_called_once()

    def test_one_revert_alone_is_not_asked(self):
        self.reverts("21")
        self.swept(self.guard("a.py"))
        self.assertEqual(self.refused(), ["it names no correction from the rounds"])


class Waiting(unittest.TestCase):
    def test_a_merge_waits_where_its_required_checks_read_gets_no_answer(self):
        for said in ("HTTP 403: You have exceeded a secondary rate limit.", 'Post "https://api.github.com/graphql": Bad Gateway'):
            engine = mock.Mock()
            engine.tools.required_checks.side_effect = ToolError(f"gh pr failed: {said}")
            with self.assertRaises(Offline):
                required_by(engine, "r", PRS[1], "main")


class Reading(unittest.TestCase):
    def test_a_revert_gives_its_own_words_and_its_files(self):
        repo = Path(tempfile.mkdtemp())

        def git(*args):
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x", "-c", "commit.gpgsign=false", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()

        git("init", "-q")
        (repo / "a.py").write_text("1\n")
        git("add", "-A")
        git("commit", "-qm", "base")
        (repo / "a b.py").write_text("2\n")
        git("add", "-A")
        git("commit", "-qm", 'Revert "Add count (#9)" (#10)\n\nReverts o/r#9\n\nIt breaks on a blank.')
        with mock.patch("workshop.tools.run_json", return_value=[{"number": 11, "merged_at": "2026-01-02T00:00:00Z"}]):
            self.assertEqual(Tools().escape(repo, "reverted", git("rev-parse", "HEAD")), ("It breaks on a blank.", ["a b.py"], "11"))

    def test_a_revert_commit_that_names_no_pr_asks_github_for_it(self):
        found = [{"number": 7, "merged_at": None}, {"number": 30, "merged_at": "2026-01-02T00:00:00Z"}]
        with mock.patch("workshop.tools.run", side_effect=["Revert the count", "a.py\0"]), mock.patch("workshop.tools.run_json", return_value=found) as asked:
            self.assertEqual(Tools().escape(Path("."), "reverted", "c1"), ("Revert the count", ["a.py"], "30"))
        self.assertEqual(asked.call_args.args, ("gh", "api", "repos/{owner}/{repo}/commits/c1/pulls"))

    def test_a_fix_gives_its_title_body_and_files(self):
        with mock.patch("workshop.tools.run_json", return_value={"title": "Fix count", "body": "Off by one.", "files": [{"path": "a.py"}]}) as asked:
            self.assertEqual(Tools().escape(Path("."), "followed_up", FIX), ("Fix count\n\nOff by one.", ["a.py"], "9"))
        self.assertEqual(asked.call_args.args, ("gh", "pr", "view", FIX, "--json", "title,body,files"))


if __name__ == "__main__":
    unittest.main()
