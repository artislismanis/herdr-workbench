import json
import sys
import tempfile
import unittest
import unittest.mock
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import cost  # noqa: E402

START = datetime(2026, 10, 31, 9, 0, tzinfo=UTC).timestamp()


def entry(id_, minute, usage, model="claude-sonnet-5-5"):
    at = datetime(2026, 10, 31, 9, minute, tzinfo=UTC).isoformat().replace("+00:00", "Z")
    return json.dumps({"type": "assistant", "timestamp": at, "message": {"id": id_, "model": model, "usage": usage}})


class Spent(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "a.jsonl").write_text(
            "\n".join(
                [
                    entry("m1", 1, {"input_tokens": 1, "output_tokens": 5}),
                    entry("m1", 1, {"input_tokens": 1, "output_tokens": 100}),
                    "not json",
                    json.dumps({"type": "assistant", "timestamp": "2026-10-31T09:01:00+00:00", "message": None}),
                    entry("m2", 2, {"cache_read_input_tokens": 1000, "cache_creation_input_tokens": 300, "cache_creation": {"ephemeral_1h_input_tokens": 100}}),
                    entry("old", 59, {"output_tokens": 999}),
                ]
            ),
            encoding="utf-8",
        )

    def spent(self):
        with unittest.mock.patch.object(cost, "transcripts", lambda work: self.folder):
            return cost.spent(Path("/w"), START, START + 600)

    def test_a_message_counts_once_at_its_final_size_inside_the_window(self):
        s = self.spent()
        self.assertEqual((s["turns"], s["tokens_in"], s["tokens_out"]), (2, 1301, 100))

    def test_splits_cache_writes_by_how_long_they_last(self):
        s = self.spent()
        self.assertEqual((s["cache_write_5m"], s["cache_write_1h"]), (200, 100))

    def test_setup_is_the_first_input_of_a_session_that_starts_in_the_window(self):
        self.assertEqual(self.spent()["setup_tokens"], 1)  # m1, the first turn
        (self.folder / "b.jsonl").write_text(entry("n1", 0, {"input_tokens": 7, "cache_read_input_tokens": 3}) + "\n" + entry("n2", 3, {"input_tokens": 500}))
        self.assertEqual(self.spent()["setup_tokens"], 10)  # the earliest new session

    def test_a_session_from_before_the_window_or_a_subagent_has_no_setup(self):
        before = json.dumps({"type": "assistant", "timestamp": "2026-10-31T08:00:00+00:00", "message": {"id": "b", "usage": {"input_tokens": 9}}})
        (self.folder / "a.jsonl").write_text(before + "\n" + entry("m1", 1, {"input_tokens": 1}))
        (self.folder / "sub").mkdir()
        (self.folder / "sub" / "agent.jsonl").write_text(entry("s1", 2, {"input_tokens": 4}))
        s = self.spent()
        self.assertNotIn("setup_tokens", s)
        self.assertEqual(s["turns"], 2)  # the subagent's spend still counts

    def test_records_the_model_most_turns_used(self):
        folder = Path(tempfile.mkdtemp())
        lines = [{"type": "assistant", "timestamp": "2026-10-31T12:00:00+00:00", "message": {"id": str(n), "model": model, "usage": {}}} for n, model in enumerate(("claude-haiku-5-5", "claude-opus-5-5", "claude-opus-5-5"))]
        (folder / "s.jsonl").write_text("\n".join(json.dumps(line) for line in lines))
        with unittest.mock.patch.object(cost, "transcripts", return_value=folder):
            self.assertEqual(cost.spent(Path("/w"), 0, 2e10)["model"], "claude-opus-5-5")

    def test_prices_each_kind_of_token(self):
        # 1 in, 100 out, 200 5m writes, 100 1h writes, 1000 reads, at Sonnet 5.5 rates.
        self.assertAlmostEqual(self.spent()["usd"], round((1 * 2 + 100 * 10 + 200 * 2.5 + 100 * 4 + 1000 * 0.1) / 1e6, 4))

    def test_a_long_haiku_prompt_costs_more(self):
        short, long = {"input_tokens": 1000}, {"input_tokens": 200_000}
        self.assertAlmostEqual(cost.usd("claude-haiku-5-5", short), 0.0001)
        self.assertAlmostEqual(cost.usd("claude-haiku-5-5", long), 0.1)

    def test_an_unknown_model_is_unpriced_not_free(self):
        self.assertIsNone(cost.usd("claude-new", {"input_tokens": 1}))
        self.assertIn("unpriced", cost.summary([{"type": "spent", "step": "plan", "turns": 1, "tokens_in": 1, "tokens_out": 1, "minutes": 1.0, "usd": None}]))

    def test_transcript_folder_matches_claude_codes_naming(self):
        self.assertEqual(cost.transcripts(Path("/home/data/.herdr/worktrees/a/b")).name, "-home-data--herdr-worktrees-a-b")

    def test_summary_lists_rounds_and_a_total(self):
        rounds = [{"type": "spent", "step": s, "turns": 2, "tokens_in": 10, "tokens_out": 5, "minutes": 1.0, "usd": 0.5} for s in ("build", "build")]
        text = cost.summary(rounds)
        self.assertEqual(text.count("build:"), 2)
        self.assertIn("Total: 4 turns, 20 tokens in, 10 out, 2.0 min, $1.00", text)
        self.assertEqual(cost.summary([]), "")



class Background(unittest.TestCase):
    def test_work_started_in_the_background_counts_until_its_notice_arrives(self):
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": tmp}):
            folder = cost.transcripts(Path("/w"))
            folder.mkdir(parents=True)
            lines = [
                "Command running in background with ID: b1. Output is being written to",
                "Command did not complete within its 600s timeout and was moved to the background (ID: b2).",
                "Async agent launched successfully. (This tool result is internal metadata)\\nagentId: a3 (internal ID",
                "agentId: s4 (use SendMessage to continue)",
                "<task-notification><task-id>b1</task-id><status>completed</status>",
                "Command running in background with ID: b5. Output is being written to",
                '{"message":"Successfully stopped task: b5 (pgrep -af run-local)"}',
            ]
            (folder / "t.jsonl").write_text("\n".join(json.dumps({"text": line}) for line in lines))
            self.assertEqual(cost.background(Path("/w"), 0), {"b2", "a3"})
            self.assertEqual(cost.background(Path("/w"), 9e12), set())


class ByStep(unittest.TestCase):
    def spent(self, step, usd):
        return {"type": "spent", "step": step, "usd": usd}

    def test_this_runs_dollars_by_step_largest_first(self):
        events = [self.spent("tasks", 50.0), {"type": "claimed"}, self.spent("tasks", 2.0), self.spent("implement", 7.5), {"type": "claimed_review"}, self.spent("implement", 7.5), self.spent("lead", 0.1)]
        self.assertEqual(list(cost.by_step(events).items()), [("implement", 15.0), ("tasks", 2.0), ("lead", 0.1)])
        self.assertEqual(cost.total(events), 17.1)
        self.assertEqual(cost.breakdown(events), "implement $15.00, tasks $2.00, lead $0.10")

    def test_an_unpriced_round_counts_as_0_and_says_so(self):
        events = [self.spent("implement", None), self.spent("tasks", 2.0)]
        self.assertEqual(cost.total(events), 2.0)
        self.assertEqual(cost.breakdown(events), "tasks $2.00, implement $0.00, plus unpriced")


if __name__ == "__main__":
    unittest.main()
