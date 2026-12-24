import isolation  # noqa: F401
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

import fakes
from workshop import events, store
from workshop.features import otel

START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


class ModelMark(fakes.Case):
    def setUp(self):
        super().setUp()
        self.day = 0.0
        clock = mock.patch.object(store, "now", lambda: (START + timedelta(days=self.day)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        clock.start()
        self.addCleanup(clock.stop)
        self.run_ = self.start()

    def rounds(self, *models, step="implement", day=0.0):
        self.day = day
        for model in models:
            self.tools.spent = lambda work, since, until, model=model: {"turns": 1, "model": model, "minutes": 1.0, "tokens_in": 1, "tokens_out": 1, "usd": 0.1}
            self.engine._log_spent(self.run_, {"id": step})

    def marks(self):
        return [(e["step"], e["model"]) for e in self.engine.store.history() if e["type"] == "new_model"]

    def test_the_first_round_on_a_model_is_marked_before_its_spend(self):
        self.rounds("opus", "opus")
        self.assertEqual(self.marks(), [("implement", "opus")])
        logged = [e["type"] for e in self.engine.store.history() if e["type"] in ("new_model", "spent")]
        self.assertEqual(logged, ["new_model", "spent", "spent"])

    def test_two_models_in_turn_are_marked_once_each(self):
        self.rounds("opus", "sonnet", "opus", "sonnet")
        self.assertEqual(self.marks(), [("implement", "opus"), ("implement", "sonnet")])

    def test_a_model_is_new_again_after_seven_days_unused(self):
        self.rounds("opus")
        self.rounds("opus", day=6.9)
        self.rounds("opus", day=13.8)
        self.assertEqual(len(self.marks()), 1)
        self.rounds("opus", day=20.9)
        self.assertEqual(len(self.marks()), 2)

    def test_each_step_has_its_own_models(self):
        self.rounds("opus")
        self.rounds("opus", step="ai-review")
        self.assertEqual(self.marks(), [("implement", "opus"), ("ai-review", "opus")])

    def test_a_check_is_no_use_of_a_model(self):
        self.engine.store.event(self.run_, "spent", step="ai-review", check=True, turns=1, model="haiku", tokens_in=1, tokens_out=1, minutes=1.0, usd=0.1)
        self.rounds("haiku", step="ai-review")
        self.assertEqual(self.marks(), [("ai-review", "haiku")])

    def test_a_round_with_no_model_is_not_marked(self):
        self.rounds("")
        self.assertEqual(self.marks(), [])

    def test_the_step_and_the_model_go_to_the_telemetry_store(self):
        self.rounds("opus")
        line = next(e for e in self.engine.store.history() if e["type"] == "new_model")
        sent = {a["key"]: a["value"]["stringValue"] for a in otel.record(line, events.table(), 0)["attributes"]}
        self.assertEqual(sent, {"type": "new_model", "repo": "repo", "ticket": "DE-1", "step": "implement", "model": "opus"})


if __name__ == "__main__":
    unittest.main()
