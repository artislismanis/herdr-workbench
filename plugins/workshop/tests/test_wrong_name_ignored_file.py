import isolation  # noqa: F401
import subprocess
from pathlib import Path

from test_engine_proof import TEST, Proving, built
from workshop.tools import Tools

WRONG = "ERROR: nope (unittest.loader._FailedTest.nope)\nAttributeError: no attribute 'nope'\n\nRan 1 test in 0.000s\n\nFAILED (errors=1)"


class TrackedButIgnored(Proving):
    def test_a_change_to_a_tracked_ignored_file_means_qa_again(self):
        self.commands = {"test": 'python3 -m unittest "$TEST"', "qa": "make qa"}
        self.tools.snapshot = lambda work: Tools.snapshot(None, Path(work))
        self.tools.proof_snapshot = lambda work: Tools.proof_snapshot(None, Path(work))
        work = self.tools.work
        work.mkdir(exist_ok=True)
        git = ["git", "-C", str(work), "-c", "user.name=t", "-c", "user.email=t@example.test"]
        subprocess.run([*git, "init", "-q"], check=True)
        (work / ".gitignore").write_text("*.cfg\n", encoding="utf-8")
        (work / "kept.cfg").write_text("one\n", encoding="utf-8")
        subprocess.run([*git, "add", "-f", ".gitignore", "kept.cfg"], check=True)
        subprocess.run([*git, "commit", "-qm", "base"], check=True)
        run = self.to_proof()
        (self.kept() / "qa.exit").write_text("0\n", encoding="utf-8")
        run = self.engine.advance(run)
        run = self.ran(self.ran(run, "base", 1), "head", 1, WRONG)
        (work / "kept.cfg").write_text("two\n", encoding="utf-8")
        run = self.finish_agent(run, run.step_agent, "implement", built(regression=TEST))
        self.assertEqual((run.current["id"], self.tools.commands.count("make qa")), ("qa", 2))


del Proving
