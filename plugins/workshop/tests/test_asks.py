"""The list of open decisions, read and answered through the command line: features/asks.md."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import random
import re
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_patch import cli_patch  # noqa: E402
from fakes import FakeTools  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop import settle, stopcards, workstreams  # noqa: E402
from workshop.boardview import moved_at  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_base import WORK_ITEM_CLOSED  # noqa: E402
from workshop.features import asks  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run, Store  # noqa: E402

PIPELINE = {"name": "x", "steps": [{"id": "plan", "kind": "agent", "prompt": "tasks.md"}, {"id": "approve", "kind": "gate", "report": "plan"}, {"id": "verify", "kind": "agent", "prompt": "ai-review.md"}]}
PR = "https://github.com/o/r/pull/9"
CARD = "Ask: Which table holds widgets?\nWhy now: Two tables could hold them.\nOption 1: Use the existing table.\nOption 2: Add a new table.\nRecommendation: 2, it keeps them apart.\n"
LEAD = CARD + "Holds up: r/1 and r/2 wait.\n"


class Listed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        config = self.tmp / "config.toml"
        config.write_text("[repos.r]\npath = '/'\n", encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": tmp.name, "CLAUDECODE": "1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("WORKSHOP_VIA", None)
        self.store = Store(cli.state_root())

    def save(self, key="1", stands="stop", step=2, **fields):
        fields.setdefault("reason", "The verify step failed.")
        run = Run("r", key, "/x", "main", PIPELINE, stands=stands, step=step, **fields)
        self.store.save(run)
        return run

    def stop(self, key="1", **fields):
        run = self.save(key, **fields)
        self.store.event(run, "stop" if run.stands == "stop" else "wait", reason=run.reason)
        return run

    def pr(self, **fields):
        self.store.write("board.json", {"prs": {"items": [{"repo": "r", "number": 9, "title": "A change", "url": PR, "head": "abc1234", "mine": True, "move": "you", "state": "approved", "checks": "SUCCESS", "updated": "2026-11-01T10:00:00Z", **fields}]}})

    def run_main(self, *argv, via=""):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"WORKSHOP_VIA": via} if via else {}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def listed(self):
        code, out, err = self.run_main("needs-you", "--json")
        self.assertEqual(code, 0, err)
        return json.loads(out)["decisions"]

    def only(self):
        found = self.listed()
        self.assertEqual(len(found), 1, found)
        return found[0]

    def decided(self):
        return [e for e in self.store.history() if e["type"] == "decided"]

    def test_a_stopped_run_a_gate_a_pr_and_a_lead_question_are_each_one_entry(self):
        self.stop("1")
        self.stop("2", stands="wait", step=1, reason="Accept the plan?")
        self.save("3", stands="working", your_turn=True, reason="")
        self.pr()
        (self.tmp / "card.md").write_text(LEAD, encoding="utf-8")
        self.assertEqual(self.run_main("ask", str(self.tmp / "card.md"))[0], 0)
        found = {one["kind"]: one for one in self.listed()}
        self.assertEqual(sorted(found), ["gate", "lead", "merge", "stop", "talk"])
        self.assertEqual(found["merge"]["ref"], PR)
        self.assertEqual(found["lead"]["recommendation"], {"option": 2, "why": "it keeps them apart."})
        self.assertEqual([o["text"].split(":")[0] for o in found["stop"]["options"]], ["Run it again (recommended)"])

    def test_a_run_and_its_pr_are_one_entry(self):
        self.save("1", stands="finished", pr=PR, reason="")
        self.pr()
        self.assertEqual(self.only()["kind"], "draft")

    def test_a_row_only_a_key_clears_has_a_number_and_decide_names_the_key(self):
        for kind, fields, way in (
            ("review", {"mine": False, "state": "needs review"}, f"workshop pr {PR}"),
            ("fix", {"state": "checks failing", "checks": "FAILURE"}, f"workshop fix-ci {PR}"),
            ("respond", {"state": "comments to address"}, f"workshop reply {PR}"),
            ("respond", {"state": "re-review"}, f"workshop rerequest {PR}"),
            ("ready", {"state": "draft"}, f"gh pr ready {PR}"),
        ):
            with self.subTest(kind, state=fields["state"]):
                self.pr(**fields, threads=0, reviews={}, beaten=[])
                self.refuses(kind, way)
        self.store.write("board.json", {})
        self.store.write("base-merges.json", {PR: {"repo": "r", "slug": "o/r", "branch": "main", "commit": "c1", "at": 1.0, "red": ["ci"], "red_at": 1.0, "done": True}})
        self.refuses("red", "Press enter on it")

    def refuses(self, kind, way):
        one = self.only()
        self.assertEqual((one["kind"], one["ref"], one["options"]), (kind, PR, []))
        with cli_patch("begin_reply") as sent:
            code, _, err = self.run_main("decide", str(one["number"]), "yes")
        self.assertEqual((code, self.decided()), (1, []))
        self.assertIn(way, err)
        sent.assert_not_called()
        self.assertEqual(self.only()["number"], one["number"])

    def test_a_number_stays_and_a_new_stop_gets_a_new_one(self):
        self.stop("1")
        first = self.only()["number"]
        self.stop("2")
        self.assertIn(first, [one["number"] for one in self.listed()])
        self.stop("1")
        self.assertNotIn(first, [one["number"] for one in self.listed()])
        code, _, err = self.run_main("decide", str(first), "yes")
        self.assertEqual(code, 1)
        self.assertIn("is gone", err)

    def test_numbers_wrap_past_999_and_two_readers_agree(self):
        self.stop("1")
        self.stop("2")
        self.store.write(asks.STATE, {"next": 999, "rows": {}})
        found = []
        readers = [threading.Thread(target=lambda: found.append(sorted((one.ref, one.number) for one in asks.listing(mock.Mock(store=Store(cli.state_root())), {})))) for _ in range(2)]
        with mock.patch.object(asks, "cards", return_value=[asks.Ask("r/1", "Q?", (), (), "", "retry")]):
            for reader in readers:
                reader.start()
            for reader in readers:
                reader.join()
        self.assertEqual(found[0], found[1])
        self.assertEqual(sorted(number for _, number in found[0]), [1, 999])

    def test_a_lead_question_is_ordered_by_the_runs_it_names(self):
        self.stop("1")
        (self.tmp / "card.md").write_text(LEAD, encoding="utf-8")
        self.run_main("ask", str(self.tmp / "card.md"))
        self.assertEqual([one["kind"] for one in self.listed()], ["lead", "stop"])

    def test_what_more_runs_wait_on_comes_first_and_says_so(self):
        self.stop("1")
        self.stop("2")
        self.save("3", stands="working", below="2")
        self.save("4", stands="working", below="3")
        first, second = self.listed()
        self.assertEqual((first["ref"], first["holds_up"]), ("r/2", "r/3, r/4 wait on this."))
        self.assertEqual(second["holds_up"], "Only this run waits.")

    def test_yes_sends_the_recommendation_and_logs_it_once(self):
        self.stop("1")
        number = self.only()["number"]

        def carried_on(engine, run, *args, **kwargs):
            run.stands = "working"
            engine.store.save(run)
            return run

        with mock.patch("workshop.engine.Engine.retry", autospec=True, side_effect=carried_on), mock.patch("workshop.engine.Engine.explain", return_value=""):
            code, _, err = self.run_main("decide", str(number), "yes")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.listed(), [])
        self.assertEqual([(e["decision"], e["via"], e["choice"].split(":")[0]) for e in self.decided()], [(number, "chat", "Run it again (recommended)")])

    def test_an_old_command_logs_one_event_and_says_where_from(self):
        self.stop("1", stands="wait", step=1, reason="Accept the plan?")

        def carried_on(engine, run, *args, **kwargs):
            run.stands = "working"
            engine.store.save(run)
            return run

        with mock.patch("workshop.engine.Engine.approve", autospec=True, side_effect=carried_on), mock.patch("workshop.engine.Engine.explain", return_value=""):
            code, _, err = self.run_main("approve", "r/1", "accept it", via="board")
        self.assertEqual(code, 0, err)
        self.assertEqual([(e["via"], e["choice"]) for e in self.decided()], [("card", "approve accept it")])

    def test_a_command_that_fails_keeps_the_entry_and_logs_nothing(self):
        self.stop("1")
        number = self.only()["number"]
        with mock.patch("workshop.engine.Engine.retry", side_effect=ToolError("no")):
            self.assertEqual(self.run_main("decide", str(number), "yes")[0], 1)
        self.assertEqual(self.only()["number"], number)
        self.assertEqual(self.decided(), [])

    def overtaken(self, rival, *argv):
        """`argv`, with `rival` answering the same row while it waits for the lock."""
        real, waiting = cli.take_turn, [rival]

        def turn(*args, **kwargs):
            if waiting:
                self.assertEqual(self.run_main(*waiting.pop(), via="board")[0], 0)
            real(*args, **kwargs)

        with mock.patch.object(cli, "take_turn", turn):
            return self.run_main(*argv)

    def test_an_answer_that_waited_never_lands_on_the_next_question(self):
        for command, step, reason, rival, words in (
            ("retry", 2, "The verify step failed.", ("retry", "r/1"), "yes"),
            ("reject", 1, "Accept the plan?", ("send-to", "r/1", "Split it"), "Split it"),
        ):
            with self.subTest(command):
                self.stop("1", stands="stop" if command == "retry" else "wait", step=step, reason=reason)
                number = str(self.only()["number"])
                before = len(self.decided())

                def asks_again(engine, run, *args, **kwargs):
                    self.store.event(run, "stop" if run.stands == "stop" else "wait", reason=run.reason)
                    return run

                with mock.patch(f"workshop.engine.Engine.{command}", autospec=True, side_effect=asks_again) as sent, mock.patch("workshop.engine.Engine.explain", return_value=""):
                    code, _, err = self.overtaken(rival, "decide", number, words)
                self.assertEqual(code, 1)
                self.assertIn(f"Decision {number} is gone.", err)
                self.assertEqual((sent.call_count, len(self.decided()) - before), (1, 1))

    def test_an_answer_command_that_waited_never_lands_on_the_next_question(self):
        self.stop("1", stands="wait", step=0, reason=f"plan asks: {CARD}")

        def asks_again(engine, run, *args, **kwargs):
            self.store.event(run, "wait", reason=run.reason)
            return run

        with mock.patch("workshop.engine.Engine.answer", autospec=True, side_effect=asks_again) as sent, mock.patch("workshop.engine.Engine.explain", return_value=""):
            code, _, err = self.overtaken(("answer", "r/1", "The first one"), "answer", "r/1", "The second one")
        self.assertEqual((code, sent.call_count, [e["choice"] for e in self.decided()]), (1, 1, ["The first one"]), err)

    def test_a_go_that_waited_never_merges_a_head_nobody_saw(self):
        run = self.stop("1", stands="wait", step=2, reason="Merge these?")
        folder = self.store.files(run)
        (folder / "merges.md").write_text(f"{PR}\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({PR: "aaaaaaa"}), encoding="utf-8")
        one = self.only()
        option = str(next(o["number"] for o in one["options"] if o["text"].startswith("Approve and merge")))
        github = FakeTools(self.tmp)
        with cli_patch("Tools", return_value=github), mock.patch.object(github, "pr_state", return_value={"state": "OPEN"}), mock.patch.object(github, "checks", return_value=("bbbbbbb", [])), mock.patch.object(github, "approve", create=True) as approved, mock.patch.object(github, "merge", create=True) as merged, mock.patch.object(asks, "merge_refusal", return_value=""), mock.patch("workshop.merging.repo_of", return_value=("r", "9")), mock.patch.object(asks, "repo_of", return_value=("r", "9")):
            code, _, err = self.overtaken(("merge-listed", "r/1"), "decide", str(one["number"]), option)
        self.assertEqual(code, 1, err)
        self.assertIn("is gone", err)
        approved.assert_not_called()
        merged.assert_not_called()
        self.assertIn("bbbbbbb", self.only()["ask"])

    def test_several_questions_refuse_a_bare_number(self):
        self.stop("1", stands="wait", step=0, reason=f"plan asks: {CARD}{CARD.replace('widgets', 'gadgets')}")
        one = self.only()
        self.assertEqual(one["options"], [])
        code, _, err = self.run_main("decide", str(one["number"]), "1")
        self.assertEqual(code, 1)
        self.assertIn("Which table holds gadgets?", err)

    def test_a_merge_the_lead_may_not_make_waits_for_your_key(self):
        self.pr()
        number = self.only()["number"]
        with cli_patch("repo_of", return_value=("r", "9")), cli_patch("merge") as merged:
            code, _, err = self.run_main("decide", str(number), "yes")
        self.assertEqual(code, 0, err)
        merged.assert_not_called()
        self.assertEqual((self.only()["your_key"], self.only()["choice"]), ("M", "Merge it"))
        self.assertEqual(self.decided(), [])
        with mock.patch.object(asks, "repo_of", return_value=("r", "9")), cli_patch("merge", side_effect=lambda engine, cfg, url, sha: engine.store.write("landed.json", {url: sha}) or "Merged."):
            code, _, err = self.run_main("merge", PR, "abc1234", via="board")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.listed(), [])
        self.assertEqual([e["via"] for e in self.decided()], ["card"])

    def test_your_own_merge_takes_the_row_off_before_github_is_read_again(self):
        for argv in (("decide", "1", "yes"), ("merge", PR, "abc1234")):
            with self.subTest(argv[0]):
                self.store.write(asks.STATE, {})
                self.pr()
                number = self.only()["number"]
                with mock.patch.object(asks, "repo_of", return_value=("r", "9")), cli_patch("merge", return_value="Merged."):
                    code, _, err = self.run_main(*(str(number) if word == "1" else word for word in argv), via="board")
                self.assertEqual(code, 0, err)
                self.assertEqual(self.listed(), [])
        self.assertEqual([e["via"] for e in self.decided()], ["card", "card"])

    def test_a_merge_of_an_updated_head_does_not_bring_the_row_back(self):
        self.pr()
        self.store.write("landed.json", {PR: "def5678"})
        self.assertEqual(self.listed(), [])

    def test_the_merge_you_make_after_a_refusal_takes_the_row_off(self):
        self.pr()
        number = str(self.only()["number"])
        github = FakeTools(self.tmp)
        with cli_patch("Tools", return_value=github), mock.patch.object(github, "pr_state", return_value={"state": "OPEN", "isDraft": False, "baseRefName": "main", "reviewDecision": "APPROVED"}), mock.patch.object(github, "look_alikes"), mock.patch.object(github, "checks", return_value=("abc1234", [{"name": "build", "state": "SUCCESS", "link": ""}])), mock.patch.object(github, "open_threads", create=True, return_value=0), mock.patch.object(github, "stale_below", create=True, return_value=None), mock.patch.object(github, "against_base", create=True, return_value={"branch": "main", "base": "b1", "behind": 0, "files": []}), mock.patch.object(github, "merge", create=True) as merged, mock.patch.object(asks, "repo_of", return_value=("r", "9")), cli_patch("repo_of", return_value=("r", "9")):
            self.run_main("decide", number, "yes")
            merged.assert_not_called()
            self.assertEqual(self.only()["your_key"], "M")
            code, _, err = self.run_main("decide", number, "yes", via="board")
        self.assertEqual(code, 0, err)
        merged.assert_called_once()
        self.assertEqual(self.listed(), [])
        self.assertEqual([e["via"] for e in self.decided()], ["card"])

    def test_your_merge_of_listed_prs_takes_the_row_off(self):
        for argv in (("decide", "NUMBER", "OPTION"), ("merge-listed", "r/1")):
            with self.subTest(argv[0]):
                run = self.stop("1", stands="wait", step=2, reason="Merge these?")
                (self.store.files(run) / "merges.md").write_text(f"{PR}\n", encoding="utf-8")
                one = self.only()
                words = {"NUMBER": str(one["number"]), "OPTION": str(next(o["number"] for o in one["options"] if o["text"].startswith("Approve and merge")))}
                before = len(self.decided())

                def carried_on(engine, found, *args, **kwargs):
                    found.stands = "working"
                    engine.store.save(found)
                    return found

                github = FakeTools(self.tmp)
                with cli_patch("Tools", return_value=github), mock.patch.object(github, "pr_state", return_value={"state": "MERGED"}), mock.patch("workshop.engine.Engine.answer", autospec=True, side_effect=carried_on):
                    code, _, err = self.run_main(*(words.get(word, word) for word in argv), via="board")
                self.assertEqual(code, 0, err)
                self.assertEqual(self.listed(), [])
                self.assertEqual([e["via"] for e in self.decided()[before:]], ["card"])

    def test_a_lead_question_is_recorded_or_dropped(self):
        (self.tmp / "card.md").write_text(LEAD, encoding="utf-8")
        for _ in range(2):
            self.run_main("ask", str(self.tmp / "card.md"))
        first, second = [one["number"] for one in self.listed()]
        code, out, _ = self.run_main("decide", str(first), "1")
        self.assertEqual((code, out), (0, "Which table holds widgets?\nUse the existing table.\n"))
        self.assertEqual(self.run_main("ask", "drop", str(second))[0], 0)
        self.assertEqual(self.listed(), [])
        self.assertEqual(len(self.decided()), 1)

    def test_a_faulty_card_adds_nothing(self):
        for text, said in ((CARD, "Holds up"), (LEAD.replace("Which table holds widgets?", "word " * 16), "16 words"), (LEAD + LEAD, "one card")):
            (self.tmp / "card.md").write_text(text, encoding="utf-8")
            code, _, err = self.run_main("ask", str(self.tmp / "card.md"))
            self.assertEqual(code, 1)
            self.assertIn(said, err)
        self.assertEqual(self.listed(), [])

    def test_plain_needs_you_prints_each_decision(self):
        self.stop("1")
        _, out, _ = self.run_main("needs-you")
        self.assertRegex(out, r"(?m)^  1\. The verify step failed\.\n     Holds up: Only this run waits\.\n     Recommendation: 1\. Run it again.*\n     Age: \d+s$")

    def test_each_kind_of_decision_has_its_age(self):
        self.stop("1")
        self.stop("2", stands="wait", step=1, reason="plan needs your approval.")
        self.pr()
        self.store.write("follow-ups.json", {"since": "2026-11-01T00:00:00Z", "drafts": [{"number": 4, "repo": "r", "key": "1", "state": "waiting", "finding": "f", "title": "Trim the log", "problem": "It grows.", "where": "", "fix": "Trim it.", "test": "One.", "size": "S"}]})
        (self.tmp / "card.md").write_text(LEAD, encoding="utf-8")
        self.run_main("ask", str(self.tmp / "card.md"))
        self.assertEqual(sorted(one["kind"] for one in self.listed()), ["draft", "gate", "lead", "merge", "stop"])
        _, out, _ = self.run_main("needs-you")
        self.assertEqual(len(re.findall(r"(?m)^     Age: \d+[smhd]", out)), 5, out)

    def test_a_dropped_merge_stays_when_the_merge_fails(self):
        self.store.write("dropped-merges.json", {PR: {"why": "its run went back to work", "run": "", "told": True}})
        self.pr()
        one = self.only()
        self.assertEqual((one["kind"], one["why_now"]), ("merge", ["its run went back to work"]))

        def fails(engine, cfg, url, sha):
            engine.store.write("dropped-merges.json", {})
            raise ToolError("checks pending")

        with mock.patch.object(asks, "merge_refusal", return_value=""), mock.patch.object(asks, "repo_of", return_value=("r", "9")), cli_patch("merge", side_effect=fails):
            self.assertEqual(self.run_main("decide", str(one["number"]), "yes")[0], 1)
        self.assertEqual(self.only()["number"], one["number"])
        self.assertEqual(self.decided(), [])

    def test_a_dropped_merge_with_no_known_commit_asks_for_one(self):
        self.store.write("dropped-merges.json", {PR: {"why": "checks failed", "run": "", "told": True}})
        one = self.only()
        self.assertEqual((one["options"], one["recommendation"]), ([], {"option": None, "why": ""}))
        with cli_patch("merge") as merged:
            code, _, err = self.run_main("decide", str(one["number"]), "yes")
        self.assertEqual(code, 1)
        self.assertIn(f"workshop merge {PR} <commit>", err)
        merged.assert_not_called()
        self.assertEqual((self.only()["number"], self.decided()), (one["number"], []))

    def test_listed_prs_the_lead_may_not_merge_keep_the_question(self):
        run = self.stop("1", stands="wait", step=2, reason="Merge these?")
        listed = self.store.files(run) / "merges.md"
        listed.write_text(f"{PR}\n", encoding="utf-8")
        one = self.only()
        number = next(o["number"] for o in one["options"] if o["text"].startswith("Approve and merge"))
        with mock.patch.object(asks, "repo_of", return_value=("r", "9")), cli_patch("merge_listed") as merged:
            code, _, err = self.run_main("decide", str(one["number"]), str(number))
        self.assertEqual(code, 0, err)
        merged.assert_not_called()
        self.assertEqual(listed.read_text(encoding="utf-8"), f"{PR}\n")
        self.assertEqual(self.only()["your_key"], "a")

    def test_a_drafted_follow_up_is_skipped_by_its_number(self):
        self.store.write("follow-ups.json", {"since": "2026-11-01T00:00:00Z", "drafts": [{"number": 4, "repo": "r", "key": "1", "state": "waiting", "finding": "f", "title": "Trim the log", "problem": "It grows.", "where": "", "fix": "Trim it.", "test": "One.", "size": "S"}]})
        one = self.only()
        self.assertEqual((one["kind"], one["ref"]), ("draft", "r/1"))
        code, _, err = self.run_main("decide", str(one["number"]), "2")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.listed(), [])
        self.assertEqual([e["choice"] for e in self.decided()], ["Skip it"])

    def test_talk_opens_the_talk_and_keeps_the_entry(self):
        self.stop("1")
        number = self.only()["number"]
        with mock.patch("workshop.engine.Engine.talk") as talked:
            code, _, err = self.run_main("decide", str(number), "talk")
        self.assertEqual(code, 0, err)
        talked.assert_called_once()
        self.assertEqual(self.only()["number"], number)

    def test_events_lists_decided_and_its_fields(self):
        _, out, _ = self.run_main("events")
        self.assertRegex(out, r"(?s)## `decided`.*`decision`.*`ask`.*`choice`.*`via`")

    def test_the_lead_chat_is_told_the_commands(self):
        text = (Path(__file__).resolve().parents[1] / "lead-chat.md").read_text(encoding="utf-8")
        for words in ("needs-you --json", "workshop decide", "workshop ask", "your_key"):
            self.assertIn(words, text)

    def answering(self, method, via="", argv=()):
        def carried_on(engine, run, *args, **kwargs):
            run.stands = "working"
            engine.store.save(run)
            return run

        with mock.patch(f"workshop.engine.Engine.{method}", autospec=True, side_effect=carried_on) as called, mock.patch("workshop.engine.Engine.explain", return_value=""):
            code, _, err = self.run_main(*argv, via=via)
        self.assertEqual(code, 0, err)
        return called.call_args.args[2:]

    def test_each_kind_of_wait_is_listed_from_one_state_folder(self):
        self.stop("1")
        self.stop("2", stands="wait", step=1, reason="Accept the plan?")
        self.save("3", stands="working", your_turn=True, reason="")
        self.save("4", stands="finished", reason="", pr="https://github.com/o/r/pull/4")
        self.save("5", stands="finished", reason="", pr="https://github.com/o/r/pull/5", replying=True)
        self.pr()
        dropped = "https://github.com/o/r/pull/6"
        self.store.write("dropped-merges.json", {dropped: {"why": "its run went back to work", "run": "", "told": True}})
        self.store.write("follow-ups.json", {"since": "2026-11-01T00:00:00Z", "drafts": [{"number": 4, "repo": "r", "key": "1", "state": "waiting", "finding": "f", "title": "Trim the log", "problem": "It grows.", "where": "", "fix": "Trim it.", "test": "One.", "size": "S"}]})
        (self.tmp / "card.md").write_text(LEAD, encoding="utf-8")
        self.run_main("ask", str(self.tmp / "card.md"))
        found = self.listed()
        self.assertEqual(sorted(one["kind"] for one in found), ["draft", "draft", "draft", "gate", "lead", "merge", "merge", "stop", "talk"])

    def test_a_settled_run_has_no_entry_and_a_snoozed_one_comes_last(self):
        self.stop("1")
        self.stop("2")
        self.save("3", stands="working", below="1")
        self.stop("4")
        self.store.write("snoozed.json", {"r/1": {"until": 2**40}})
        self.store.write("settled.json", {"r/4": 2**40})
        self.assertEqual([one["ref"] for one in self.listed()], ["r/2", "r/1"])

    def test_an_entry_holds_what_the_boards_card_does(self):
        self.stop("1", stands="wait", step=0, reason=f"plan asks: {CARD}")
        self.stop("2", stands="wait", step=1, reason="Accept the plan?")
        self.stop("3")
        engine = cli.Engine(mock.Mock(), self.store, {}, mock.Mock(), budget_for=lambda run: 0.0)
        found = {one["ref"]: one for one in self.listed()}
        for run in self.store.all():
            card = stopcards.cards(engine, run)[0]
            one = found[f"r/{run.key}"]
            self.assertEqual(one["ask"], card.question)
            self.assertEqual([o["text"] for o in one["options"]], [label.removesuffix(" (recommended)") for label, command, _ in card.options if command not in ("send-back", "drop-it")])
            self.assertEqual(one["why_now"], [line.removeprefix("Why now: ") for line in card.context if not line.startswith("Recommendation: ")])
        self.assertEqual(found["r/1"]["recommendation"], {"option": 2, "why": "it keeps them apart."})
        self.assertEqual([(o["number"], o["text"]) for o in found["r/1"]["options"]], [(2, "Add a new table."), (1, "Use the existing table.")])

    def test_an_option_by_its_number_sends_that_option(self):
        self.stop("1", stands="wait", step=0, reason=f"plan asks: {CARD}")
        number = str(self.only()["number"])
        self.assertEqual(self.answering("answer", argv=("decide", number, "1"))[0], "Use the existing table.")
        self.assertEqual([e["choice"] for e in self.decided()], ["Use the existing table."])

    def test_the_log_leaves_the_mark_off_the_choice(self):
        self.stop("1", stands="wait", step=0, reason=f"plan asks: {CARD}")
        self.answering("answer", argv=("decide", str(self.only()["number"]), "yes"))
        self.assertEqual([e["choice"] for e in self.decided()], ["Add a new table."])

    def test_own_words_at_a_gate_are_the_change(self):
        self.stop("1", stands="wait", step=1, reason="Accept the plan?")
        number = str(self.only()["number"])
        self.assertEqual(self.answering("reject", argv=("decide", number, "Split", "it"))[0], "Split it")
        self.assertEqual([e["choice"] for e in self.decided()], ["Split it"])

    def test_words_of_yes_never_reject_a_gate(self):
        self.stop("1", stands="wait", step=1, reason="Accept the plan?")
        number = str(self.only()["number"])
        for words in ("approve", "Agree", "Yes.", "1 yes", "Yes please", "looks good", "all good", "Accept the plan", "I agree", "approve the plan", "yes, thanks", "please accept", "all accepted", "perfect", "let\u2019s do it", "I'm happy with it", "start it"):
            with self.subTest(words), mock.patch("workshop.engine.Engine.reject", autospec=True) as rejected:
                code, _, err = self.run_main("decide", number, words)
                self.assertEqual(code, 1)
                self.assertIn("workshop approve r/1", err)
                rejected.assert_not_called()

    def test_a_change_that_opens_like_a_yes_still_rejects(self):
        self.stop("1", stands="wait", step=1, reason="Accept the plan?")
        with mock.patch("workshop.engine.Engine.reject", autospec=True, return_value=None) as rejected, mock.patch("workshop.engine.Engine.explain", return_value=""):
            self.run_main("decide", str(self.only()["number"]), "looks good to me, but split step 2")
        rejected.assert_called_once()

    def test_talk_it_through_never_answers_a_lead_question(self):
        card = self.tmp / "ask.md"
        card.write_text(LEAD, encoding="utf-8")
        self.run_main("ask", str(card))
        self.run_main("decide", "1", "Talk it through")
        self.assertEqual(self.only()["ask"], "Which table holds widgets?")

    def test_a_bad_entry_is_skipped_and_the_good_one_stays(self):
        draft = {"state": "waiting", "number": 1, "repo": "r", "key": "1", "title": "T", "problem": "P", "fix": "F"}
        (cli.state_root() / "follow-ups.json").write_text(json.dumps({"drafts": [{}, draft]}))
        self.assertEqual([one["ref"] for one in self.listed()], ["r/1"])

    def test_odd_values_in_the_lists_own_file_still_print(self):
        self.stop("1")
        row = {"number": 1, "since": "x", "card": {"ask": "Which?", "why_now": [], "options": [], "picked": None, "why": "", "holds_up": "r/1"}}
        for state in ({"merged": None}, {"rows": {"lead|1|x": row}}, {"rows": {"run|r/1|x": {"number": 1, "since": 5}}}):
            with self.subTest(state=state):
                (cli.state_root() / "asks.json").write_text(json.dumps(state))
                code, out, err = self.run_main("needs-you")
                self.assertEqual(code, 0, err)
                self.assertIn("r/1", out)

    def test_the_label_of_an_option_sends_that_option(self):
        for words in ("Accept it", "accept it.", "Accept it (recommended)"):
            with self.subTest(words):
                self.stop("1", stands="wait", step=1, reason="Accept the plan?")
                self.answering("approve", argv=("decide", str(self.only()["number"]), words))

    def test_drop_it_typed_on_a_failed_stop_does_not_retry(self):
        self.stop("1")
        with mock.patch("workshop.engine.Engine.retry", autospec=True) as retried:
            code, _, err = self.run_main("decide", str(self.only()["number"]), "drop IT")
        self.assertEqual(code, 1)
        self.assertIn("workshop drop r/1", err)
        retried.assert_not_called()

    def test_a_pr_a_run_lists_and_that_is_ready_shows_once(self):
        run = self.stop("1", stands="wait", step=2, reason="Merge these?")
        (self.store.files(run) / "merges.md").write_text(f"{PR}\n", encoding="utf-8")
        self.pr()
        self.assertEqual(self.only()["ref"], "r/1")
        self.store.write("dropped-merges.json", {PR: {"why": "a check failed", "run": "r/1", "told": True}})
        self.assertIn("Your go on #9 was dropped: a check failed", self.only()["why_now"])

    def test_a_dropped_go_stays_while_the_run_of_its_pr_is_stopped(self):
        self.stop("1", pr=PR)
        self.pr()
        self.store.write("dropped-merges.json", {PR: {"why": "its run went back to work", "run": "", "told": True}})
        self.assertEqual(sorted(one["ref"] for one in self.listed()), [PR, "r/1"])

    def test_an_odd_state_file_counts_as_empty(self):
        self.stop("1")
        files = ("asks.json", "landed.json", "merging.json", "dropped-merges.json", "base-merges.json", "board.json", "snoozed.json", "settled.json", "follow-ups.json")
        for file, text in [("asks.json", '{"rows": [1], "next": "x"}'), *((file, text) for file in files for text in ("{", "[]"))]:
            with self.subTest(file, text=text):
                (cli.state_root() / file).write_text(text, encoding="utf-8")
                self.assertEqual(self.only()["ref"], "r/1")
                self.answering("retry", argv=("retry", "r/1"))
                self.stop("1")
                (cli.state_root() / file).unlink(missing_ok=True)

    def test_a_missing_proposals_file_keeps_the_run_on_the_list(self):
        steps = [{"id": "plan", "kind": "agent", "prompt": "tasks.md"}, {"id": "approve", "kind": "gate", "report": "plan", "proposals": True}]
        run = Run("r", "1", "/x", "main", {"name": "x", "steps": steps}, stands="wait", step=1, reason="Create it?")
        self.store.save(run)
        one = self.only()
        self.assertIn("can't be read", one["why_now"][0])
        code, _, err = self.run_main("decide", str(one["number"]), "do it")
        self.assertEqual(code, 1)
        self.assertIn("workshop drop r/1", err)
        self.assertNotIn("workshop retry", err)

    def test_a_broken_landed_file_does_not_crash_a_merge(self):
        self.pr()
        (cli.state_root() / "landed.json").write_text("{", encoding="utf-8")
        number = str(self.only()["number"])
        github = FakeTools(self.tmp)
        with cli_patch("Tools", return_value=github), mock.patch.object(github, "pr_state", return_value={"state": "OPEN", "isDraft": False, "baseRefName": "main", "reviewDecision": "APPROVED"}), mock.patch.object(github, "look_alikes"), mock.patch.object(github, "checks", return_value=("abc1234", [{"name": "build", "state": "SUCCESS", "link": ""}])), mock.patch.object(github, "open_threads", create=True, return_value=0), mock.patch.object(github, "stale_below", create=True, return_value=None), mock.patch.object(github, "against_base", create=True, return_value={"branch": "main", "base": "b1", "behind": 0, "files": []}), mock.patch.object(github, "merge", create=True), mock.patch.object(asks, "repo_of", return_value=("r", "9")), cli_patch("repo_of", return_value=("r", "9")):
            code, _, err = self.run_main("decide", number, "yes", via="board")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.store.read("landed.json"), {PR: "abc1234"})

    def test_yes_on_a_card_that_did_not_parse_lists_the_options(self):
        self.stop("1", stands="wait", step=0, reason="plan asks: Ask: Which one?")
        self.save("2", stands="wait", step=1, reason="Accept the plan?")
        one = next(one for one in self.listed() if one["ref"] == "r/1")
        self.assertIsNone(one["recommendation"]["option"])
        code, _, err = self.run_main("decide", str(one["number"]), "yes")
        self.assertEqual(code, 1)
        self.assertIn("no recommendation", err)

    def test_an_answer_from_a_terminal_says_so_and_does_not_move_the_run(self):
        self.stop("1")
        os.environ.pop("CLAUDECODE")
        self.answering("retry", argv=("retry", "r/1"))
        self.assertEqual([e["via"] for e in self.decided()], ["terminal"])
        self.assertEqual(moved_at([{"repo": "r", "key": "1", "at": "x", "type": "decided"}]), {})

    def test_a_merge_the_lead_may_make_is_made(self):
        self.pr()
        number = str(self.only()["number"])
        with mock.patch.object(asks, "merge_refusal", return_value=""), mock.patch.object(asks, "repo_of", return_value=("r", "9")), cli_patch("merge", side_effect=lambda engine, cfg, url, sha: engine.store.write("landed.json", {url: sha}) or "Merged.") as merged:
            code, _, err = self.run_main("decide", number, "yes")
        self.assertEqual(code, 0, err)
        self.assertEqual(merged.call_args.args[2:], (PR, "abc1234"))
        self.assertEqual((self.listed(), len(self.decided())), ([], 1))

    def test_a_failed_merge_of_a_dropped_go_logs_nothing(self):
        self.store.write("dropped-merges.json", {PR: {"why": "checks failed", "run": "", "told": True}})

        def fails(engine, cfg, url, sha):
            engine.store.write("dropped-merges.json", {})
            raise ToolError("checks pending")

        with cli_patch("merge", side_effect=fails):
            self.assertEqual(self.run_main("merge", PR, via="board")[0], 1)
        self.assertEqual(self.decided(), [])

    def test_listed_prs_with_one_still_waiting_leave_the_list(self):
        run = self.stop("1", stands="wait", step=2, reason="Merge these?")
        other = "https://github.com/o/r/pull/10"
        (self.store.files(run) / "merges.md").write_text(f"{PR}\n{other}\n", encoding="utf-8")
        self.store.write("merging.json", {other: {"run": "r/1"}})
        self.assertEqual(self.listed(), [])

    def test_a_push_to_a_dropped_go_gets_a_new_number(self):
        self.store.write("dropped-merges.json", {PR: {"why": "checks failed", "run": "", "told": True}})
        self.pr()
        first = self.only()["number"]
        self.pr(head="fff9999")
        self.assertNotEqual(self.only()["number"], first)

    def test_your_own_merge_that_drops_the_go_keeps_the_row(self):
        self.pr()

        def ends(engine, cfg, url, sha):
            engine.store.write("dropped-merges.json", {url: {"why": "a fix started", "run": "", "told": True}})
            return "Your go ended."

        with mock.patch.object(asks, "repo_of", return_value=("r", "9")), cli_patch("merge", side_effect=ends):
            self.assertEqual(self.run_main("merge", PR, "abc1234", via="board")[0], 0)
        self.assertEqual(self.only()["kind"], "merge")

    def test_talk_in_capitals_opens_the_talk(self):
        self.stop("1", stands="wait", step=1, reason="Accept the plan?")
        number = str(self.only()["number"])
        with mock.patch("workshop.engine.Engine.talk") as talked:
            self.run_main("decide", number, "Talk")
        talked.assert_called_once()

    def test_a_bold_or_blank_holds_up_line_adds_nothing(self):
        for line in ("**Holds up:**", "Holds up:   "):
            with self.subTest(line):
                (self.tmp / "card.md").write_text(CARD + line + "\n", encoding="utf-8")
                self.assertEqual(self.run_main("ask", str(self.tmp / "card.md"))[0], 1)

    def test_plain_needs_you_gives_each_recommendation_of_a_series(self):
        self.stop("1", stands="wait", step=0, reason=f"plan asks: {CARD}{CARD.replace('widgets', 'gadgets')}")
        out = self.run_main("needs-you")[1]
        self.assertIn("widgets? 2. Add a new table. it keeps them apart.", out)
        self.assertIn("gadgets? 2. Add a new table. it keeps them apart.", out)

    def test_plain_needs_you_leaves_the_mark_off_a_recommendation(self):
        self.stop("1", stands="wait", step=0, reason=f"plan asks: {CARD}")
        self.assertIn("Recommendation: 2. Add a new table.. it keeps them apart.", self.run_main("needs-you")[1])

    def test_a_list_that_cannot_be_read_does_not_stop_an_answer(self):
        self.stop("1")
        with mock.patch.object(asks, "listing", side_effect=ValueError("broken file")), mock.patch("workshop.engine.Engine.drop", autospec=True, side_effect=lambda engine, run, *a: run) as dropped, mock.patch("workshop.engine.Engine.explain", return_value=""):
            code, _, err = self.run_main("drop", "r/1")
        self.assertEqual(code, 0)
        dropped.assert_called_once()
        self.assertIn("isn't logged: broken file", err)


    def holds(self):
        return {one["ref"] or one["ask"]: one["holds"] for one in self.listed()}

    def test_holds_has_its_own_work_item_the_runs_behind_and_the_later_parts_with_no_run(self):
        self.stop("1")
        self.save("2", stands="working", below="1")
        self.save("3", stands="working", waits_on="2", wake_at=1e12)
        workstreams.split(self.store, "r", [("1", ""), ("2", "1"), ("4", "3"), ("5", "4"), ("6", "")], "design")
        self.assertEqual(self.holds(), {"r/1": ["r/1", "r/2", "r/3", "r/4", "r/5"]})

    def test_a_planning_run_counts_as_its_work_item(self):
        self.stop("prep-1", preparing=True)
        workstreams.split(self.store, "r", [("1", ""), ("2", "1")], "design")
        self.assertEqual(self.holds(), {"r/prep-1": ["r/1", "r/2"]})

    def test_a_merged_work_item_and_a_drafted_follow_up_hold_nothing(self):
        self.stop("1", stands="wait", step=1, reason="Release it?", pr=PR, merged_by="me")
        self.save("2", stands="working", below="1", pr="https://github.com/o/r/pull/8")
        self.pr(state="merged", move="done", url="https://github.com/o/r/pull/8")
        self.store.write("follow-ups.json", {"drafts": [{"number": 1, "state": "waiting", "repo": "r", "key": "1", "title": "t", "problem": "p", "fix": "f"}]})
        self.assertEqual([one["holds"] for one in self.listed()], [[], []])

    def test_a_named_work_item_that_was_closed_holds_nothing(self):
        self.save("1", stands="finished", landed="dropped", reason=WORK_ITEM_CLOSED)
        (self.tmp / "card.md").write_text(CARD + "Holds up: r/1\n", encoding="utf-8")
        self.run_main("ask", str(self.tmp / "card.md"))
        self.assertEqual(self.only()["holds"], [])

    def test_a_loop_of_waits_ends_with_each_work_item_once(self):
        self.stop("1", below="2")
        self.save("2", stands="working", below="1", waits_on="1", wake_at=1e12)
        workstreams.split(self.store, "r", [("1", "2"), ("2", "1")], "design")
        self.assertEqual(self.holds(), {"r/1": ["r/1", "r/2"]})

    def test_a_lead_question_holds_what_it_names_and_all_behind(self):
        self.save("2", stands="working", below="1")
        workstreams.split(self.store, "r", [("7", ""), ("8", "7")], "design")
        (self.tmp / "card.md").write_text(CARD + "Holds up: r/1 and r/7, see https://github.com/o/r/pull/9 and/or later.\n", encoding="utf-8")
        self.run_main("ask", str(self.tmp / "card.md"))
        self.assertEqual(self.only()["holds"], ["r/1", "r/2", "r/7", "r/8"])

    def test_a_work_item_counts_once_however_it_waits_and_a_loop_ends(self):
        rand = random.Random(747)
        for case in range(200):
            keys = [str(n) for n in range(rand.randint(2, 7))]
            runs = [Run("r", key, "/x", "main", PIPELINE, stands="working", below=rand.choice(["", *keys]), waits_on=rand.choice(["", *keys]), wake_at=1e12) for key in keys[: rand.randint(1, len(keys))]]
            after = {f"r/{key}": [f"r/{rand.choice(keys)}" for _ in range(rand.randint(0, 3))] for key in keys}
            work_items = {f"r/{run.key}": f"r/{run.key}" for run in runs}
            held = asks.held_by(runs, after, work_items, set(), ["r/0", "r/0"])
            with self.subTest(case=case):
                self.assertEqual(held, sorted(set(held)))
                waiting = {ref for one in held for ref in asks.behind(runs, "r", one.removeprefix("r/"))} | {part for one in held for part in after[one] if part not in work_items}
                self.assertLessEqual(waiting | {"r/0"}, set(held))

    def test_no_decision_comes_before_an_unsnoozed_one_that_holds_up_more(self):
        rand = random.Random(747)
        for case in range(25):
            with self.subTest(case=case):
                shutil.rmtree(self.store.root)
                self.store = Store(cli.state_root())
                keys = [str(n) for n in range(1, rand.randint(3, 8))]
                for key in keys:
                    below = rand.choice(["", "", *keys])
                    if rand.random() < 0.6:
                        self.stop(key, below=below)
                    else:
                        self.save(key, stands="working", below=below)
                workstreams.split(self.store, "r", [(key, rand.choice(["", *keys])) for key in [*keys, "90", "91"]], "design")
                for _ in range(rand.randint(0, 2)):
                    (self.tmp / "card.md").write_text(CARD + f"Holds up: {' '.join('r/' + key for key in rand.sample(keys, 2))}\n", encoding="utf-8")
                    self.run_main("ask", str(self.tmp / "card.md"))
                settle.put_aside(self.store, f"r/{rand.choice(keys)}", 4e9, "")
                found = asks.listing(Engine(FakeTools(self.tmp), self.store, None, None), {"repos": {"r": {}}})
                counts = [(one.order[0], -len(one.holds)) for one in found]
                self.assertEqual(counts, sorted(counts))
                self.assertEqual([one.holds for one in found], [sorted(set(one.holds)) for one in found])

    def test_decided_says_where_the_decision_stood_on_the_list(self):
        self.stop("1")
        self.stop("2")
        self.save("3", stands="working", below="2")
        second = self.listed()[1]

        def carried_on(engine, run, *args, **kwargs):
            run.stands = "working"
            engine.store.save(run)
            return run

        with mock.patch("workshop.engine.Engine.retry", autospec=True, side_effect=carried_on), mock.patch("workshop.engine.Engine.explain", return_value=""):
            self.assertEqual(self.run_main("decide", str(second["number"]), "yes")[0], 0)
            self.assertEqual(self.run_main("retry", "r/2")[0], 0)
        self.assertEqual([(e["key"], e["place"]) for e in self.decided()], [("1", 2), ("2", 1)])


if __name__ == "__main__":
    unittest.main()
