import isolation  # noqa: F401
import unittest

from test_engine_proof_hidden import CODE, ENTRIES, Hidden


class OldPathPosted(Hidden):
    def test_a_stop_for_quoting_an_older_test_puts_no_test_path_on_the_ticket(self):
        run = self.to_proof()
        run.status, run.reason = "parked", "The proof stopped."
        self.engine.save(run)
        run = self.engine.retry(run, "The design changed.", to="acceptance-tests")
        self.write_tests([{"line": n, "reason": "No way."} for n in (1, 2, 3)])
        for _ in range(2):  # sent back once, then the run stops
            run = self.finish_agent(run, run.step_agent, "acceptance-tests", f"{CODE}\nVERDICT: READY\n")
        self.assertEqual(run.status, "parked", run.reason)
        posted = "\n".join(self.source.sent)
        self.assertIn("test code", self.file("hidden-tests/stop-reason.md"))
        for entry in ENTRIES[:2]:
            self.assertNotIn(entry["files"][0], posted)


if __name__ == "__main__":
    unittest.main()
