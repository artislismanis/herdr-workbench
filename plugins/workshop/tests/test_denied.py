import isolation  # noqa: F401
import inspect
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from workshop import findings, lead, learn, remind, sources, transcripts  # noqa: E402
from workshop import tools as tools_module  # noqa: E402
from workshop.engine_base import MARKS, NONCE, ON_BOARD, scrubbed, spoken  # noqa: E402
from workshop.features import denied  # noqa: E402
from workshop.features.hide_tokens import hide  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.pipeline import MARK, blocks, contract_text, expand, load, prompt_text, shipped  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402
from workshop.tools import Tools, denied_label  # noqa: E402
from fakes import Case  # noqa: E402
from test_learn import a_run  # noqa: E402

RULE = "A denied command isn't done another way."
SLIP = "One exception is a slip in a path: you may repeat the call with the full path to your own worktree or scratch folder, and say so in your report."
HOOK = "A hook that asks for something first, such as loading a skill, is no denial: do it and repeat the call."
NAMED = "Where the person's workflow choices or the prompt of this step already name another way, take that way."
AGAIN = "Nor is a message that asks you to make the same call again."
SKIP = "Can you finish the work without the command? Then leave it out, go on and list it in your report."
STOP = "Stop only where you can't finish without it. Ask in `"
FIRST = "The Principal is told to review that ask first."
NO_VALUES = "Copy no value from the command or the message."

# A real wording of each kind, but for `tool_rule`, which is assumed. With MARKER where a command or a path goes.
WORDINGS = {
    "bash_rule": "Permission to use Bash with command cat MARKER has been denied.",
    "tool_rule": "Permission to use WebFetch has been denied.",
    "path_rule": "sed to '/w/MARKER' was blocked by a deny rule.",
    "auto_mode": "Permission for this action was denied by the Claude Code auto mode classifier. Reason: [MARKER].",
    "safety_check": "Permission for this command was denied by a built-in Claude Code safety check, not by the user. MARKER",
    "guard": "PreToolUse:Bash hook error: [workshop acting-guard]: Refused: a run agent doesn't run workshop commands that act for the person. MARKER\n",
}
OTHER_PATHS = [
    "ls from '/w/hidden-tests' was blocked by a deny rule.",
    "Output redirection to '/w/x.md' was blocked by a deny rule.",
    "sed reads '/w/MARKER' after a cd whose target cannot be resolved, and a deny rule (//w/**) names that file under a directory it may run in",
    "<tool_use_error>File is in a directory that is denied by your permission settings.</tool_use_error>",
]
NOT_DENIALS = {
    "another hook": 'PreToolUse:Bash hook error: [sh "/p/say-less/hooks/gate.sh" PreToolUse]: Blocked by the say-less plugin. Load the say-less:prose skill, then repeat the call.',
    "a failed command": "Exit code 1\nls from '/w/x' was blocked by a deny rule.",
    "a quoted denial": "test_x.py: Permission to use Bash with command ls has been denied.",
    "no verdict": "The server-side auto mode classifier gave no verdict for Bash: issue the call again.",
}


def stamp(at):
    return datetime.fromtimestamp(at, UTC).isoformat()


def exchange(id_, said, at, error=True, tool="Bash"):
    return [
        {"type": "assistant", "timestamp": stamp(at), "message": {"content": [{"type": "tool_use", "id": id_, "name": tool, "input": {"command": "cat MARKER", "file_path": "/MARKER"}}]}},
        {"type": "user", "timestamp": stamp(at), "message": {"content": [{"type": "tool_result", "tool_use_id": id_, "content": said, "is_error": error}]}},
    ]


