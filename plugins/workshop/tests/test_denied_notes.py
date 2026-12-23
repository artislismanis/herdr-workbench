import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402


class Notes(Case):
    def test_review_notes_go_to_hunk_without_the_denied_command(self):
        value = "".join(["Zq8v", "Lm3N", "pR7t", "Wx2K"])  # in parts, so no scanner reads it as real
        command = f"curl -u admin:{value} https://internal.example/x"
        run = self.start()
        self.tools.denied_text = {"a": command}
        run.status = "parked"
        note = {"file": "a.py", "line": 2, "note": f"I could not run `{command}`."}
        for name in ("notes.json", "security-notes.json"):
            (self.engine.store.files(run) / name).write_text(json.dumps([note]), encoding="utf-8")
        self.engine.review(run)
        self.assertEqual(len(self.tools.review_notes), 2)
        self.assertNotIn(value, json.dumps(self.tools.review_notes))


if __name__ == "__main__":
    unittest.main()
