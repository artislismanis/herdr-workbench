import isolation  # noqa: F401
import json
import sys
import tempfile
import time
import unittest
import unittest.mock
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import cost, transcripts  # noqa: E402

START = datetime(2026, 10, 31, 9, 0, tzinfo=UTC).timestamp()


def entry(id_, minute, usage, model="claude-sonnet-5-5"):
    at = datetime(2026, 10, 31, 9, minute, tzinfo=UTC).isoformat().replace("+00:00", "Z")
    return json.dumps({"type": "assistant", "timestamp": at, "message": {"id": id_, "model": model, "usage": usage}})


def result(value, output=""):
    """A tool's result line: Claude Code's own account of it, beside the output the agent saw."""
    return {"type": "user", "message": {"content": [{"type": "tool_result", "content": output}]}, "toolUseResult": value}


def notice(task):
    return f"<task-notification>\n<task-id>{task}</task-id>\n</task-notification>"


def started_text(task):
    return f"Command running in background with ID: {task}. Async agent launched successfully. agentId: {task}"


def quoted(text):
    """The places a transcript holds text an agent read, ran or wrote."""
    return [
        result({"type": "text", "file": {"content": text}}, text),
        result({"stdout": text, "stderr": ""}, text),
        {"type": "api-request-blob", "content": text},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"content": text}}]}},
    ]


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
        with unittest.mock.patch.object(transcripts, "transcripts", lambda work: self.folder):
            return cost.spent(Path("/w"), START, START + 600)

    def test_a_message_counts_once_at_its_final_size_inside_the_window(self):
        s = self.spent()
        self.assertEqual((s["turns"], s["tokens_in"], s["tokens_out"]), (2, 1301, 100))

    def test_the_session_is_the_one_with_the_most_turns_its_subagents_included(self):
        self.assertEqual(self.spent()["session_id"], "a")
        (self.folder / "b.jsonl").write_text(entry("n1", 2, {"input_tokens": 1}))
        (self.folder / "b" / "subagents").mkdir(parents=True)
        (self.folder / "b" / "subagents" / "x.jsonl").write_text(entry("n2", 2, {"input_tokens": 1}) + "\n" + entry("n3", 3, {"input_tokens": 1}))
        self.assertEqual(self.spent()["session_id"], "b")

    def test_peak_context_is_the_largest_turn_with_a_message_at_its_final_size(self):
        self.assertEqual(self.spent()["peak_context"], 1300)  # m2; old is outside the window
        (self.folder / "b.jsonl").write_text(entry("n1", 2, {"input_tokens": 9000}) + "\n" + entry("n1", 2, {"input_tokens": 2000}))
        self.assertEqual(self.spent()["peak_context"], 2000)

    def test_peak_context_leaves_out_a_synthetic_turn_a_subagent_and_a_turn_outside_the_window(self):
        (self.folder / "b.jsonl").write_text(entry("n1", 2, {"input_tokens": 5000}, "<synthetic>") + "\n" + entry("n2", 59, {"input_tokens": 6000}))
        (self.folder / "sub").mkdir()
        (self.folder / "sub" / "agent.jsonl").write_text(entry("s1", 2, {"input_tokens": 7000}))
        self.assertEqual(self.spent()["peak_context"], 1300)

    def test_a_window_with_no_turns_has_no_peak_context(self):
        (self.folder / "a.jsonl").write_text(entry("old", 59, {"input_tokens": 9}))
        self.assertNotIn("peak_context", self.spent())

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
        with unittest.mock.patch.object(transcripts, "transcripts", return_value=folder):
            self.assertEqual(cost.spent(Path("/w"), 0, 2e10)["model"], "claude-opus-5-5")

    def test_prices_each_kind_of_token(self):
        # 1 in, 100 out, 200 5m writes, 100 1h writes, 1000 reads, at Sonnet 5.5 rates.
        self.assertAlmostEqual(self.spent()["usd"], round((1 * 2 + 100 * 10 + 200 * 2.5 + 100 * 4 + 1000 * 0.1) / 1e6, 4))

    def test_opus_5_6_has_a_price(self):
        self.assertEqual(cost.usd("claude-opus-5-6", {"input_tokens": 1_000_000}), 4)

    def test_a_long_haiku_prompt_costs_more(self):
        short, long = {"input_tokens": 1000}, {"input_tokens": 200_000}
        self.assertAlmostEqual(cost.usd("claude-haiku-5-5", short), 0.0001)
        self.assertAlmostEqual(cost.usd("claude-haiku-5-5", long), 0.1)

    def test_an_unknown_model_is_unpriced_not_free(self):
        self.assertIsNone(cost.usd("claude-new", {"input_tokens": 1}))
        self.assertIn("unpriced", cost.summary([{"type": "spent", "step": "plan", "turns": 1, "tokens_in": 1, "tokens_out": 1, "minutes": 1.0, "usd": None}]))

    def test_transcript_folder_matches_claude_codes_naming(self):
        self.assertEqual(transcripts.transcripts(Path("/home/data/.herdr/worktrees/a/b")).name, "-home-data--herdr-worktrees-a-b")

    def test_summary_lists_rounds_and_a_total(self):
        rounds = [{"type": "spent", "step": s, "turns": 2, "tokens_in": 10, "tokens_out": 5, "minutes": 1.0, "usd": 0.5} for s in ("build", "build")]
        text = cost.summary(rounds)
        self.assertEqual(text.count("build:"), 2)
        self.assertIn("Total: 4 turns, 20 tokens in, 10 out, 2.0 min, $1.00", text)
        self.assertEqual(cost.summary([]), "")

    def test_after_a_restart_it_shows_this_attempt_beside_the_total(self):
        spent = lambda step: {"type": "spent", "step": step, "turns": 2, "tokens_in": 10, "tokens_out": 5, "minutes": 1.0, "usd": 0.5}  # noqa: E731
        text = cost.summary([{"type": "claimed"}, spent("build"), {"type": "claimed"}, spent("build"), spent("review")])
        self.assertIn("This attempt (what the budget counts): 4 turns, 20 tokens in, 10 out, 2.0 min, $1.00", text)
        self.assertIn("Total: 6 turns", text)
        self.assertNotIn("This attempt", cost.summary([{"type": "claimed"}, spent("build")]))


