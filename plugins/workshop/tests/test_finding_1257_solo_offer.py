"""F6 of 1257: a run with no split pane reads the offer workshop closes as a prompt of the person's."""

import isolation  # noqa: F401
import unittest

import test_stop_answer
import test_send_to
from test_retry_hooks_person import TERMINAL


class SoloOffer(test_stop_answer.PromptUp):
    def test_an_offer_in_the_one_pane_of_a_solo_run_stops_no_answer(self):
        run = self.asking("build")
        run.preparing, run.step_pane = True, ""  # as a solo run starts a fresh agent: in the pane of the run
        self.engine.save(run)
        self.assertTrue(run.solo)
        self.tools.prompt = lambda name, text: self.tools.prompts.append((name, text))  # as the real one closes the offer first
        self.tools.screen_text = lambda pane: "Not now | Don't show again" if pane == run.pane else ""
        code, _, err = self.run_main("answer", "repo/DE-1", "Use v2", **TERMINAL)
        self.assertEqual(code, 0, err)


for name in {*dir(test_send_to.Sends), *dir(test_stop_answer.PromptUp)}:
    if name.startswith("test_"):
        setattr(SoloOffer, name, None)  # these run in their own files


if __name__ == "__main__":
    unittest.main()
