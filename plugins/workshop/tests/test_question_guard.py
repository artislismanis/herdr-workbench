"""The Principal is refused a question dialog while a run is live: features/question_guard.md."""

import isolation  # noqa: F401
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
from test_lead_never_builds import section  # noqa: E402
from test_lead_work_items import opened  # noqa: E402
from workshop.tools import agent_settings, lead_brief  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
DOCS = PLUGIN.parents[1] / "docs" / "reference"


def question_hooks(settings: dict) -> list[dict]:
    return [hook for group in settings.get("hooks", {}).get("PreToolUse", []) if group.get("matcher") == "AskUserQuestion" for hook in group["hooks"]]


def lead_tab() -> list[dict]:
    return opened(lambda tools, home: tools.open_lead(home))[0]


class Guard(unittest.TestCase):
    setUp = test_asks.Listed.setUp
    save, run_main = test_asks.Listed.save, test_asks.Listed.run_main

    def configure(self, text):
        (self.tmp / "config.toml").write_text(text, encoding="utf-8")

    def goes_through(self, code=0):
        got, out, err = self.run_main("question-guard")
        self.assertEqual((got, out), (code, ""), err)
        return err

    def refusal(self):
        code, out, err = self.run_main("question-guard")
        self.assertEqual(code, 0, err)
        said = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((said["hookEventName"], said["permissionDecision"]), ("PreToolUse", "deny"))
        return said["permissionDecisionReason"]

    def test_a_live_run_refuses_the_dialog_and_names_the_list(self):
        self.save("1")
        self.save("2", stands="working")
        why = self.refusal()
        self.assertIn("`workshop ask <file>`", why)
        self.assertIn("r/2", why)
        self.assertNotIn("r/1", why)

    def test_with_no_live_run_the_dialog_goes_through(self):
        self.goes_through()
        for key, status in enumerate(("stop", "wait", "finished")):
            self.save(str(key), stands=status)
        self.goes_through()

    def test_a_run_file_that_cant_be_read_lets_the_dialog_through(self):
        self.save("2", stands="working")
        for text in ("{", "[]", "{}", '{"odd": 1}'):
            with self.subTest(text=text):
                self.store.path("r", "1").write_text(text, encoding="utf-8")
                self.assertIn("can't be read", self.goes_through(1))

    def test_a_config_that_cant_be_read_lets_the_dialog_through(self):
        self.save(stands="working")
        self.configure("not toml")
        self.goes_through(1)
        (self.tmp / "config.toml").unlink()
        self.goes_through(1)

    def test_the_setting_turns_it_off(self):
        self.save(stands="working")
        for value, refused in (("true", True), ("false", False)):
            with self.subTest(value=value):
                self.configure(f"[lead]\nblock_questions = {value}\n[repos]\n")
                self.refusal() if refused else self.goes_through()

    def test_a_setting_that_isnt_true_or_false_is_a_config_error(self):
        for value in ('"no"', "0", "[]"):
            with self.subTest(value=value):
                self.configure(f"[lead]\nblock_questions = {value}\n[repos]\n")
                code, _, err = self.run_main("status")
                self.assertEqual(code, 1)
                self.assertIn("lead.block_questions must be true or false", err)


class Settings(unittest.TestCase):
    def test_both_files_of_the_lead_tab_hold_it_beside_the_label_guard(self):
        for settings in lead_tab():
            self.assertEqual([hook["command"] for hook in question_hooks(settings)], ["workshop question-guard || exit 1"])
            self.assertIn("workshop acting-guard lead || exit 2", [hook["command"] for group in settings["hooks"]["PreToolUse"] if group["matcher"] == "Bash" for hook in group["hooks"]])

    def test_no_other_session_gets_it(self):
        workstream, _ = opened(lambda tools, home: tools.open_workstream_lead(home, "brief", [], [], "Lead x"), tabs=False)
        for settings in (*workstream, agent_settings(Path("/w"), base="main")):
            self.assertEqual(question_hooks(settings), [])

    def test_the_hook_refuses_through_the_shell_and_never_exits_2(self):
        [hook] = question_hooks(lead_tab()[0])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.toml").write_text("[repos]\n", encoding="utf-8")
            store = test_asks.Store(root / "workshop")
            store.save(test_asks.Run("r", "1", "/x", "main", test_asks.PIPELINE, stands="working"))
            older = root / "older"
            older.mkdir()
            (older / "workshop").write_text("#!/bin/sh\nexit 2\n", encoding="utf-8")
            (older / "workshop").chmod(0o755)
            for folder, code, refused in ((PLUGIN / "bin", 0, True), (older, 1, False)):
                with self.subTest(folder=folder.name):
                    env = os.environ | {"HOME": tmp, "WORKSHOP_CONFIG": str(root / "config.toml"), "XDG_STATE_HOME": tmp, "PATH": f"{folder}:{os.environ['PATH']}"}
                    done = subprocess.run(["sh", "-c", hook["command"]], input="{}", env=env, capture_output=True, text=True)
                    self.assertEqual((done.returncode, '"deny"' in done.stdout), (code, refused), done.stderr)


class Words(unittest.TestCase):
    def test_the_brief_keeps_the_dialog_for_when_no_run_is_live(self):
        for work_items in ("", "[ai]"):
            text = lead_brief(work_items)
            decisions, drafts = section(text, "Decisions", "##"), section(text, "Follow-up work items", "##")
            self.assertIn("Open no question dialog while a run is live", decisions)
            self.assertIn("`[lead] block_questions`", decisions)
            [dialog] = [line for line in drafts.splitlines() if "multi-select" in line]
            self.assertTrue(dialog.startswith("- With no live run, "), dialog)
            self.assertIn("While a run is live, ", drafts)

    def test_the_docs_name_the_setting(self):
        talk = section((DOCS / "lead-agent.md").read_text(encoding="utf-8"), "Talk to the Principal", "###")
        self.assertIn("`[lead] block_questions = false`", talk)
        self.assertIn("features/question_guard.md", talk)
        self.assertIn("# block_questions = true", (PLUGIN / "config.example.toml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