class Synthetic(unittest.TestCase):
    """Claude Code's own messages, such as the usage-limit notice, name no model."""

    def spent(self, *lines):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.jsonl").write_text("\n".join(lines), encoding="utf-8")
            with unittest.mock.patch("workshop.transcripts.transcripts", lambda work: Path(tmp)):
                return cost.spent(Path("/w"), START, START + 3600)

    def test_a_step_with_the_notice_is_priced_and_counts_no_turn_for_it(self):
        turn = entry("m1", 1, {"input_tokens": 1_000_000})
        found = self.spent(turn, entry("m2", 2, {"input_tokens": 0}, "<synthetic>"))
        self.assertEqual((found["turns"], found["model"], found["usd"]), (1, "claude-sonnet-5-5", 2.0))

    def test_a_step_that_is_only_the_notice_cost_nothing(self):
        found = self.spent(entry("m1", 1, {"input_tokens": 0}, "<synthetic>"))
        self.assertEqual((found["turns"], found["model"], found["usd"]), (0, "", 0))


def refused(minute, kind="five_hour", error="usage_limit_reached", resets=START + 7200):
    """The line Claude Code writes when a limit refuses a reply."""
    line = json.loads(entry(f"n{minute}", minute, {"input_tokens": 0}, "<synthetic>"))
    return json.dumps(line | {"error": "rate_limit", "apiError": error, "apiErrorParams": {"rate_limit_info": {"rateLimitType": kind, "resetsAt": resets}}})


def told(minute, text="Usage limit reached · set to continue automatically at 12:30pm", hour=9):
    """Claude Code's own notice that a limit was reached, as a system line."""
    at = datetime(2026, 10, 31, hour, minute, tzinfo=UTC).isoformat().replace("+00:00", "Z")
    return json.dumps({"type": "system", "subtype": "informational", "content": text, "level": "notice", "timestamp": at})


def quoting(minute):
    """What the 267 run's transcript held before the notice: a tool result and a reply that only say the limit was reached."""
    at = datetime(2026, 10, 31, 9, minute, tzinfo=UTC).isoformat().replace("+00:00", "Z")
    text = "You've hit your 5-hour limit · resets 12:30pm"
    quoted_result = {"type": "user", "timestamp": at, "message": {"content": [{"type": "tool_result", "content": text}]}}
    reply = json.loads(entry("r1", minute, {}))
    reply["message"]["content"] = [{"type": "text", "text": "Your Claude usage limit was reached"}]
    return [json.dumps(quoted_result), json.dumps(reply), json.dumps({"type": "last-prompt", "timestamp": at, "content": "Usage limit reached · at 12:30pm"})]


