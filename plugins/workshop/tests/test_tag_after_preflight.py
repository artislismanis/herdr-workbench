import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402

WHY = "The clone at /c has a tag named `origin/main`."


class TagDuringPreflight(Case):
    def test_qa_does_not_start_after_a_preflight_that_the_tag_landed_in(self):
        steps = [{"id": "qa", "kind": "command"}]
        run = self.engine.start("repo", "DE-1", self.root, "main", {"name": "x", "steps": steps}, self.source, commands={"qa": "make test", "preflight": "login"})
        self.assertEqual(self.tools.commands, ["login"])
        self.tools.shadow = WHY
        (self.kept() / "qa.preflight").write_text("0\n", encoding="utf-8")
        run = self.engine.advance(run)
        self.assertEqual((self.tools.commands, run.status, run.reason), (["login"], "parked", WHY))


if __name__ == "__main__":
    unittest.main()