def write(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")


class Scanned(unittest.TestCase):
    def scan(self, **files):
        with tempfile.TemporaryDirectory() as tmp:
            for name, lines in files.items():
                write(Path(tmp) / f"{name}.jsonl", lines)
            return transcripts.denials(Path(tmp), 100, 200)

    def test_each_kind_is_told_by_its_wording(self):
        for kind, said in WORDINGS.items():
            self.assertEqual(self.scan(s=exchange("a", said, 150)), [("a", "Bash", kind)], kind)
        for said in OTHER_PATHS:
            self.assertEqual(self.scan(s=exchange("a", said, 150)), [("a", "Bash", "path_rule")], said)

    def test_what_is_no_denial_is_left_out(self):
        for what, said in NOT_DENIALS.items():
            self.assertEqual(self.scan(s=exchange("a", said, 150)), [], what)
        self.assertEqual(self.scan(s=exchange("a", WORDINGS["bash_rule"], 150, error=False)), [])

    def test_one_call_in_two_transcripts_counts_once_and_an_earlier_round_is_left_out(self):
        lines = exchange("a", WORDINGS["bash_rule"], 150)
        self.assertEqual(len(self.scan(s=lines, t=lines + exchange("b", WORDINGS["guard"], 50))), 1)


class Logged(Case):
    def setUp(self):
        super().setUp()
        self.folder = self.root / "transcripts"
        patch = mock.patch.object(transcripts, "transcripts", return_value=self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        self.tools.denied_calls, self.tools.denied_commands = Tools().denied_calls, Tools().denied_commands

    def logged(self):
        return [e for e in self.engine.store.history() if e["type"] == "denied"]

    def test_a_round_logs_one_line_for_each_call_with_none_of_its_text(self):
        run = self.start()
        first = exchange("a", WORDINGS["bash_rule"], self.now) + exchange("b", WORDINGS["path_rule"], self.now, tool="Edit")
        write(self.folder / "s.jsonl", first)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual([(e["key"], e["step"], e["tool"], e["kind"]) for e in self.logged()], [("DE-1", "tasks", "Bash", "bash_rule"), ("DE-1", "tasks", "Edit", "path_rule")])
        self.assertNotIn("MARKER", json.dumps(self.logged()))

        # the next round: a subagent's call, and the first round's calls again, at the same time on a clock that stood still
        write(self.folder / "s" / "subagents" / "a.jsonl", first + exchange("c", WORDINGS["auto_mode"], self.now))
        self.finish_agent(run, run.step_agent, "build")
        self.assertEqual([(e["step"], e["kind"]) for e in self.logged()][2:], [("build", "auto_mode")])


FAKE = "ghp_" + "a1B2" * 9
PLAIN = "q7Rm2xK9vT4wZ8pL3nB6"  # no shape of its own, so only the command gives it away
COMMAND = f"cd /x && API_TOKEN={PLAIN} curl -H {FAKE} https://hidden.invalid/x"


def bash(id_, command, at, said="Permission to use Bash with command x has been denied."):
    return [
        {"type": "assistant", "timestamp": stamp(at), "message": {"content": [{"type": "tool_use", "id": id_, "name": "Bash", "input": {"command": command}}]}},
        {"type": "user", "timestamp": stamp(at), "message": {"content": [{"type": "tool_result", "tool_use_id": id_, "content": said, "is_error": True}]}},
    ]


class Label(unittest.TestCase):
    def test_only_the_program_that_the_matched_rule_names_is_told(self):
        rules = ["Edit(/x/**)", "Bash(curl *)", "Bash(git push:*)", "Bash(*SECRET*)", f"Bash(cat {Path.home()}/k*)"]
        told = lambda command, kind="bash_rule": denied_label("Bash", kind, command, rules)  # noqa: E731
        self.assertEqual(told(COMMAND), "`curl`, denied by `Bash(curl *)`")
        self.assertEqual(told("git push origin x"), "`git`, denied by `Bash(git push:*)`")
        self.assertEqual(told(f"cat {Path.home()}/key"), "`cat`, denied by `Bash(cat ~/k*)`")
        self.assertEqual(told('echo "a;SECRET-hunter2 x"'), "a program that can't be told, denied by `Bash(*SECRET*)`")
        for command in (f"API_TOKEN={PLAIN}", f"wget {FAKE}"):
            self.assertEqual(told(command), "a Bash command, denied by a deny rule on a Bash command")
        for kind in transcripts.DENIALS:
            self.assertNotIn(PLAIN, told(COMMAND, kind))

    def test_the_label_is_the_same_in_every_spacing(self):
        for command in ("git push --force", "git  push --force", "git\tpush --force", "git push \\\n--force", "# note \\\ngit push --force", "# note \\\ngit  push --force"):
            self.assertEqual(denied_label("Bash", "bash_rule", command, ["Bash(git push --force*)"]), "`git`, denied by `Bash(git push --force*)`", command)

    def test_a_command_with_no_more_words_is_told_by_the_rule_that_takes_it(self):
        for kind, command in (("bash_rule", "gh pr close"), ("guard", "gh  pr close"), ("guard", "gh pr close  ")):
            self.assertEqual(denied_label("Bash", kind, command, ["Bash(gh pr close *)"]), "`gh`, denied by `Bash(gh pr close *)`", command)

    def test_a_refusal_of_the_guard_that_no_rule_matches_names_the_guard(self):
        self.assertEqual(denied_label("Bash", "guard", "git  status", ["Bash(git push --force*)"]), "a Bash command, denied by the acting guard of workshop")


class KeptIn(Logged):
    """A token in a denied command, which the agent then quotes everywhere it writes."""

    def ask(self, question, said="Permission to use Bash with command x has been denied.", path="s.jsonl"):
        run = self.start()
        write(self.folder / path, bash("a", COMMAND, self.now, said))
        return self.asks(run, question)

    def asks(self, run, question):
        (self.engine.store.files(run) / "ask.md").write_text(question, encoding="utf-8")
        for _ in range(2):  # a card that breaks the limits goes back once
            if run.stands != "wait":
                self.tools.statuses["ws-fd420d-de-1"] = "idle"
                self.now += 60
                run = self.engine.advance(run)
        return run

    def outside(self, run):
        posted = self.source.sent
        log = (self.engine.store.root / "events.jsonl").read_text(encoding="utf-8")
        return "\n".join([*posted, *getattr(self.tools, "bodies", []), log, remind.asked(run)])

    def test_no_comment_notice_reminder_or_event_holds_the_command(self):
        for question in (f"Ask: may I run `{COMMAND}`?\nWhy now: it holds {PLAIN}", f"May I run `{COMMAND}`? The key is {FAKE} and {PLAIN}."):
            with self.subTest(question=question[:4]):
                self.setUp()
                run = self.ask(question)
                said = self.outside(run)
                for secret in (FAKE, PLAIN, "hidden.invalid"):
                    self.assertNotIn(secret, said)
                self.assertIn("a Bash command, denied by a deny rule", run.reason)
                self.assertIn("The full command is in the agent's pane", run.reason)
                self.assertNotIn("answer with another way", run.reason)
                self.assertEqual(lead.question(run), "")
                for sent in (self.source.sent[-1], remind.asked(run)):
                    self.assertIn(f"{ON_BOARD}\nDenied so far:\n- a Bash command, denied by a deny rule", sent)
                    self.assertNotIn("may I", sent.lower())

    def test_a_denial_of_any_kind_and_from_a_subagent_keeps_the_question_from_the_lead(self):
        for kind, said in WORDINGS.items():
            with self.subTest(kind=kind):
                self.setUp()
                run = self.ask("What now?", said.replace("MARKER", "x"), "s/subagents/a.jsonl")
                self.assertEqual(lead.question(run), "")

    def test_a_run_with_no_denied_call_says_what_it_did(self):
        self.asks(self.start(), f"Is `{COMMAND}` right?")
        self.assertIn(f"Workshop is waiting: tasks asks: Is `{hide(COMMAND)}` right?", self.source.sent[-1])

    def test_the_prompts_of_the_lead_say_never_to_get_round_a_denial(self):
        run = self.asks(self.start(), "Is it right?")
        run = lead.look(self.engine, run, {})
        self.assertIn("Never tell an agent to get round a denial", self.tools.asked[-1]["prompt"])
        (self.engine.store.files(run) / "ask.md").unlink()
        run.stands, run.reason = "stop", "tasks failed: a test hung"
        lead.look_stopped(self.engine, run, {})
        self.assertIn("never tells the step to get round a denial", self.tools.asked[-1]["prompt"])

    def test_a_real_stop_names_the_program_and_the_rule_and_leaves_the_pane_open(self):
        run = self.start()
        flag = self.engine._flag(run.step_agent or run.agent)
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.write_text(json.dumps({"permissions": {"deny": ["Bash(curl *)"]}}), encoding="utf-8")
        write(self.folder / "s.jsonl", bash("a", COMMAND, self.now))
        closed = list(self.tools.closed)
        run = self.asks(run, "Ask: May I?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n")
        label = "`curl`, denied by `Bash(curl *)`"
        self.assertIn(f"- {label}\n", run.reason)
        self.assertEqual([e["commands"] for e in self.engine.store.history() if e["type"] == "refused"], [[label]])
        self.assertEqual(self.tools.closed, closed)

    def test_what_the_cleaner_cuts_and_what_it_leaves(self):
        body, rule = "The whole description of the change.", "`git`, denied by `Bash(git push --force*)`"
        for command, text, left in (
            (f"cat <<EOF > x\n{body}\nEOF", body, body),
            ('grep -E "qa|build|proof" x', "I will build it", "I will build it"),
            ("git push --force", f"git push --force\n- {spoken(rule)}", f"<denied command>\n- {rule}"),
            ("git push --force", "denied by `Bash(git push --force)`", "denied by `Bash(<denied command>)`"),
            ("curl -u a:b x*", "denied by `Bash(curl -u a:b x*)`", "denied by `Bash(<denied command>)`"),
            ("", f"{spoken(rule)}", rule),
            ("cat <<EOF > x\nbody\nEOF\ncurl https://hidden.invalid/after", "curl https://hidden.invalid/after", "<denied command>"),
        ):
            with self.subTest(command=command):
                self.assertEqual(scrubbed(text, {"a": command}), left)


class Outlets(Case):
    """Each way out cleans, whoever wrote the text."""

    def test_the_words_of_a_pr(self):
        tools = Tools()
        tools.denied_commands = lambda work: {"a": COMMAND}
        with mock.patch.object(tools_module, "run", return_value="url\n") as ran:
            tools.create_pr(self.root, "b", "main", PLAIN, COMMAND)
            tools.edit_pr(self.root, "1", PLAIN, COMMAND)
            tools.edit_pr_body(self.root, "1", COMMAND)
            tools.answer_thread(self.root, "1", 2, "t", COMMAND)
        sent = str(ran.call_args_list)
        self.assertNotIn(PLAIN, sent)
        self.assertEqual(sent.count("<denied command>"), 6)

    def test_every_method_of_a_source_that_takes_words_is_cleaned(self):
        words = {"text", "body", "title", "what", "why"}
        classes = [c for n, c in vars(sources).items() if n.endswith("Source") and inspect.isclass(c)]
        names = {n for c in classes for n, f in vars(c).items() if not n.startswith("_") and inspect.isfunction(f) and words & set(inspect.signature(f).parameters)}
        run, source = self.start(), mock.Mock()
        self.tools.denied_text = {"a": COMMAND}
        for name in names:
            with self.subTest(name=name):
                getattr(self.engine.outlet(run, source), name)(COMMAND)
                self.assertNotIn(PLAIN, str(getattr(source, name).call_args))

    def test_the_log_and_a_comment(self):
        run = self.start()
        self.tools.denied_text = {"a": COMMAND}
        self.engine.store.event(run, "lead_left", suggest=f"Run {COMMAND}")
        self.engine.store.note("repo", "DE-1", "check_failed", reason=f"Run {COMMAND}")
        run.tidied_from, run.worktree = run.worktree, ""  # a tidied run is still cleaned
        self.engine._send(run, "comment", f"Run {COMMAND}")
        log = (self.engine.store.root / "events.jsonl").read_text(encoding="utf-8")
        self.assertNotIn(PLAIN, log + self.source.sent[-1])
        self.assertIn("<denied command>", self.source.sent[-1])

    def test_a_notice_and_a_published_report_are_cleaned(self):
        run = self.start()
        self.tools.denied_text = {"a": COMMAND}
        with mock.patch.object(self.tools, "notify") as told:
            self.engine._notify(run, "left 1 alone", COMMAND)
        self.assertNotIn(PLAIN, str(told.call_args_list))
        (self.engine.store.files(run) / "report.md").write_text(f"Summary with {COMMAND}.", encoding="utf-8")
        self.engine._post_report(run)
        self.assertNotIn(PLAIN, (self.engine.store.files(run) / "published.md").read_text(encoding="utf-8"))

    def test_a_stop_after_a_denial_sends_no_word_of_its_reason(self):
        run = self.start()
        self.tools.denied_text = {"a": COMMAND}
        self.engine._park(run, "An agent's own words.", "broken")
        log = (self.engine.store.root / "events.jsonl").read_text(encoding="utf-8")
        for out in ("\n".join(self.source.sent), log):
            self.assertIn(ON_BOARD.split(".")[0], out)
            self.assertNotIn("own words", out)

    def test_a_run_that_gives_up_a_shared_checkout_is_still_cleaned(self):
        run = self.start()
        self.tools.denied_commands = lambda work: {"a": COMMAND} if str(work) != "." else {}
        with mock.patch.object(self.engine, "_shares_checkout", return_value=True):
            self.engine._release(run)
        self.assertEqual(run.worktree, "")
        self.engine._send(run, "comment", f"Run {COMMAND}")
        self.assertNotIn(PLAIN, self.source.sent[-1])

    def test_each_word_of_a_person_keeps_what_a_denied_command_also_says(self):
        words = "Run git status first"
        acts = {
            "override": lambda run: self.engine.accept(run, words),
            "budget": lambda run: self.engine._carry_on(run, run.current, words),
            "drop": lambda run: self.engine.drop(run, words),
            "reject": lambda run: self.engine.reject(run, words),
            "send back": lambda run: self.engine.retry(run, words, to="tasks"),
            "send back at a gate": lambda run: self.engine.reject(run, words, to="tasks"),
            "send back from your review": lambda run: self.engine.reject(run, words, to="tasks"),
            "finding passed": lambda run: self.engine.accept(run, words),
            "finding dropped": lambda run: self.engine.drop(run, words),
        }
        for name, act in acts.items():
            with self.subTest(name=name):
                self.setUp()
                run = self.start()
                self.tools.denied_text = {"a": "git status && git push --force"}
                if "gate" in name or name == "reject":
                    run.pipeline["steps"].insert(1, {"id": "plan-ok", "kind": "gate", "report": "tasks", "then": {"REJECTED": {"goto": "tasks", "max": 2}}})
                    run.step, run.stands = 1, "wait"
                elif "review" in name:
                    run.stands, run.pr, run.step = "finished", "https://example.invalid/pull/1", len(run.pipeline["steps"])
                else:
                    if "finding" in name:
                        run.pipeline["steps"].insert(1, {"id": "ai-review", "kind": "agent", "prompt": "ai-review.md", "verdict": ["PASS", "NEEDS_YOU"]})
                        known = {}
                        findings.take(known, "ai-review", 1, "", "tree", [{"id": "F1", "kind": "blocking", "summary": "x"}], {}, {}, [])
                        findings.save(self.engine.store.files(run) / findings.FILE, known)
                    run.step = 1
                    self.engine._park(run, "stopped", "broken")
                act(run)
                log = (self.engine.store.root / "events.jsonl").read_text(encoding="utf-8")
                # a send back from your review logs no note
                for out in ("\n".join(self.source.sent), *([] if "review" in name else [log])):
                    self.assertIn(words, out)
                    self.assertNotRegex(out, MARKS)
                    self.assertNotIn(NONCE, out)
                if "finding" in name:
                    self.assertEqual([e["reason"] for e in self.engine.store.history() if e["type"] == "finding"], [words])

    def test_a_retry_by_the_lead_agent_is_still_cut(self):
        run = self.start()
        self.tools.denied_text = {"a": COMMAND}
        self.engine._park(run, "stopped", "broken")
        self.engine.retry(run, f"Run {COMMAND}", person=False)
        log = (self.engine.store.root / "events.jsonl").read_text(encoding="utf-8")
        self.assertNotIn(PLAIN, "\n".join(self.source.sent) + log)

    def test_a_rule_that_is_the_command_it_denied_still_shows(self):
        rule = "Bash(git push --force)"
        self.tools.denied_text, self.tools.denials = {"a": "git push --force"}, [("a", "Bash", "bash_rule")]
        run = self.start()
        with mock.patch.object(self.engine, "_deny_rules", return_value=[rule]):
            self.engine._park(run, "stopped", "broken")
            self.engine._wait(run, "asks", "question")
        run.stands, run.denied_step = "working", {run.current["id"]: [denied_label("Bash", "bash_rule", "git push --force", [rule])]}
        (self.engine.store.files(run) / "ask.md").write_text("Ask: what now?", encoding="utf-8")
        for _ in range(2):  # a card that breaks the limits goes back once
            if run.stands != "wait":
                self.tools.statuses["ws-fd420d-de-1"] = "idle"
                run = self.engine.advance(run)
        reasons = [str(e.get("reason", e.get("commands"))) for e in self.engine.store.history() if e.get("held_as", e["type"]) in ("stop", "wait", "refused")]
        self.assertEqual(len(reasons), 4)
        for out in (*self.source.sent[-3:], *reasons):
            self.assertIn(rule, out)

    def test_a_mark_goes_where_nothing_was_denied(self):
        run = self.start()
        self.engine._post(run, spoken("my words"))
        self.assertNotRegex(self.source.sent[-1], MARKS)
        self.assertNotIn(NONCE, self.source.sent[-1])

    def test_a_mark_typed_inside_a_command_does_not_hide_it(self):
        run = self.start()
        self.tools.denied_text = {"a": "git push --force"}
        self.engine._send(run, "comment", "Run git push \ue000--force")
        self.assertNotIn("--force", self.source.sent[-1])

    def test_a_mark_inside_the_denied_command_does_not_hide_it(self):
        value = "".join(["Zq8v", "Lm3N", "pR7t", "Wx2K"])
        command = f"curl -u admin:\ue000{value} https://internal.example/x"
        run = self.start()
        self.tools.denied_text = {"a": command}
        self.engine._send(run, "comment", f"I could not run {command}")
        self.assertNotIn(value, self.source.sent[-1])

    def test_a_comment_sent_again_by_a_later_process_keeps_the_words_of_a_person(self):
        run = self.start()
        self.tools.denied_text = {"a": "git push --force"}
        with mock.patch.object(self.source, "report", side_effect=ToolError("down")):
            self.engine._post(run, spoken("I ran git push --force"))
        later = ("\ue000" + "0" * 32, "0" * 32 + "\ue001")
        with mock.patch("workshop.engine_base.SAID", later), mock.patch.object(self.engine, "clock", return_value=time.time() + 10**9):
            self.engine.retry_writes()
        self.assertIn("I ran git push --force", self.source.sent[-1])
        self.assertNotIn(NONCE, self.source.sent[-1])

    def test_the_notes_of_a_tidied_run_are_cleaned(self):
        run = self.start()
        self.tools.denied_commands = lambda work: {"a": COMMAND} if str(work) != "." else {}
        (self.engine.store.files(run) / "notes.json").write_text(json.dumps([{"file": "a.py", "line": 2, "note": COMMAND}]), encoding="utf-8")
        run.stands, run.tidied_from, run.worktree = "stop", run.worktree, ""
        self.engine.review(run)
        self.assertNotIn(PLAIN, str(self.tools.review_notes))

    def test_the_log_hides_a_known_token_with_nothing_denied(self):
        run = self.start()
        self.engine.store.event(run, "check_failed", reason=f"token {FAKE}")
        self.engine.store.event(run, "refused", step="tasks", commands=[FAKE])
        self.assertNotIn(FAKE, (self.engine.store.root / "events.jsonl").read_text(encoding="utf-8"))

    def test_a_sweep_copies_each_report_less_the_denials_of_its_run(self):
        for tidied in (False, True):
            with self.subTest(tidied=tidied):
                self.setUp()
                run = self.start()
                work = run.worktree
                (self.engine.store.files(run) / "ai-review.md").write_text(f"Run {COMMAND}\n\nVERDICT: CHANGES_NEEDED\n", encoding="utf-8")
                if tidied:
                    run.tidied_from, run.worktree = work, ""
                self.engine.save(run)
                self.tools.denied_commands = lambda found: {"a": COMMAND} if str(found) == work else {}
                sweep = a_run(self.engine.store, self.root, "sweep-learn-2", repo=run.repo, sweeping="learn")
                learn.gather(self.engine.store, sweep, time.time(), self.engine._cleaner, self.engine.tools.escape)
                copy = next(self.engine.store.files(sweep).rglob("ai-review.md")).read_text(encoding="utf-8")
                self.assertIn("<denied command>", copy)
                self.assertNotIn(PLAIN, copy)

    def test_a_sweep_cleans_each_kind_of_round_and_spares_the_words_of_a_person(self):
        words = "Run git status first"
        self.tools.denied_text = {"a": "git status && git push --force", "b": COMMAND}
        clean = self.engine._cleaner(self.start())
        for name in ("work-item.md", "qa.md", "feedback.md"):
            (self.root / name).write_text(f"{words}\n{COMMAND}\n", encoding="utf-8")
        rounds = [
            learn.Round("stopped, x", 0, COMMAND, True),
            learn.Round("work-item.md", 0, COMMAND, True, self.root / "work-item.md", True),
            learn.Round("qa.md", 0, "", True, self.root / "qa.md"),
            learn.Round("you rejected it", 0, words, True),
            learn.Round("feedback.md", 0, words, True, self.root / "feedback.md"),
        ]
        digest = [learn._entry(one, self.root / "copies", clean) for one in rounds]
        copies = {path.name: path.read_text(encoding="utf-8") for path in (self.root / "copies").iterdir()}
        self.assertNotIn(PLAIN, "".join([*digest, *copies.values()]))
        for said in (digest[3], copies["feedback.md"]):
            self.assertIn(words, said)

    def test_the_denial_of_this_step_is_never_dropped_by_the_cap(self):
        run = self.start()
        self.tools.denied_text = {str(n): "x y" for n in range(4)}
        self.tools.denials = [(str(n), f"Tool{n}", "tool_rule") for n in range(4)]
        run.denied_step = {run.current["id"]: [denied_label("Tool3", "tool_rule", "", [])]}
        sent = self.engine._outward(run)
        self.assertIn("Tool3", sent)
        self.assertEqual(sent.count("\n- "), 3)


def event(kind, tool, step):
    return {"type": "denied", "repo": "r", "key": "1", "at": "2026-12-22T10:00:00+00:00", "kind": kind, "tool": tool, "step": step}


class Stats(unittest.TestCase):
    def test_stats_counts_by_kind_tool_and_step_most_first(self):
        events = [event("auto_mode", "Bash", "qa"), event("path_rule", "Edit", "build"), event("path_rule", "Edit", "build")]
        self.assertIn("Denied calls:\n  2 path_rule, Edit in build\n  1 auto_mode, Bash in qa", stats(events))
        self.assertEqual(stats_data(events)["denied"], [{"kind": "path_rule", "tool": "Edit", "step": "build", "calls": 2}, {"kind": "auto_mode", "tool": "Bash", "step": "qa", "calls": 1}])

    def test_stats_prints_no_line_with_no_denied_call(self):
        self.assertNotIn("Denied calls", stats([]))
        self.assertEqual((denied.stats_lines([]), stats_data([])["denied"]), ([], []))


def shipped_prompts():
    """The name of each prompt that a shipped step sends."""
    steps = [*blocks().values()]
    for path in (PLUGIN / "pipelines").glob("*.toml"):
        steps += load(path.stem)["steps"]
    names = {step[key] for step in steps if step["kind"] == "agent" for key in ("prompt", "again") if key in step}
    names |= {then["prompt"] for step in steps for then in step.get("then", {}).values() if "prompt" in then}
    return names | {path.name for path in (PLUGIN / "workshop" / "prompts").glob("*.md") if MARK in path.read_text(encoding="utf-8")}


def own_step(case):
    """What a step of the person's own is sent, with workflow choices of their own."""
    mine = case.root / "mine"
    (mine / "prompts").mkdir(parents=True)
    (mine / "prompts" / "security.md").write_text("Check for secrets.\n")
    (mine / "workflow.md").write_text("Use our other way.\n")
    step = {"prompt": "security.md", "fresh": True, "read_only": True, "verdict": ["PASS"]}
    pipeline = expand({"steps": ["security"], "step": {"security": step}}, "ticket", lend=("security",))
    with mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(mine / "prompts")}):
        case.engine.start("repo", "DE-1", case.root, "main", pipeline, case.source)
    return case.tools.prompts[-1][1]