class CutOff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        patch = unittest.mock.patch.dict("os.environ", {"TZ": "UTC"})
        patch.start()
        self.addCleanup(patch.stop)
        time.tzset()
        self.addCleanup(time.tzset)

    def found(self, *lines, since=START, name="a.jsonl"):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines), encoding="utf-8")
        with unittest.mock.patch("workshop.transcripts.transcripts", lambda work: self.folder):
            return transcripts.cut_off(Path("/w"), since)

    def test_the_notice_gives_the_reset(self):
        self.assertEqual(self.found(entry("m1", 1, {}), refused(2)), START + 7200)

    def test_one_from_before_then_doesnt_count(self):
        self.assertEqual(self.found(refused(2), since=START + 600), 0)

    def test_one_followed_by_another_turn_doesnt_count(self):
        self.assertEqual(self.found(refused(2), entry("m2", 3, {})), 0)

    def test_the_last_reply_counts_across_sessions(self):
        self.found(entry("m2", 3, {}), name="b.jsonl")
        self.assertEqual(self.found(refused(2)), 0)

    def test_another_rate_limit_doesnt_count(self):
        self.assertEqual(self.found(refused(2, error=None)), 0)

    def test_the_weekly_limit_gives_its_reset(self):
        self.assertEqual(self.found(refused(2, kind="seven_day", resets=START + 3 * 86400)), START + 3 * 86400)

    def test_another_kind_of_limit_doesnt_count(self):
        self.assertEqual(self.found(refused(2, kind="overage")), 0)

    def test_a_subagents_notice_doesnt_count(self):
        (self.folder / "s").mkdir()
        self.assertEqual(self.found(refused(2), name="s/subagents/agent-a.jsonl"), 0)


class CutOffByNotice(CutOff):
    """A transcript with no refusal, only Claude Code's own notice, as when the 267 run was cut off."""

    NOON = datetime(2026, 10, 31, 12, 30, tzinfo=UTC).timestamp()

    def test_the_notice_alone_gives_its_reset(self):
        self.assertEqual(self.found(*quoting(1), told(2)), self.NOON)

    def test_a_time_of_day_already_gone_is_tomorrows(self):
        self.assertEqual(self.found(told(2, "Usage limit reached · set to continue automatically at 1:30am", hour=23)), datetime(2026, 11, 1, 1, 30, tzinfo=UTC).timestamp())

    def test_an_hour_alone_reads(self):
        self.assertEqual(self.found(told(2, "Usage limit reached · set to continue automatically at 1pm")), datetime(2026, 10, 31, 13, tzinfo=UTC).timestamp())

    def test_the_same_transcript_without_it_gives_nothing(self):
        self.assertEqual(self.found(*quoting(1)), 0)

    def test_text_that_only_quotes_one_gives_nothing(self):
        said = "Usage limit reached · set to continue automatically at 12:30pm"
        for kind in ({"type": "user", "content": said}, {"type": "system", "subtype": "other", "content": said}, {"type": "system", "subtype": "informational", "content": "Run stopped. " + said}, {"type": "last-prompt", "content": said}):
            self.assertEqual(self.found(json.dumps(kind | {"timestamp": "2026-10-31T09:02:00Z"})), 0, kind)

    def test_a_refusals_own_reset_wins_over_the_text(self):
        self.assertEqual(self.found(refused(2, resets=START + 3600), told(2)), START + 3600)

    def test_a_weekly_refusal_before_it_gives_its_reset(self):
        self.assertEqual(self.found(refused(2, kind="seven_day", resets=START + 3 * 86400), told(2, "Usage limit reached · set to continue automatically at 1am")), START + 3 * 86400)

    def test_a_reply_after_it_cancels_it(self):
        self.assertEqual(self.found(told(2), entry("m2", 3, {})), 0)

    def test_a_reset_notice_after_it_cancels_it(self):
        self.assertEqual(self.found(told(2), told(3, "Usage limit reset · Continuing automatically")), 0)

    def test_one_from_before_then_doesnt_count(self):
        self.assertEqual(self.found(told(2), since=START + 600), 0)

    def test_a_time_it_cant_read_gives_nothing(self):
        for text in ("Usage limit reached", "Usage limit reached · set to continue automatically at noon", "Usage limit reached · at 25:99am"):
            self.assertEqual(self.found(told(2, text)), 0, text)

    def test_the_notice_says_the_limit_was_reached_whatever_its_time(self):
        with unittest.mock.patch("workshop.transcripts.transcripts", lambda work: self.folder):
            for lines, reached in (((told(2, "Usage limit reached"),), True), ((refused(2),), True), ((told(2), entry("m2", 3, {})), False), (quoting(1), False)):
                (self.folder / "a.jsonl").write_text("\n".join(lines), encoding="utf-8")
                self.assertEqual(transcripts.limited(Path("/w"), START), reached, lines)

    def test_a_time_more_than_the_window_off_gives_nothing(self):
        self.assertEqual(self.found(told(2, "Usage limit reached · set to continue automatically at 4:00pm")), 0)  # 6h58m on, as a weekly limit's would be


