import isolation  # noqa: F401
import unittest

from test_hidden_check import WITH_QA, Checked


class SendOnFromARewrite(Checked):
    def writer_stop(self):
        run = self.build(self.to_implement(WITH_QA))
        run = self.build(self.red(run, 1, 0))
        self.tools.replies = ["1 | test | too much"]
        self.write_again(self.red(run, 1, 0), report="Nothing to test.\nVERDICT: BLOCKED\n")
        return self.engine.store.load("repo", "DE-1")

    def test_send_to_implement_goes_to_implement(self):
        run = self.engine.send_to(self.writer_stop(), "implement", "Look at the lock first.")
        self.assertEqual(run.current["id"], "implement")

    def test_send_to_qa_reaches_qa(self):
        run = self.writer_stop()
        seen = len(self.engine.store.history())
        self.engine.send_to(run, "qa", "")
        self.assertIn("qa", [e["step"] for e in self.engine.store.history()[seen:] if e["type"] == "step"])


if __name__ == "__main__":
    unittest.main()