class Told(Case):
    def assert_rule(self, text, where):
        for words in (RULE, SKIP, STOP, FIRST, NO_VALUES, SLIP, HOOK, AGAIN, NAMED):
            self.assertIn(words, text, where)

    def test_every_shipped_steps_prompt_has_the_rule(self):
        for name in shipped_prompts():
            self.assertTrue(shipped(name), name)
            self.assert_rule(prompt_text(name), name)

    def test_a_step_of_your_own_has_the_rule_and_your_workflow_choices_after_it(self):
        sent = own_step(self)
        self.assert_rule(sent, "own step")
        self.assertLess(sent.index(RULE), sent.index("Use our other way."))

    def test_the_lead_passes_the_rule_and_its_exception_on(self):
        text = (PLUGIN / "lead-chat.md").read_text(encoding="utf-8")
        for words in (
            RULE,
            "Where the agent can finish the work without it, it leaves it out, goes on and lists it in its report.",
            "It stops and asks in its pane only where the work can't be finished without it.",
            "It copies no value from the command or the message",
            "comes to you first. Review it and decide.",
            "Take it to the person only where the risk and the effect are high",
            "Never answer by telling the agent to get round the denial.",
        ):
            self.assertIn(words, text)
        self.assertIn("One exception is a slip in a path: it can repeat the call with the full path to its own worktree or scratch folder", text)


if __name__ == "__main__":
    unittest.main()