def failed(minute, error="server_error", text="API Error: Connection lost mid-response. The response above may be incomplete.", **more):
    """The line Claude Code writes when the API fails a turn, as 2.1.346 does."""
    at = datetime(2026, 10, 31, 9, minute, tzinfo=UTC).isoformat().replace("+00:00", "Z")
    message = {"id": f"e{minute}", "model": "<synthetic>", "content": [{"type": "text", "text": text}]}
    return json.dumps({"type": "assistant", "timestamp": at, "message": message, "error": error, "isApiErrorMessage": True} | more)


class ApiError(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def found(self, *lines, since=START, name="a.jsonl"):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines), encoding="utf-8")
        with unittest.mock.patch("workshop.transcripts.transcripts", lambda work: self.folder):
            return transcripts.api_error(Path("/w"), since)

    def test_only_a_model_that_cant_be_used_is_a_refused_model(self):
        for error, said in (("model_not_found", "No such model."), ("server_error", "")):
            (self.folder / "a.jsonl").write_text(failed(1, error, "No such model."), encoding="utf-8")
            with self.subTest(error), unittest.mock.patch("workshop.transcripts.transcripts", lambda work: self.folder):
                self.assertEqual(transcripts.model_refused(Path("/w"), START), said)

    def test_a_passing_cause(self):
        for text, more in (
            ("API Error: Connection lost mid-response. The response above may be incomplete.", {"apiError": "connection_failed"}),
            ("Request timed out.", {"apiError": "request_timeout"}),
            ("API Error: 500 Internal server error", {"apiErrorStatus": 500}),
            ("API Error: 503 Service unavailable", {"apiErrorStatus": 503}),
            ("API Error: Repeated 529 Overloaded errors", {"apiErrorStatus": 529}),
            ("API Error: 408 Request timeout", {"error": "unknown", "apiErrorStatus": 408}),
        ):
            with self.subTest(text):
                self.assertEqual(self.found(entry("m1", 1, {}), failed(2, text=text, **more)), (text, True))

    def test_any_other_cause(self):
        for error, more in (
            ("rate_limit", {"apiError": "usage_limit_reached", "apiErrorStatus": 429}),
            ("rate_limit", {"apiErrorStatus": 429}),
            ("authentication_failed", {"apiErrorStatus": 401}),
            ("unknown", {"apiErrorStatus": 400}),
            ("unknown", {"apiError": "unexpected_response"}),
        ):
            with self.subTest(error, **more):
                self.assertEqual(self.found(failed(2, error, "No.", **more)), ("No.", False))

    def test_a_reply_that_quotes_one_gives_nothing(self):
        said = {"type": "assistant", "timestamp": "2026-10-31T09:02:00Z", "message": {"content": [{"type": "text", "text": "API Error: Connection lost"}]}}
        self.assertEqual(self.found(json.dumps(said)), ("", False))

    def test_a_reply_after_it_cancels_it(self):
        self.assertEqual(self.found(failed(2), entry("m2", 3, {})), ("", False))

    def test_the_last_reply_counts_across_sessions(self):
        self.found(entry("m2", 3, {}), name="b.jsonl")
        self.assertEqual(self.found(failed(2)), ("", False))

    def test_one_from_before_then_doesnt_count(self):
        self.assertEqual(self.found(failed(2), since=START + 600), ("", False))

    def test_a_subagents_doesnt_count(self):
        (self.folder / "s").mkdir()
        self.assertEqual(self.found(failed(2), name="s/subagents/agent-a.jsonl"), ("", False))


