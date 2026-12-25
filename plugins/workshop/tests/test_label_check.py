# Run: python3 -m unittest discover -s plugins/workshop/tests
import isolation  # noqa: F401
import contextlib
import io
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop.__main__ import main  # noqa: E402
from workshop.launch import config  # noqa: E402
from workshop.tools import LEAD_HOOK, with_session_hook  # noqa: E402
from workshop.without_me import adds_label, label_guard  # noqa: E402
from test_lead_work_items import opened  # noqa: E402
from test_without_me import LABELLING  # noqa: E402

WORKSHOP = Path(__file__).resolve().parents[1] / "bin" / "workshop"
STAND_INS = WORKSHOP.parents[1] / "lead-bin"
SHELLS = [shell for shell in ("bash", "zsh") if shutil.which(shell)]
# Records its words, then answers as `workshop queue` needs, or echoes its input for any other call.
FAKE_GH = f"""#!{sys.executable}
import json, os, sys
words = sys.argv[1:]
with open(os.environ["CALLS"], "a") as out:
    out.write(json.dumps(words) + "\\n")
if words[:1] == ["api"]:
    issue = {{"number": 5, "title": "t", "state": "open", "html_url": "u", "body": "", "labels": [{{"name": "size-s"}}, {{"name": "risk-low"}}]}}
    body = json.dumps(issue if "/issues/5" in words[1] and "?" not in words[1] else [])
    print("HTTP/2.0 200 OK\\n\\n" + body if "-i" in words else body)
elif words[:2] == ["issue", "view"]:
    print(json.dumps({{"labels": []}}))
elif not sys.stdin.isatty():
    sys.stdout.write(sys.stdin.read())
sys.exit(int(os.environ.get("CODE", "0")))
"""


