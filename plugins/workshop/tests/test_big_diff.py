"""A build past the size target is flagged before review."""
import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.boardview import drill  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import Case, to_draft  # noqa: E402

FLAG = "Big diff: 501 changed lines, over the target of 500."


class Flag(Case):
    def start(self):
        return self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, commands={"qa": "make test"})

    def built(self, size):
        self.tools.size = size
        return self.to_verify()

    def again(self, run, size):
        self.tools.size = size
        return self.finish_agent(run, run.step_agent, "implement")

    def logged(self, run):
        return [(e["lines"], e["target"]) for e in self.engine.store.events(run) if e["type"] == "size_flagged"]

    def shown(self, run):
        return "\n".join("".join(span.text for span in line.spans) for line in drill(run, [], "t", "", "", 100)) + "\n" + self.engine.handover(run)

    def test_over_the_target_asks_once_then_flags_and_goes_on(self):
        run = self.built(501)
        self.assertEqual(run.current["id"], "implement")
        for part in ("501 lines", "`## Departures`", "ask.md"):
            self.assertIn(part, self.tools.prompts[-1][1])
        sent = len(self.tools.prompts)
        run = self.again(run, 501)
        self.assertEqual((run.current["id"], run.status), ("qa", "running"))
        self.assertNotIn("over the target", "".join(text for _, text in self.tools.prompts[sent:]))
        self.assertEqual(self.logged(run), [(501, 500)])
        self.assertIn(FLAG, self.shown(run))
        self.assertIn(f"- {FLAG}", self.engine.handover(run))
        self.assertEqual(self.tools.notes.count("Workshop: DE-1 has a big diff"), 1)

    def test_at_the_target_is_not_flagged(self):
        run = self.built(500)
        self.assertEqual(run.current["id"], "qa")
        self.assertEqual(self.logged(run), [])
        self.assertNotIn("Big diff", self.shown(run))

    def test_a_later_round_at_the_target_clears_the_flag(self):
        run = self.again(self.built(501), 501)
        (self.kept() / "qa.exit").write_text("1\n")
        run = self.again(self.engine.advance(run), 500)
        self.assertEqual(run.current["id"], "qa")
        self.assertNotIn("Big diff", self.shown(run))


class Count(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.git("init", "-q", "-b", "main")
        self.write(".gitattributes", "gen.md linguist-generated\n")
        self.write("old.py", "x\n" * 3)
        self.write("node_modules/kept.js", "x\n" * 50)
        self.commit()
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], cwd=self.work, check=True, capture_output=True)

    def write(self, name, text):
        path = self.work / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def count(self):
        return Tools().sized_lines(self.work, "main")

    def test_counts_added_and_deleted_lines_committed_or_not(self):
        (self.work / "old.py").unlink()
        self.write("done.py", "x\n" * 10)
        self.commit()
        self.write("new.py", "x\n" * 7)
        self.assertEqual(self.count(), 3 + 10 + 7)

    def test_leaves_out_generated_files_and_lockfiles(self):
        self.write("gen.md", "x\n" * 600)
        self.write("web/uv.lock", "x\n" * 600)
        self.write("requirements.txt", "x\n" * 2)
        self.assertEqual(self.count(), 2)

    def test_a_mark_the_branch_adds_does_not_count(self):
        self.write(".gitattributes", "gen.md linguist-generated\nmine.py linguist-generated\n")
        self.write("mine.py", "x\n" * 9)
        self.commit()
        self.assertEqual(self.count(), 1 + 9)


if __name__ == "__main__":
    unittest.main()