class Background(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = unittest.mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.folder = transcripts.transcripts(Path("/w"))
        self.folder.mkdir(parents=True)

    def running(self, *lines, since=0):
        text = "\n".join(line if isinstance(line, str) else json.dumps(line) for line in lines)
        (self.folder / "s.jsonl").write_text(text, encoding="utf-8")
        return transcripts.background(Path("/w"), since)

    def test_quoted_notices_start_nothing(self):
        self.assertEqual(self.running(*quoted(started_text("q1"))), set())

    def test_a_start_without_its_notice_is_running(self):
        lines = [
            result({"backgroundTaskId": "put"}),
            result({"backgroundTaskId": "moved", "assistantAutoBackgrounded": True}),
            result({"status": "async_launched", "agentId": "agent"}),
            result({"status": "completed", "agentId": "done"}),
        ]
        self.assertEqual(self.running(*quoted(started_text("q1")), *lines), {"put", "moved", "agent"})

    def test_a_queued_notice_ends_its_task(self):
        line = {"type": "queue-operation", "operation": "enqueue", "content": notice("b1")}
        self.assertEqual(self.running(result({"backgroundTaskId": "b1"}), result({"backgroundTaskId": "b2"}), line), {"b2"})

    def test_a_notice_taken_up_mid_turn_ends_its_task(self):
        line = {"type": "attachment", "attachment": {"commandMode": "task-notification", "prompt": notice("b1")}}
        self.assertEqual(self.running(result({"backgroundTaskId": "b1"}), line), set())

    def test_a_notice_sent_as_a_user_message_ends_its_task(self):
        text = f"[SYSTEM NOTIFICATION]\n{notice('b1')}"
        for content in (text, [{"type": "text", "text": text}]):
            line = {"type": "user", "origin": {"kind": "task-notification"}, "message": {"content": content}}
            self.assertEqual(self.running(result({"backgroundTaskId": "b1"}), line), set())

    def test_only_a_notices_first_task_id_counts(self):
        line = {"type": "queue-operation", "operation": "enqueue", "content": notice("b1") + notice("b2")}
        self.assertEqual(self.running(result({"backgroundTaskId": "b1"}), result({"backgroundTaskId": "b2"}), line), {"b2"})

    def test_stopping_a_task_ends_it(self):
        stop = result({"message": "stopped", "task_id": "b1", "task_type": "local_bash", "command": "sleep 9"})
        self.assertEqual(self.running(result({"backgroundTaskId": "b1"}), stop), set())

    def test_quoted_notices_end_nothing(self):
        for text in (notice("b1"), f"Successfully stopped task: {'b1'}", json.dumps({"task_id": "b1", "task_type": "local_bash"})):
            self.assertEqual(self.running(result({"backgroundTaskId": "b1"}), *quoted(text)), {"b1"})

    def test_only_a_tool_result_on_a_user_line_starts_a_task(self):
        line = {**result({"backgroundTaskId": "b1"}), "type": "assistant"}
        self.assertEqual(self.running(line), set())

    def test_a_task_id_without_its_type_ends_nothing(self):
        other = result({"task_id": "b1"})
        self.assertEqual(self.running(result({"backgroundTaskId": "b1"}), other), {"b1"})

    def test_a_queued_message_that_quotes_a_notice_ends_nothing(self):
        line = {"type": "queue-operation", "operation": "enqueue", "content": f"See this: {notice('b1')}"}
        self.assertEqual(self.running(result({"backgroundTaskId": "b1"}), line), {"b1"})

    def test_only_an_enqueued_operation_ends_a_task(self):
        line = {"type": "queue-operation", "operation": "remove", "content": notice("b1")}
        self.assertEqual(self.running(result({"backgroundTaskId": "b1"}), line), {"b1"})

    def test_unicode_line_breaks_stay_inside_their_line(self):
        odd = "a\u0085b\u2028c\u2029d"
        start = result({"backgroundTaskId": "b1", "stdout": odd})
        end = {"type": "queue-operation", "operation": "enqueue", "content": notice("b1") + odd}
        raw = [json.dumps(line, ensure_ascii=False) for line in (start, end)]  # as Claude Code writes them
        self.assertEqual(self.running(raw[0]), {"b1"})
        self.assertEqual(self.running(*raw), set())

    def test_lines_of_another_shape_are_skipped(self):
        odd = ['{"type": "user", "toolUseRes', "3", "[]", result("Error: no"), {"type": "user", "origin": "human"}, {"type": "attachment", "attachment": None}]
        self.assertEqual(self.running(*odd, result({"backgroundTaskId": "b1"})), {"b1"})

    def test_a_transcript_from_before_the_run_is_left_out(self):
        self.assertEqual(self.running(result({"backgroundTaskId": "b1"}), since=time.time() + 60), set())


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


class Unread(unittest.TestCase):
    """A transcript with everything workshop reads, then each part of it renamed in turn."""

    USAGE = {"input_tokens": 1, "output_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "cache_creation": {"ephemeral_1h_input_tokens": 0}}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def lines(self):
        call = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "sleep 10", "run_in_background": True}}
        turn = json.loads(entry("m1", 1, self.USAGE))
        turn["message"]["content"] = [call]
        ran = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1"}]}, "toolUseResult": {"backgroundTaskId": "b1"}}
        return [turn, ran, {"type": "queue-operation", "operation": "enqueue", "content": notice("b1")}]

    def unread(self, lines, since=0):
        env = {"type": "attachment", "attachment": {"type": "environment", "snapshot": {"scratchpadDirectory": "/tmp/claude-1/s/a/scratchpad"}}}  # the note cleanup reads, which every launch writes
        (self.folder / "s.jsonl").write_text("\n".join(map(json.dumps, [env, *lines])), encoding="utf-8")
        return transcripts.unread(self.folder, since)

    def renamed(self, old, new):
        return self.unread([json.loads(json.dumps(line).replace(old, new)) for line in self.lines()])

    def test_a_whole_transcript_lacks_nothing(self):
        self.assertEqual(self.unread(self.lines()), ([], [*transcripts.LIMIT, transcripts.NOTICE_LIMIT]))

    def test_each_renamed_turn_field_is_named(self):
        for name in ("timestamp", *transcripts.TURN):
            last = name.split(".")[-1]
            self.assertEqual(self.renamed(f'"{last}":', f'"{last}2":')[0], [name], name)

    def test_a_time_it_cant_read_is_named(self):
        self.assertEqual(self.renamed("2026-10-31T09:01:00Z", "soon")[0], ["timestamp"])

    def test_no_assistant_lines_at_all_names_the_type(self):
        self.assertEqual(self.renamed('"assistant"', '"agent"'), (["type 'assistant'"], [transcripts.TASK, transcripts.NOTICE, *transcripts.LIMIT, transcripts.NOTICE_LIMIT]))

    def test_a_renamed_task_id_is_named(self):
        for old, new in (('"backgroundTaskId"', '"taskId"'), ('"toolUseResult"', '"result"'), ('"user"', '"tool"')):
            self.assertEqual(self.renamed(old, new), ([transcripts.TASK], [*transcripts.LIMIT, transcripts.NOTICE_LIMIT]), old)

    def test_a_notice_in_another_shape_is_named(self):
        for old, new in (("task-id>", "id>"), ('"enqueue"', '"queued"'), ('"queue-operation"', '"queue"')):
            self.assertEqual(self.renamed(old, new), ([transcripts.NOTICE], [*transcripts.LIMIT, transcripts.NOTICE_LIMIT]), old)

    def test_the_limits_notice_fields_are_checked_when_a_launch_meets_it(self):
        met = [*self.lines(), json.loads(refused(2)), json.loads(told(2))]
        self.assertEqual(self.unread(met), ([], []))
        for name in transcripts.LIMIT:
            last = name.split(".")[-1]
            self.assertEqual(self.unread([json.loads(json.dumps(line).replace(f'"{last}":', f'"{last}2":')) for line in met]), ([name], []), name)

    def test_a_refusal_without_the_limits_own_notice_names_it(self):
        met = [*self.lines(), json.loads(refused(2))]
        self.assertEqual(self.unread(met), ([transcripts.NOTICE_LIMIT], []))
        for old, new in (('"system"', '"note"'), ('"informational"', '"info"'), ('"content"', '"text"'), ("Usage limit reached", "Limit hit")):
            lines = [*met, json.loads(told(2).replace(old, new))]
            self.assertEqual(self.unread(lines), ([transcripts.NOTICE_LIMIT], []), old)

    def test_a_notice_for_another_task_doesnt_count(self):
        lines = self.lines()
        lines[2]["content"] = notice("b2")
        self.assertEqual(self.unread(lines), ([transcripts.NOTICE], [*transcripts.LIMIT, transcripts.NOTICE_LIMIT]))

    def test_both_renamed_are_both_named(self):
        lines = self.lines()
        lines[1]["toolUseResult"] = {}
        self.assertEqual(self.unread(lines[:2]), ([transcripts.TASK, transcripts.NOTICE], [*transcripts.LIMIT, transcripts.NOTICE_LIMIT]))

    def test_without_a_background_call_that_ran_nothing_is_said_to_be_missing(self):
        unexercised = ([], [transcripts.TASK, transcripts.NOTICE, *transcripts.LIMIT, transcripts.NOTICE_LIMIT])
        turn, ran, _ = self.lines()
        self.assertEqual(self.unread([turn]), unexercised)  # no result yet
        ran["message"]["content"][0]["is_error"] = True
        ran["toolUseResult"] = "Error: denied"
        self.assertEqual(self.unread([turn, ran]), unexercised)
        turn["message"]["content"][0]["input"] = {"command": "sleep 10"}
        self.assertEqual(self.unread([turn]), unexercised)

    def test_an_earlier_launchs_session_is_left_out(self):
        self.assertEqual(self.unread(self.lines(), since=time.time() + 60), (["type 'assistant'"], [transcripts.TASK, transcripts.NOTICE, *transcripts.LIMIT, transcripts.NOTICE_LIMIT]))


