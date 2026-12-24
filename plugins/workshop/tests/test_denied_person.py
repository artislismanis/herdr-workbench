import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402


class Person(Case):
    def test_a_retry_note_keeps_the_words_of_the_person(self):
        token = "ghp_" + "a1B2" * 9  # in parts, so no scanner reads it as real
        run = self.start()
        self.tools.denied_text = {"a": "git status && git push --force"}
        self.engine._park(run, "tasks failed", "failed")
        self.engine.save(run)
        self.engine.retry(run, f"Run git status first, not with {token}")
        log = (self.engine.store.root / "events.jsonl").read_text(encoding="utf-8")
        said = "\n".join(self.source.sent)
        for out in (said, log):
            self.assertIn("Run git status first", out)
            self.assertNotIn(token, out)


if __name__ == "__main__":
    unittest.main()
