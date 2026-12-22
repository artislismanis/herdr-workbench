import isolation  # noqa: F401
import json
import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from workshop import transcripts  # noqa: E402
from workshop.features import denied  # noqa: E402
from workshop.pipeline import MARK, blocks, contract_text, expand, load, prompt_text, shipped  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import Case  # noqa: E402

RULE = "A denied command isn't done another way."
SLIP = "One exception is a slip in a path: you may repeat the call with the full path to your own worktree or scratch folder, and say so in your report."
HOOK = "A hook that asks for something first, such as loading a skill, is no denial: do it and repeat the call."
NAMED = "Where the person's workflow choices or the prompt of this step already name another way, take that way."
AGAIN = "Nor is a message that asks you to make the same call again."
SKIP = "Can you finish the work without the command? Then leave it out, go on and list it in your report."
STOP = "Stop only where you can't finish without it. Ask in `"
FIRST = "The Lead tab is told to review that ask first."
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
        self.tools.denied_calls = Tools().denied_calls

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
        self.finish_agent(run, run.step_agent, "implement")
        self.assertEqual([(e["step"], e["kind"]) for e in self.logged()][2:], [("implement", "auto_mode")])


def event(kind, tool, step):
    return {"type": "denied", "repo": "r", "key": "1", "at": "2026-12-22T10:00:00+00:00", "kind": kind, "tool": tool, "step": step}


class Stats(unittest.TestCase):
    def test_stats_counts_by_kind_tool_and_step_most_first(self):
        events = [event("auto_mode", "Bash", "qa"), event("path_rule", "Edit", "implement"), event("path_rule", "Edit", "implement")]
        self.assertIn("Denied calls:\n  2 path_rule, Edit in implement\n  1 auto_mode, Bash in qa", stats(events))
        self.assertEqual(stats_data(events)["denied"], [{"kind": "path_rule", "tool": "Edit", "step": "implement", "calls": 2}, {"kind": "auto_mode", "tool": "Bash", "step": "qa", "calls": 1}])

    def test_stats_prints_no_line_with_no_denied_call(self):
        self.assertNotIn("Denied calls", stats([]))
        self.assertEqual((denied.stats_lines([]), stats_data([])["denied"]), ([], []))


class Told(Case):
    def assert_rule(self, text, where):
        for words in (RULE, SKIP, STOP, FIRST, NO_VALUES, SLIP, HOOK, AGAIN, NAMED):
            self.assertIn(words, text, where)

    def test_every_shipped_steps_prompt_has_the_rule(self):
        steps = [*blocks().values()]
        for path in (PLUGIN / "pipelines").glob("*.toml"):
            steps += load(path.stem)["steps"]
        names = {step[key] for step in steps if step["kind"] == "agent" for key in ("prompt", "again") if key in step}
        names |= {then["prompt"] for step in steps for then in step.get("then", {}).values() if "prompt" in then}
        names |= {path.name for path in (PLUGIN / "workshop" / "prompts").glob("*.md") if MARK in path.read_text(encoding="utf-8")}
        for name in names:
            self.assertTrue(shipped(name), name)
            self.assert_rule(prompt_text(name), name)

    def test_a_step_of_your_own_has_the_rule_and_your_workflow_choices_after_it(self):
        mine = self.root / "mine"
        (mine / "prompts").mkdir(parents=True)
        (mine / "prompts" / "security.md").write_text("Check for secrets.\n")
        (mine / "workflow.md").write_text("Use our other way.\n")
        step = {"prompt": "security.md", "fresh": True, "read_only": True, "verdict": ["PASS"]}
        pipeline = expand({"steps": ["security"], "step": {"security": step}}, "ticket", lend=("security",))
        with mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(mine / "prompts")}):
            self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        sent = self.tools.prompts[-1][1]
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
