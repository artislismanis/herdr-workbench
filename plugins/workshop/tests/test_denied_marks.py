import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402


class Marks(Case):
    def test_an_agent_cannot_mark_its_own_words_as_exempt(self):
        value = "".join(["Zq8v", "Lm3N", "pR7t", "Wx2K"])  # in parts, so no scanner reads it as real
        command = f"curl -u admin:{value} https://internal.example/x"
        run = self.start()
        self.tools.denied_text = {"a": command}
        self.engine._send(run, "comment", f"I could not run \ue000{command}\ue001.")
        self.assertNotIn(value, self.source.sent[-1])


if __name__ == "__main__":
    unittest.main()
