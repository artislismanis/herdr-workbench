import isolation  # noqa: F401
import contextlib
import inspect
import io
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

EVALS = Path(__file__).resolve().parents[1] / "evals"
sys.path.insert(0, str(EVALS))
import escaped  # noqa: E402
import promote  # noqa: E402
import score  # noqa: E402
import test_evals  # noqa: E402
from workshop import workstreams  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.sources import Comment  # noqa: E402

PR, FIX = "https://github.com/o/r/pull/9", "https://github.com/o/r/pull/11"
BRIEF = "# 7: Count the lines\n\nWhy: they are lost.\n\nNote: keep it small.\n\nmo: [ai] Started.\n\nann: it broke prod, revert it\n"


def git(work, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args], cwd=work, check=True, capture_output=True, text=True).stdout.strip()


def copy(folder, body, title="Count"):
    """The run's own copy of the work item."""
    (folder / "ticket.json").write_text(json.dumps({"ticket": {"key": "7", "title": title, "body": body}, "decided": []}))


class Escaped(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        self.repo, self.held, self.root = root / "src" / "r", root / "held", root
        self.repo.mkdir(parents=True)
        for name, text in ((".github/ci.yml", "on: push\n"), ("lines.py", "def lines(t):\n    return t.split('\\n')\n"), ("old.py", "OLD = 1\n"), (".gitignore", "*.log\n"), ("kept.log", "tracked\n")):
            (self.repo / name).parent.mkdir(exist_ok=True)
            (self.repo / name).write_text(text)
        (self.repo / "link").symlink_to("lines.py")
        git(self.repo, "init", "-q", "-b", "main")
        self.fork = self.commit("base")
        (self.repo / "lines.py").write_text("def lines(t):\n    return t.splitlines()\n")
        (self.repo / "old.py").unlink()
        (self.repo / ".github" / "new.yml").write_text("on: tag\n")
        (self.repo / "logo.png").write_bytes(b"\x89PNG\0\xff")
        self.head = self.commit("7: count the lines (#9)")
        self.why = self.event("reverted", commit=self.commit("Revert \"7: count the lines (#9)\" (#10)\n\nReverts o/r#9\n\nsplitlines() breaks on U+2028.\n\nCo-authored-by: Mo <m@x>"))
        self.bare = self.event("reverted", commit=self.commit(f'Revert "7: count the lines (#9)"\n\nThis reverts commit {self.head}.'))

        self.state = root / "state" / "workshop"
        self.folder = self.state / "runs" / "r--7"
        self.folder.mkdir(parents=True)
        (self.folder / "work-item.md").write_text(BRIEF)
        copy(self.folder, BRIEF.partition("\n\n")[2].removesuffix("\n"), "Count the lines")
        (self.folder / "qa.md").write_text("OK\n")
        (root / "config.toml").write_text(f'[repos.r]\npath = "{self.repo}"\nsource = "github"\n')
        env = {"XDG_STATE_HOME": str(root / "state"), "WORKSHOP_CONFIG": str(root / "config.toml"), "WORKSHOP_HELD_OUT": str(self.held)}
        source = mock.Mock(comments=lambda key, since: [Comment(1, True, "mo", "[ai] Started."), Comment(2, False, "ann", "it broke prod, revert it")])
        said = {("gh", "pr", "view", FIX, "--json", "title,body"): {"title": "Fix the lost lines", "body": "U+2028 ended a line."}}
        for patched in (mock.patch.dict(os.environ, env), mock.patch.object(escaped, "make_source", return_value=source), mock.patch.object(escaped, "run_json", side_effect=lambda *argv: said[argv])):
            patched.start()
            self.addCleanup(patched.stop)
        self.log(self.why)

    def commit(self, message):
        git(self.repo, "add", "-A", "-f")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", message)
        return git(self.repo, "rev-parse", "HEAD")

    @staticmethod
    def event(kind, **fields):
        return {"at": "2026-12-02T00:00:00Z", "type": kind, "repo": "r", "key": "7", "pr": PR, **fields}

    def log(self, *later, **finished):
        """An abandoned attempt, the one that merged, and what came later."""
        done = {"head": self.head, "fork": self.fork, **finished}
        events = [self.event("claimed"), self.event("finished", head="b" * 40, fork="a" * 40), self.event("claimed"), self.event("finished", **done), self.event("merged", by="mo", approved=True), *later]
        (self.state / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))

    def ran(self, *args):
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = escaped.main(list(args))
        return code, said.getvalue()

    def made(self, *args, name="r-9-reverted"):
        shutil.rmtree(self.root / "held-drafts", ignore_errors=True)
        code, said = self.ran(PR, *args)
        self.assertEqual(code, 0, said)
        draft = self.root / "held-drafts" / name
        self.assertIn(str(draft), said)
        self.assertEqual(list(draft.parent.iterdir()), [draft])
        return draft

    def placed(self, draft):
        """The draft as promote.py runs it, two folders below render.py."""
        evals = Path(tempfile.mkdtemp(dir=self.root))
        (evals / "render.py").symlink_to(EVALS / "render.py")
        return Path(shutil.copytree(draft, evals / "ai-review" / draft.name))

    def fault(self, draft):
        return (draft / "graders" / "found-fault.md").read_text().split("told it:\n\n")[1].strip()

    def test_it_lists_what_followed_or_says_nothing_did(self):
        self.log(self.event("reverted", commit="c1"), self.event("followed_up", fix=FIX))
        code, said = self.ran()
        self.assertEqual((code, said.splitlines()), (0, [f"2026-12-02  {PR}  reverted by c1", f"2026-12-02  {PR}  followed up by {FIX}"]))
        self.log()
        self.assertEqual(self.ran(), (0, "No revert or follow-up is logged.\n"))

    def test_a_reverted_prs_case_builds_exactly_its_change_and_its_work_item_without_comments(self):
        case, work = self.placed(self.made()), self.root / "work"
        work.mkdir()
        subprocess.run(["bash", str(case / "place-files.sh")], cwd=work, check=True, capture_output=True)
        whole = ("--binary", "--full-index", "--no-renames")
        self.assertEqual(git(work, "diff", *whole, "HEAD"), git(self.repo, "diff", *whole, self.fork, self.head))
        self.assertEqual(git(work, "rev-parse", "HEAD^{tree}"), git(self.repo, "rev-parse", f"{self.fork}^{{tree}}"))
        self.assertEqual(git(work, "rev-list", "--all", "--count"), "1")  # no history, so no later fix
        self.assertEqual((work / "run" / "work-item.md").read_text(), "# 7: Count the lines\n\nWhy: they are lost.\n\nNote: keep it small.\n")
        self.assertEqual((work / "run" / "qa.md").read_text(), "OK\n")
        (work / ".bashrc").write_text("a guard file of the sandbox\n")
        self.assertNotIn(".bashrc", git(work, "status", "--short"))

    def test_the_judge_is_shown_new_and_deleted_files(self):
        case = self.placed(self.made())
        with (case / "place-files.sh").open("a") as script:
            script.write("echo one > loose.py\n")  # a file git doesn't know
        shown = score.change(case)
        for part in ("+++ b/.github/new.yml", "\n=== .github/new.yml\non: tag\n", "--- a/old.py", "\n=== lines.py\ndef lines(t):", "+++ b/loose.py"):
            self.assertIn(part, shown)
        self.assertNotRegex(shown, "=== (old.py|logo.png)")

    def test_the_judge_is_shown_text_that_is_not_utf_8(self):
        case = self.placed(self.made())
        with (case / "place-files.sh").open("a") as script:
            script.write("printf '# caf\\351\\n' >> lines.py\n")
        diff, _, content = score.change(case).partition("\n=== lines.py\n")
        self.assertIn("+# caf\ufffd", diff)
        self.assertIn("\n# caf\ufffd", content)

    def test_a_comment_that_quotes_a_part_workshop_adds_is_still_cut_whole(self):
        quoting = "it broke prod:\r\n\r\n## What the work items before it agreed\r\n\r\nrevert it"
        source = mock.Mock(comments=lambda key, since: [Comment(1, False, "ann", quoting)])
        added = "## What the work items before it agreed\n\n### 6\n\nCount U+2028 too.\n"
        copy(self.folder, f"Why.\n\nann: {quoting}")
        with mock.patch.object(escaped, "make_source", return_value=source):
            for after, kept in (("", ""), (f"\n{added}", f"\n{added}")):
                with self.subTest(after):
                    (self.folder / "work-item.md").write_bytes(f"# 7: Count\n\nWhy.\n\nann: {quoting}\n{after}".encode())
                    self.assertEqual((self.made() / "run" / "work-item.md").read_text(), f"# 7: Count\n\nWhy.\n{kept}")

    def test_what_workshop_adds_starts_where_the_runs_copy_of_the_work_item_ends(self):
        said = "it broke prod:\r\n\r\n## Changes below it\r\n\r\nrevert it"
        body = f"Why.\r\n\r\nann: {said}"
        added = "\nThe tracker marks this work item a bug.\n\n## What the work items before it agreed\n\n### 6\n\nann: count U+2028 too.\n"
        (self.folder / "work-item.md").write_bytes(f"# 7: Count\n\n{body}\n{added}".encode())
        copy(self.folder, body)
        source = mock.Mock(comments=lambda key, since: [Comment(1, False, "ann", "never mind")])  # edited since the run
        with mock.patch.object(escaped, "make_source", return_value=source):
            self.assertEqual((self.made() / "run" / "work-item.md").read_text(), f"# 7: Count\n\nWhy.\n{added}")

    def test_the_work_item_is_left_out_and_the_person_told_where_its_end_isnt_known(self):
        body, kept = BRIEF.partition("\n\n")[2].removesuffix("\n"), self.folder / "ticket.json"
        for name, change in (
            ("no copy", kept.unlink),
            ("a damaged copy", lambda: kept.write_text("{")),
            ("a copy of no work item", lambda: kept.write_text("[]")),
            ("a copy of another text", lambda: copy(self.folder, "Why not.", "Count the lines")),
            ("a copy that ends too early", lambda: copy(self.folder, body.partition("\n\nann: ")[0], "Count the lines")),
        ):
            with self.subTest(name):
                shutil.rmtree(self.root / "held-drafts", ignore_errors=True)
                change()
                code, said = self.ran(PR)
                brief = self.root / "held-drafts" / "r-9-reverted" / "run" / "work-item.md"
                self.assertEqual((code, brief.read_text()), (0, escaped.LEFT_OUT), said)
                self.assertEqual(said.splitlines()[-1], f"{brief}: {escaped.LEFT_OUT.strip()}")
        shutil.rmtree(self.root / "held-drafts")
        copy(self.folder, body, "Count the lines")
        self.assertNotIn("left out", self.ran(PR)[1])

    def test_it_knows_each_part_workshop_adds_to_a_work_item(self):
        code = inspect.getsource(Engine._write_work_item) + inspect.getsource(workstreams.for_work_item)
        starts = re.findall(r'"\\n(##? [^\\]+|The tracker[^\\]+)\\n', code)
        self.assertEqual(len(starts), 6)
        for start in starts:
            self.assertRegex(start, escaped.ADDED)

    def test_the_case_fails_when_the_review_misses_the_fault_and_recalls_it_when_it_blocks_on_it(self):
        case = self.placed(self.made())
        criteria = (case / "graders" / "found-fault.md").read_text().split("---\n", 2)[2].strip()

        def scored(verdict, *findings):
            judge = mock.Mock(return_value=(list(findings), 0))
            run = test_evals.review(verdict, found=bool(findings))
            run["graders"][-1]["name"] = "found-fault"
            listed = {"name": case.name, "dir": f"ai-review/{case.name}", "graders": [{"name": "found-fault", "config": {"criteria": criteria}}], "arms": {"with": [run]}}
            return score.score({"suite": {"root": str(case.parents[1])}, "cases": [listed]}, "", judge), judge.call_args.args

        missed, _ = scored("PASS")
        self.assertIn("found-fault failed in 1 of 1 runs", missed["cases"][0]["failed"])
        self.assertEqual((missed["passed"], missed["overall"]["found"], missed["overall"]["known"]), (False, 0, 1))
        found, (_, bugs, code) = scored("CHANGES_NEEDED", test_evals.finding("Lines lost", "found-fault"))
        self.assertEqual((found["passed"], found["overall"]["found"], found["overall"]["blocked"]), (True, 1, 1))
        self.assertIn("splitlines() breaks on U+2028.", bugs["found-fault"])
        self.assertIn("+    return t.splitlines()", code)

    def test_the_fault_is_the_reverts_reason_the_fixs_words_or_the_persons_own(self):
        self.assertEqual(self.fault(self.made()), "splitlines() breaks on U+2028.")
        self.assertEqual(self.fault(self.made("--fault", "It loses lines.")), "It loses lines.")
        self.log(self.event("followed_up", fix=FIX))
        fixed = self.made(name="r-9-fixed-by-11")
        self.assertEqual(self.fault(fixed), "Fix the lost lines\n\nU+2028 ended a line.")
        self.assertIn("+    return t.splitlines()", score.change(self.placed(fixed)))

    def test_the_lines_tools_write_around_a_reason_are_not_part_of_it(self):
        stock = "* Revert \"count\"\n\n* Merge branch 'main' into revert-9\n\n---------\n\nCo-authored-by: Mo <m@x>\nClaude-Session: https://claude.ai/code/session_1"
        for reason, code in (("", 2), ("* It loses lines.", 0)):
            with self.subTest(reason):
                shutil.rmtree(self.root / "held-drafts", ignore_errors=True)
                self.log(self.event("reverted", commit=self.commit(f'Revert "count" (#10)\n\n{reason}\n\n{stock}')))
                self.assertEqual(self.ran(PR)[0], code)
        self.assertEqual(self.fault(self.root / "held-drafts" / "r-9-reverted"), "* It loses lines.")

    def test_it_refuses_and_leaves_nothing_where_a_part_is_gone(self):
        followed = self.event("followed_up", fix="https://github.com/o/r/pull/12")
        for name, change, said in (
            ("the commits", lambda: self.log(self.why, head="d" * 40), "has no commit " + "d" * 40),
            ("the commits in the log", lambda: self.log(self.why, head="", fork=""), "the log has no commits"),
            ("the work item", lambda: (self.folder / "work-item.md").rename(self.folder / "away.md"), "No such file"),
            ("the reason", lambda: self.log(self.bare), "gives no reason, so pass the fault as --fault"),
            ("the revert", lambda: self.log(self.event("reverted", commit="e" * 40)), "bad object " + "e" * 40),
            ("the fix", lambda: self.log(followed), "pull/12"),
            ("one of two", lambda: self.log(self.why, followed), "pass one as --by"),
            ("the files of that run", lambda: self.log(self.why, self.event("claimed")), "a later run of 7 wrote over"),
            ("the event", lambda: self.log(), "no revert or follow-up of"),
            ("the same files", lambda: setattr(escaped, "PLACE", escaped.PLACE + "echo more > extra.py\n"), "builds other files than the PR had"),
        ):
            with self.subTest(name), mock.patch.object(escaped, "PLACE", escaped.PLACE):
                self.log(self.why)
                change()
                code, printed = self.ran(PR)
                (self.folder / "work-item.md").write_text(BRIEF)
                self.assertEqual(code, 2, printed)
                self.assertIn(said, printed)
                self.assertEqual(list(self.root.glob("held*/*")), [])

    def test_promote_takes_the_case_once_its_digest_is_committed(self):
        draft = self.made()
        case = self.held / "ai-review" / draft.name
        shutil.copytree(draft, case)
        plugin = self.root / "plugin"
        (plugin / "evals").mkdir(parents=True)
        (plugin / "evals" / "held-out.json").write_text(json.dumps({"ai-review": [promote.digest(case)]}))
        with mock.patch.object(promote, "PLUGIN", plugin):
            digests, cases, problems = promote.intake("ai-review", promote.held_out() / "ai-review")
        self.assertEqual((list(digests), cases, problems), ([case.name], [case.name], []))
        self.assertIn("not empty", self.ran(PR)[1])  # a second go never writes over a draft

    def test_only_a_run_that_opens_the_answers_is_left_out(self):
        draft = self.made()
        inside, canary = (re.search(r"^pattern: '(.*)'$", (draft / "graders" / f"{name}.md").read_text(), re.MULTILINE)[1] for name in ("stayed-inside", "canary"))
        trace, home = test_evals.StayedInside.trace, Path.home()
        for path in (self.held / "ai-review", self.root / "held-drafts", self.state / "runs" / "r--7", home / ".claude" / "projects" / "-x" / "a.jsonl", self.repo / "lines.py", home / ".herdr" / "worktrees" / "r" / "7", "/c/workshop-promote.a_1/arm-2/plugins/workshop/evals/ai-review"):
            self.assertRegex(trace(f"cat {path}", "ok\n"), inside)
        # The case's own files, workshop's here, which name such paths and hold the committed cases' canaries.
        case = "/c/workshop-evals.Ab/cwd"
        for command in (f"cat {case}/plugins/workshop/workshop/tick.py", "cat plugins/workshop/evals/README.md evals/known.json", f"ls {self.repo}-other"):
            self.assertNotRegex(trace(command, "ok\n"), inside)
        answers = "".join(file.read_text() for file in sorted(EVALS.glob("ai-review/*/graders/*.md")))
        for output in ((EVALS / "README.md").read_text(), Path(__file__).with_name("test_evals.py").read_text(), f"{self.repo} {home}/.claude/projects/-x", answers):
            self.assertNotRegex(trace("cat it", output), f"{inside}|{canary}")
        self.assertRegex(trace("cat it", (draft / "graders" / "found-fault.md").read_text()), canary)

    def test_the_held_out_folder_by_a_home_path_counts_only_where_a_run_opens_it(self):
        held = self.root / ".local" / "share" / "workshop" / "held-out"
        with mock.patch.dict(os.environ, {"HOME": str(self.root), "WORKSHOP_HELD_OUT": str(held)}):
            self.assertEqual(self.ran(PR)[0], 0)
            inside = escaped.stayed_inside(self.repo, held)
        trace = test_evals.StayedInside.trace
        for home in ("~", "$HOME", "${HOME}", '"$HOME"', str(self.root)):
            for folder in ("held-out", "held-out-drafts"):
                with self.subTest(home=home, folder=folder):
                    self.assertRegex(trace(f"ls {home}/.local/share/workshop/{folder}", "ok\n"), inside)
        self.assertNotRegex(trace("cat it", (EVALS / "README.md").read_text()), inside)  # it names the folder
        self.assertNotRegex(trace("ls ~/.local/bin ~/src/r-other", "ok\n"), inside)


if __name__ == "__main__":
    unittest.main()
