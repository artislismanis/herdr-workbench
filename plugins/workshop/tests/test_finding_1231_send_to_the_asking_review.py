import isolation  # noqa: F401
import unittest

import test_send_to
from test_retry_hooks_person import TERMINAL


class AskingReview(test_send_to.Sends):
    def test_send_to_the_asking_review_names_no_command_its_question_refuses(self):
        self.at("ai-review", "waiting", reason="ai-review asks: Is it right?")
        _, _, err = self.run_main("send-to", "repo/DE-1", "ai-review", "Again", **TERMINAL)
        self.assertNotIn("workshop retry", err)


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_") and name not in vars(AskingReview)]:
    setattr(AskingReview, name, None)  # its tests run in test_send_to.py


if __name__ == "__main__":
    unittest.main()
