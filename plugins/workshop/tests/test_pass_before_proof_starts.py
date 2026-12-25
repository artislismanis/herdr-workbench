import isolation  # noqa: F401
import unittest
from dataclasses import replace

import fakes  # noqa: F401  first, as test_engine_proof_hidden alone meets an import loop
from test_engine_proof_hidden import Hidden


class PassBeforeProofStarts(Hidden):
    writes_notes = True

    def test_a_stop_before_proof_starts_passes_no_line_from_the_round_before(self):
        run = self.both(self.to_proof(), 1)
        self.assertEqual(run.current["id"], "build")
        self.engine.store.save(replace(run, key="DE-0", stands="finished", landed="dropped"))  # the layer below is dropped while the build works
        run.below = "DE-0"
        self.engine.save(run)
        run = self.build(run)
        self.assertEqual((run.stands, run.current["id"], run.phase), ("stop", "proof", ""))
        self.assertEqual(self.engine.accept(run).passed_lines, [])

    def test_a_send_back_from_a_proof_stop_takes_its_failures_with_it(self):
        run = self.both(self.to_proof(), 1)
        for _ in range(2):
            run = self.both(self.build(run), 1)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "proof"))
        run = self.engine.retry(run, to="build")
        self.engine.store.save(replace(run, key="DE-0", stands="finished", landed="dropped"))
        run.below = "DE-0"
        self.engine.save(run)
        run = self.build(run)
        self.assertEqual((run.stands, run.current["id"], run.phase), ("stop", "proof", ""))
        self.assertEqual(self.engine.accept(run).passed_lines, [])


if __name__ == "__main__":
    unittest.main()
