import isolation  # noqa: F401
import unittest

import test_move_state as base


class DropReason(base.State):
    def test_the_words_of_a_drop_stay_and_the_step_that_starts_a_stop_moves(self):
        old, new = next(iter(base.move_state.load(base.move_state.TABLES)["steps"].items()))  # so the word swap has no old name to change here
        words, stop = f"{old} it by hand instead", f"{old} still says FAILED after 2 rounds."
        self.write("runs/shop--K-1.json", base.run("K-1", "done", landed="dropped", outcome="dropped", reason=words, outcome_text=words))
        self.write("runs/shop--K-2.json", base.run("K-2", "parked", reason=stop))
        self.apply()
        self.assertEqual(self.read("runs/shop--K-2.json")["reason"], stop.replace(old, new))
        self.assertEqual(self.read("runs/shop--K-1.json")["reason"], words)


if __name__ == "__main__":
    unittest.main()