class Lead(unittest.TestCase):
    """A shell set up as the Principal sets it up, with a fake `gh` behind the check."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.real = self.folder / "real"
        self.real.mkdir()
        (self.real / "gh").write_text(FAKE_GH, encoding="utf-8")
        (self.real / "gh").chmod(0o755)
        self.config = self.folder / "config.toml"
        self.config.write_text("[repos.a]\n", encoding="utf-8")
        self.lines = self.folder / "env.sh"
        self.lines.touch()
        self.environ = {"PATH": f"{self.real}:/usr/bin:/bin", "HOME": str(self.folder), "WORKSHOP_CONFIG": str(self.config), "XDG_STATE_HOME": str(self.folder / "state"), "CALLS": str(self.folder / "calls"), "CLAUDE_ENV_FILE": str(self.lines)}
        self.enterContext(mock.patch.dict(os.environ, self.environ))
        self.start()

    def start(self, session="s1"):
        """Runs what the settings of the Principal run when a session starts."""
        for group in LEAD_HOOK.get("SessionStart", []):
            with mock.patch("sys.stdin", io.StringIO(json.dumps({"session_id": session}))):
                self.assertEqual(main(group["hooks"][0]["command"].split()[1:]), 0)

    def shell(self, command, shell="bash", stdin="", **env):
        return subprocess.run([shell, "-c", f". {self.lines}\n{command}"], env=self.environ | env, cwd=self.folder, input=stdin, capture_output=True, text=True, timeout=60)

    def guard(self, command, session="s1"):
        return label_guard(json.dumps({"session_id": session, "tool_input": {"command": command}}), config())

    def calls(self):
        log = self.folder / "calls"
        found = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
        log.unlink(missing_ok=True)
        return found

    def test_each_command_of_the_work_item_meets_both_checks(self):
        self.shell("true")
        for command, ran in (("gh $X edit 5 --add-label ai", []), ("gh issue edit $n --add-label size-s", [["issue", "edit", "5", "--add-label", "size-s"]])):
            with self.subTest(command=command):
                if not self.guard(command):
                    self.shell(command, X="issue", n="5")
                self.assertEqual(self.calls(), ran)

    def test_a_command_word_in_a_variable_is_refused_and_gh_never_runs(self):
        for command in ("X=issue; gh $X edit 5 --add-label ai", "X=pr; gh $X create -l ai", "X=label; gh $X edit queued --name ai", "X=label; gh $X clone o/r", "X=api; gh $X repos/o/r/issues/5/labels -f 'labels[]=x'"):
            for shell in SHELLS:
                with self.subTest(command=command, shell=shell):
                    done = self.shell(command, shell)
                    self.assertEqual((done.returncode, self.calls()), (1, []))
                    self.assertIn("workshop queue <repo>/<key>", done.stderr)

    def test_a_number_in_a_variable_runs_once_a_shell_has_proved_the_check(self):
        command = "n=5; gh issue edit $n --add-label size-s"
        self.assertIn("no variable", self.guard(command))  # the first command of a session has no proof yet
        for shell in SHELLS:
            with self.subTest(shell=shell):
                self.shell("true", shell)
                self.assertEqual(self.guard(command), "")
                self.assertEqual(self.shell(command, shell).returncode, 0)
                self.assertEqual(self.calls(), [["issue", "edit", "5", "--add-label", "size-s"]])

    def test_a_session_without_the_check_keeps_the_whole_guard(self):
        command = "gh issue edit $n --add-label size-s"
        self.shell("true")
        self.assertEqual(self.guard(command), "")
        self.assertIn("no variable", self.guard(command, "an-old-tab"))
        self.start()  # a resume, whose shell may not load the lines again
        self.assertIn("no variable", self.guard(command))
        subprocess.run(["bash", "-c", f"gh() {{ :; }}\n. {self.lines}"], env=self.environ, check=True, timeout=60)  # something else is `gh` there
        self.assertIn("no variable", self.guard(command))

    def test_the_check_on_the_text_gives_up_only_what_the_stand_in_sees(self):
        for command, final in (
            ("gh issue edit $n --add-label size-s", False), ('gh issue create --label "$L"', False), ("gh issue edit 5 $F", False), ("echo x | xargs gh issue edit 5 --add-label", False),
            ("/usr/bin/gh issue edit $n --add-label size-s", True), ('"$HOME/bin/gh" issue edit $n', True),
            ('gh.exe issue edit 5 --add-label "$L"', True), ('GH.EXE pr create -l "$L"', True), ("gh issue edit $n --add-label ai", True), ("gh label edit x --name ai", True),
        ):
            with self.subTest(command=command):
                self.assertTrue(adds_label(command, {"ai"}))
                self.assertEqual(adds_label(command, {"ai"}, True), final)

    def test_no_command_the_text_guard_refused_adds_the_label(self):
        (self.folder / "ai").write_text("", encoding="utf-8")  # so that `a?` becomes the label
        (self.folder / "x").write_text("ai", encoding="utf-8")
        for shell in SHELLS:
            self.shell("true", shell)
            for command in LABELLING:
                with self.subTest(command=command, shell=shell):
                    if self.guard(command):
                        continue
                    self.assertNotIn("/gh", command)
                    self.shell(command, shell)
                    self.assertEqual([call for call in self.calls() if any("ai" in word.lower() for word in call)], [])

    def test_the_words_gh_gets(self):
        from workshop.label_check import refused as judged  # here, so the test of the work item loads without it

        refused = (
            "issue edit 5 --add-label ai", "issue edit 5 --add-label=ai", "issue create --label ai", "issue create -l ai", "issue create -lai", "issue create -l=ai", "issue new -wlai", "issue edit 5 --add-label bug,AI", "pr edit 5 --add-label Ai",
            "-R o/r issue edit 5 --add-label ai", "issue -R o/r edit 5 --add-label ai", "-Ro/r pr create -l ai", "--repo=o/r pr new -dl ai", "issue --add-label ai edit 5", 'issue edit 5 --add-label "ai"',
            "label edit queued --name ai", "label clone o/r", "api repos/o/r/issues/5/labels -f labels[]=x", "api -X POST repos/o/r/labels", "api graphql -f query=addLabelsToLabelable",
            "issue edit 5 --milestone -t --add-label ai", "issue edit 5 --title --body --add-label ai", "issue create --body -t -l ai", "issue edit 5 -m -t --add-label ai", "pr create -a -b --label ai", "issue create -w=t --label ai", "pr create -d=F -l ai",
            "issue --help edit 5 --help=false --add-label ai", "--help pr edit 5 --help=false --add-label ai", "--help api repos/o/r/issues/5/labels --help=false -f labels[]=x", "label --help edit queued --help=false --name ai",
            "pr -dl create ai -t t", "pr -dt create -b --label ai --body x", "issue -wl create ai -t t", "issue -w -l create ai -t t",
            "issue create -t --remove-label --label=ai", "issue create -t --remove-label -lai", "issue create --title ai",
            "issue edit 5 --add-label --remove-label=x,ai", "issue create -wl --remove-label=x,ai", "pr -dl create --remove-label=x,ai -t t", "-l --remove-label=x,ai pr new", "issue edit 5 --remove-label=x,ai",
        )
        allowed = (
            "issue edit 5 --remove-label ai", "issue edit 5 --remove-label=ai", "issue edit 5 --remove-label x,ai", "issue list --label ai", "issue list -l ai", "pr list --label=ai", "issue edit 5 --add-label size-s,risk-low", "issue view ai", "search issues --label ai", "api repos/o/r/labels", "label create ai",
        )
        for words in refused:
            with self.subTest(words=words):
                self.assertTrue(judged(words.split(), {"ai"}))
        self.assertTrue(judged(["pr", "", "edit", "--add-label", "ai"], {"ai"}))
        for words in allowed:
            with self.subTest(words=words):
                self.assertFalse(judged(words.split(), {"ai"}))
        for flag in ("--title", "-t", "--body", "-b", "-wt"):
            with self.subTest(flag=flag):
                self.assertFalse(judged(["issue", "create", flag, "--add-label ai", "-l", "bug"], {"ai"}))
                self.assertTrue(judged(["issue", "create", flag, "-lai"], {"ai"}))  # no order is read, so this counts

    def test_no_order_of_the_words_gets_through(self):
        from workshop.label_check import refused

        for words in (
            ("pr", "create", "-dl", "ai", "-t"), ("issue", "edit", "--add-label", "ai", "--title", "5"), ("issue", "new", "--label=bug,AI", "-R", "o/r", "-w"),
            ("pr", "create", "-wlai", "--help", "--body", "x"), ("label", "edit", "--name", "ai", "--help"), ("api", "repos/o/r/labels", "-f", "x", "--help"),
        ):
            with self.subTest(words=words):
                self.assertEqual([order for order in itertools.permutations(words) if not refused(list(order), {"ai"})], [])

    def test_with_no_labels_to_go_by_any_label_flag_counts(self):
        from workshop.label_check import refused

        for words in ("issue create --label bug", "issue edit 5 --add-label=bug", "pr create -l bug", "pr create -dlbug", "issue -l create bug"):
            with self.subTest(words=words):
                self.assertTrue(refused(words.split(), None))
        for words in ("issue edit 5 --remove-label bug", "issue edit 5 --title bug", "issue list --label bug"):
            with self.subTest(words=words):
                self.assertFalse(refused(words.split(), None))

    def test_any_other_call_is_the_same_call(self):
        done = self.shell("gh pr view '9 9' ''", stdin="in\n", CODE="3")
        self.assertEqual((done.returncode, done.stdout, self.calls()), (3, "in\n", [["pr", "view", "9 9", ""]]))

    def test_the_label_comes_from_the_config(self):
        self.config.write_text('[repos.a]\nsources = [{label = "go"}]\n', encoding="utf-8")
        self.assertEqual(self.shell("gh issue edit 5 --add-label go").returncode, 1)
        self.assertEqual(self.shell("gh issue edit 5 --add-label ai").returncode, 0)
        self.config.write_text("not toml", encoding="utf-8")
        self.calls()
        done = self.shell("gh issue edit 5 --add-label bug")
        self.assertEqual((done.returncode, self.calls()), (1, []))
        self.assertIn("can't read its config", done.stderr)
        self.assertEqual((self.shell("gh issue list").returncode, self.calls()), (0, [["issue", "list"]]))

    def test_it_finds_the_real_gh_past_every_copy_of_itself(self):
        other = self.folder / "other" / "lead-bin"
        shutil.copytree(STAND_INS, other)
        ours = str(STAND_INS)
        done = self.shell("gh pr view 9", PATH=f"{ours}:{other}:{ours}:{self.environ['PATH']}")
        self.assertEqual((done.returncode, self.calls()), (0, [["pr", "view", "9"]]))

    def test_workshop_queue_from_the_lead_shell_still_labels(self):
        repo = self.folder / "repo"
        subprocess.run(["git", "init", "-q", str(repo)], check=True, timeout=60)
        self.config.write_text(f'[repos.a]\npath = "{repo}"\nsource = "github"\nwithout_me = {{queue = ["S-low"]}}\n', encoding="utf-8")
        done = self.shell(f"{WORKSHOP} queue a/5", CLAUDECODE="1")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn(["issue", "edit", "5", "--add-label", "ai"], self.calls())


class Settings(unittest.TestCase):
    def test_the_lead_tab_alone_brings_in_the_check(self):
        hook = LEAD_HOOK["SessionStart"]
        self.assertEqual(hook[0]["hooks"][0]["command"], "workshop label-check")
        files, _ = opened(lambda tools, home: tools.open_lead(home))
        for settings in files:
            self.assertEqual(settings["hooks"]["SessionStart"], hook)
        files, _ = opened(lambda tools, home: tools.open_workstream_lead(home, "brief", None, None, "ws"), tabs=False)
        for settings in [*files, with_session_hook({}, True)]:
            self.assertNotIn("label-check", json.dumps(settings))

    def test_a_setup_that_fails_says_so_and_leaves_no_proof(self):
        said = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO('{"session_id": "s9"}')), mock.patch.dict(os.environ, {"CLAUDE_ENV_FILE": "/nowhere/env"}), contextlib.redirect_stderr(said):
            self.assertEqual(main(["label-check"]), 0)
        self.assertIn("workshop label-check:", said.getvalue())
        self.assertFalse(list(Path(os.environ["XDG_STATE_HOME"]).glob("workshop/agent-settings/sessions/s9.*")))


if __name__ == "__main__":
    unittest.main()
