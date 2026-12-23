import isolation  # noqa: F401
import unittest

from test_engine_proof_hidden import TASKS, Hidden


class SameText(Hidden):
    writes_notes = True

    def capped(self, run, first, second):
        for _ in range(3):
            run = self.both(self.build(run), first, second)
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        return self.engine.accept(run)

    def test_a_pass_on_one_line_keeps_the_pass_on_another_with_the_same_text(self):
        run = self.to_implement()
        (self.kept() / "tasks.md").write_text(TASKS.replace("It stays locked.", "A locked account is refused."), encoding="utf-8")
        run = self.capped(run, 1, 0)
        run.status, run.reason = "parked", "The review stopped."
        self.engine.save(run)
        run = self.capped(self.engine.retry(run, to="implement"), 1, 1)
        self.assertEqual(len(run.passed_lines), 2)


if __name__ == "__main__":
    unittest.main()