if __name__ == "__main__":
    unittest.main()


class Refused(unittest.TestCase):
    def test_only_a_command_the_settings_refused_since_then_counts(self):
        def use(n, command):
            return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"t{n}", "name": "Bash", "input": {"command": command}}]}}

        def result(n, text, at):
            return {"type": "user", "timestamp": at, "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{n}", "is_error": True, "content": text}]}}

        lines = [
            use(1, "git restore a.png && git commit -m x\nbody"),
            result(1, "Permission to use Bash with command git restore a.png && git commit -m x\nbody has been denied.", "2026-12-02T22:58:00Z"),
            use(2, "git push --delete origin x"),
            result(2, "PreToolUse:Bash hook error: blocked", "2026-12-02T22:58:00Z"),
            use(3, "git restore old.png"),
            result(3, "Permission to use Bash with command git restore old.png has been denied.", "2026-12-01T09:00:00Z"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "s.jsonl").write_text("\n".join(json.dumps(line) for line in lines))
            since = datetime(2026, 12, 2, 22, 0, tzinfo=UTC).timestamp()
            self.assertEqual(transcripts.refused(Path(tmp), since), ["git restore a.png && git commit -m x"])


class Timestamp(unittest.TestCase):
    def test_reads_each_form_of_stamp(self):
        utc = datetime(2026, 12, 2, 22, 58, tzinfo=UTC).timestamp()
        self.assertEqual(transcripts.when({"timestamp": "2026-12-02T22:58:00Z"}), utc)
        self.assertEqual(transcripts.when({"timestamp": "2026-12-02T23:58:00+01:00"}), utc)
        self.assertIsInstance(transcripts.when({"timestamp": "2026-12-02T22:58:00"}), float)

    def test_gives_nothing_for_a_missing_or_bad_stamp(self):
        for entry in ({}, {"timestamp": "soon"}, {"timestamp": None}, {"timestamp": 5}):
            self.assertIsNone(transcripts.when(entry), entry)


class Blocks(unittest.TestCase):
    def test_yields_only_the_objects_in_a_list(self):
        entry = {"message": {"content": [{"type": "text"}, "loose", 3, {"type": "tool_use"}]}}
        self.assertEqual(list(transcripts.blocks(entry)), [{"type": "text"}, {"type": "tool_use"}])

    def test_yields_nothing_without_a_list_of_blocks(self):
        for entry in ({"message": {"content": "hello"}}, {"message": "hello"}, {"message": {}}, {}):
            self.assertEqual(list(transcripts.blocks(entry)), [], entry)
