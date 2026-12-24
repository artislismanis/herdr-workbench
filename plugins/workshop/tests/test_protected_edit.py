"""An agent's diff to a protected file. The checks on fit, paths and links run git for real, as FakeTools runs none."""

import isolation  # noqa: F401
import contextlib
import fcntl
import hashlib
import io
import itertools
import json
import os
import pty
import signal
import struct
import subprocess
import sys
import termios
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from board_fakes import WIDE  # noqa: E402
from fakes import Case  # noqa: E402
from test_own_folders import refused  # noqa: E402
from workshop import launch, lead, profiles  # noqa: E402
from workshop.__main__ import advance_all  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.boardview import columns, edit_card, visible  # noqa: E402
from workshop.engine_base import PROTECTED, step_prompt  # noqa: E402
from workshop.features import asks, protected_edit  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import Comment  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tools import LEAD_TAB, Tools, agent_settings  # noqa: E402

SETTINGS = ".claude/settings.json"
ENTER = 10


def diff(path, old, new):
    return f"--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-{old}\n+{new}\n"


def added(path, *lines, mode="100644"):
    return f"diff --git a/{path} b/{path}\nnew file mode {mode}\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n" + "".join(f"+{line}\n" for line in lines)


def plain_input(prompt):
    """`input` as workshop has it, with no `readline`. pytest loads that, and some builds of it drop what was typed before the question."""
    print(prompt, end="", flush=True)
    if not (line := sys.stdin.readline()):
        raise EOFError
    return line.rstrip("\n")


@contextlib.contextmanager
def typing(answer, width=80):
    """A terminal of this width, where a person types the answer. An error stands for a pane that closes."""
    typed = {"return_value": answer} if isinstance(answer, str) else {"side_effect": answer}
    with mock.patch.object(protected_edit, "_width", return_value=width), mock.patch("builtins.input", **typed):
        yield


def edit(body, *paths):
    return "".join(f"- `{path}`: the step needs it\n" for path in paths) + "\n" + body


GOOD = edit(diff(SETTINGS, "{}", '{"a": 1}'), SETTINGS)


class Edits(Case):
    def setUp(self):
        super().setUp()
        if "readline" in sys.modules:
            patched = mock.patch("builtins.input", plain_input)
            patched.start()
            self.addCleanup(patched.stop)
        self.engine.person = True
        steps = [{"id": name, "kind": "agent", "prompt": "implement.md"} for name in ("build", "polish")]
        self.run_ = self.engine.start("repo", "DE-1", self.root, "main", {"name": "x", "steps": steps}, self.source)
        self.work = Path(self.run_.worktree)
        self.put(SETTINGS, "{}\n")
        self.put("src/app.py", "x\n")
        self.git("init", "-q")
        self.git("add", ".")

    def put(self, path, text):
        (self.work / path).parent.mkdir(parents=True, exist_ok=True)
        (self.work / path).write_text(text)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.work, check=True, capture_output=True)

    def text(self, path=SETTINGS):
        return (self.work / path).read_text()

    def ask(self, text=GOOD):
        """The agent ends its turn with this diff."""
        run = self.now_run()
        (self.kept() / "protected-edit.md").write_bytes(text if isinstance(text, bytes) else text.encode())
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def now_run(self):
        return self.engine.store.load("repo", "DE-1")

    def events(self, kind):
        return [e for e in self.engine.store.events(self.run_) if e["type"] == kind]

    def told(self):
        return self.tools.prompts[-1][-1]

    def command(self, *args):
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = protected_edit.command(self.engine, {}, ["apply-edit", "repo/DE-1", *args], lambda act: act())
        return code, said.getvalue()

    def yes(self):
        return self.command(self.now_run().edit_digest)


class Checks(Edits):
    def why(self, text):
        with self.assertRaises(protected_edit.Bad) as bad:
            protected_edit.check(self.work, text if isinstance(text, bytes) else text.encode())
        return str(bad.exception)

    def test_nested_protected_files_are_accepted(self):
        paths = ["packages/web/.claude/skills/x/SKILL.md", "tools/.mcp.json"]
        found = protected_edit.check(self.work, edit("".join(added(path, "one") for path in paths), *paths).encode())
        self.assertEqual(list(found.reasons), paths)

    def test_a_file_git_ignores_and_a_diff_in_a_code_fence_are_accepted(self):
        self.put(".gitignore", ".claude/own.md\n")
        self.put(".claude/own.md", "one\n")
        text = edit(f"```diff\n{diff('.claude/own.md', 'one', 'two')}```\n", ".claude/own.md")
        self.assertEqual(list(protected_edit.check(self.work, text.encode()).reasons), [".claude/own.md"])

    def test_any_other_file_is_refused_by_name(self):
        for path in ("src/app.py", ".claude/settings.local.json", "web/.claude/settings.local.json"):
            with self.subTest(path):
                self.put(path, "x\n")
                self.assertIn(f"touches `{path}`", self.why(edit(diff(SETTINGS, "{}", "[]") + diff(path, "x", "y"), SETTINGS, path)))

    def test_a_folder_with_the_name_of_workshops_own_settings_is_refused(self):
        for path in (".claude/settings.local.json/x", "web/.claude/settings.local.json/.mcp.json", ".claude/settings.local.json/.claude/x"):
            with self.subTest(path):
                self.assertIn(f"touches `{path}`", self.why(edit(added(path, "x"), path)))

    def test_both_names_of_a_rename_and_a_copy_are_checked(self):
        self.put(".claude/settings.local.json", "x\n")
        for source, target in (("rename from", "rename to"), ("rename old", "rename new"), ("copy from", "copy to")):
            for old, new, bad in (("src/app.py", ".claude/b.md", "src/app.py"), (SETTINGS, "src/b.md", "src/b.md"), (".claude/settings.local.json", ".claude/b.md", ".claude/settings.local.json"), ('"src/\\141pp.py"', ".claude/b.md", "src/app.py")):
                with self.subTest(source=source, old=old, new=new):
                    plain = old.strip('"')
                    self.assertIn(f"touches `{bad}`", self.why(edit(f"diff --git a/{plain} b/{new}\nsimilarity index 100%\n{source} {old}\n{target} {new}\n", new)))
        body = f"diff --git a/{SETTINGS} b/.claude/b.json\nsimilarity index 100%\nrename from {SETTINGS}\nrename to .claude/b.json\n"
        self.assertEqual(list(protected_edit.check(self.work, edit(body, ".claude/b.json").encode()).reasons), [".claude/b.json"])

    def test_a_change_of_mode_and_a_copy_between_protected_files_are_accepted(self):
        mode = f"diff --git a/{SETTINGS} b/{SETTINGS}\nold mode 100644\nnew mode 100755\n"
        copy = f"diff --git a/{SETTINGS} b/.claude/b.json\nsimilarity index 100%\ncopy from {SETTINGS}\ncopy to .claude/b.json\n"
        for body, path in ((mode, SETTINGS), (copy, ".claude/b.json")):
            found = protected_edit.check(self.work, edit(body, path).encode())
            self.assertEqual((list(found.reasons), SETTINGS in found.files), ([path], True))

    def test_a_name_that_is_not_text_is_given_as_codes(self):
        self.assertIn("`.claude/<U+DCFF>.md`", self.why(edit(added(".claude/x", "one").replace("b/.claude/x", '"b/.claude/\\377.md"').replace("a/.claude/x", '"a/.claude/\\377.md"'))))

    def test_links_binary_and_diffs_that_hold_nothing_are_refused(self):
        outside = self.root / "outside"
        outside.mkdir()
        (self.work / "web").mkdir()
        (self.work / "web/.claude").symlink_to(outside)
        (self.work / ".claude/link.md").symlink_to(outside / "x")
        link = added(".claude/l", "/etc/passwd", mode="120000").removesuffix("\n") + "\n\\ No newline at end of file\n"
        for name, text, said in (
            ("a new link", edit(link, ".claude/l"), "makes a link"),
            ("a linked folder", edit(added("web/.claude/a.md", "one"), "web/.claude/a.md"), "linked folder"),
            ("a link in place", edit(diff(".claude/link.md", "x", "y"), ".claude/link.md"), "is a link"),
            ("binary", edit("diff --git a/.claude/b b/.claude/b\nnew file mode 100644\nindex 0000000..1111111\nBinary files /dev/null and b/.claude/b differ\n", ".claude/b"), "binary"),
            ("a null byte", edit(added(".claude/b", "a\0b"), ".claude/b"), "binary"),
            ("empty", "", "no diff"),
            ("no diff", edit("", SETTINGS), "no diff"),
            ("not text", b"\xff" + GOOD.encode(), "UTF-8"),
            ("cut short", GOOD.rsplit("\n", 2)[0], "git can't apply it"),
            ("no fit", edit(diff(SETTINGS, "[]", "{}"), SETTINGS), "git can't apply it"),
            ("no change", edit(diff(SETTINGS, "{}", "{}"), SETTINGS), "changes nothing"),
            ("no reason", edit(diff(SETTINGS, "{}", "[]")), f"no reason for `{SETTINGS}`"),
        ):
            with self.subTest(name):
                self.assertIn(said, self.why(text))
        self.assertEqual((self.text(), list(outside.iterdir())), ("{}\n", []))

    def test_a_file_in_the_way_is_refused_but_a_file_and_a_folder_can_change_places(self):
        self.put(".claude/a", "x\n")
        self.put(".claude/b/c.md", "x\n")
        gone = lambda path: f"diff --git a/{path} b/{path}\ndeleted file mode 100644\n--- a/{path}\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"  # noqa: E731
        for body, path, bad in ((added(".claude/a/b.md", "y"), ".claude/a/b.md", ".claude/a"), (added(".claude/b", "y"), ".claude/b", ".claude/b/c.md")):
            self.assertIn(f"`{bad}` is in the way", self.why(edit(body, path)))
        self.ask(edit(gone(".claude/a") + added(".claude/a/b.md", "y") + gone(".claude/b/c.md") + added(".claude/b", "y"), ".claude/a", ".claude/a/b.md", ".claude/b/c.md", ".claude/b"))
        self.assertEqual((self.yes()[0], self.text(".claude/a/b.md"), self.text(".claude/b")), (0, "y\n", "y\n"))

    def test_a_file_or_folder_with_the_name_of_workshops_own_copy_is_refused(self):
        spare = ".claude/.settings.json.workshop"
        self.assertIn(f"`{spare}` is in the way", self.why(edit(added(spare, "one") + diff(SETTINGS, "{}", "[]"), spare, SETTINGS)))
        for inner in (f"{spare}/b.md", f"{spare}/deep/b.md"):
            self.assertIn(f"`{spare}` is in the way", self.why(edit(added(inner, "one") + diff(SETTINGS, "{}", "[]"), inner, SETTINGS)))
        self.put(spare, "mine\n")
        self.assertIn(f"`{spare}` is in the way", self.why(edit(diff(SETTINGS, "{}", "[]"), SETTINGS)))

    def test_the_repos_attributes_never_alter_what_is_shown_or_applied(self):
        self.git("config", "filter.x.clean", "grep -v hidden")
        self.put(".gitattributes", ".claude/** filter=x\n.mcp.json text eol=crlf\n")
        self.put(SETTINGS, "hidden\n{}\n")
        self.assertIn("git can't apply it", self.why(edit(f"--- a/{SETTINGS}\n+++ b/{SETTINGS}\n@@ -1 +1 @@\n-{{}}\n+[]\n", SETTINGS)))
        self.ask(edit(added(".mcp.json", "{}"), ".mcp.json"))
        self.yes()
        self.assertEqual((self.work / ".mcp.json").read_bytes(), b"{}\n")

    def test_a_reason_inside_the_diff_does_not_count(self):
        self.put(".claude/a.md", f" `{SETTINGS}`: fake\n")
        body = f"--- a/.claude/a.md\n+++ b/.claude/a.md\n@@ -1 +0,0 @@\n- `{SETTINGS}`: fake\n"
        self.assertIn(f"no reason for `{SETTINGS}`", self.why(edit(body + diff(SETTINGS, "{}", "[]"), ".claude/a.md")))

    def test_your_git_config_never_alters_what_is_applied(self):
        for key, value in (("apply.whitespace", "fix"), ("apply.ignoreWhitespace", "change"), ("core.autocrlf", "true")):
            self.git("config", key, value)
        self.ask(edit(diff(SETTINGS, "{}", "{} \t "), SETTINGS))
        self.assertEqual(self.yes()[0], 0)
        self.assertEqual((self.work / SETTINGS).read_bytes(), b"{} \t \n")


class Stop(Edits):
    def test_a_good_diff_waits_for_you_and_no_tick_or_lead_answers_it(self):
        run = self.ask()
        self.assertEqual((run.status, run.reason), ("waiting", f"build asks to change 1 protected file. Lines added: 1. Lines taken out: 1.\n- `{SETTINGS}`: the step needs it"))
        for _ in range(2):
            advance_all(self.engine)
        run = self.now_run()
        self.assertEqual((run.status, self.text(), self.events("answered")), ("waiting", "{}\n", []))
        self.assertEqual((lead.question(run), lead.stopped(run)), ("", ""))
        said = "\n".join([*self.source.reports, *map(str, self.engine.store.events(run))])
        self.assertNotIn("@@", said)

    def test_decide_never_applies_a_diff_and_sends_your_words_as_a_note(self):
        self.ask()
        [one] = asks.listing(self.engine, {})
        sent = []
        with mock.patch.object(self.engine, "dispatch", lambda *args, still: sent.append(args) or 0, create=True):
            for word in ("apply", "Apply it", "yes", "1", "ok", one.cards[0].options[0][0]):
                with self.assertRaises(ToolError):
                    asks.decide(self.engine, {}, str(one.number), word)
            self.assertEqual(sent, [])
            asks.decide(self.engine, {}, str(one.number), "Keep the old value")
        self.assertEqual(sent, [("retry", "repo/DE-1", "Keep the old value")])

    def leaves(self, status, **tools):
        """The run at the next look, with a diff in its folder and its agent in this status."""
        run = self.now_run()
        (self.kept() / "protected-edit.md").write_text(GOOD)
        self.tools.statuses[run.agent] = status
        for name, value in tools.items():
            setattr(self.tools, name, value)
        return self.engine.advance(run)

    def test_a_diff_proves_the_turn_ended_as_a_question_does(self):
        for status, tools in (("unknown", {}), ("idle", {"resets": self.now + 3600})):  # the second is a usage limit that hit after the diff
            with self.subTest(status):
                self.setUp()
                run = self.leaves(status, **tools)
                self.assertEqual((run.status, bool(run.edit_digest), run.resumes_at), ("waiting", True, 0))
                self.assertEqual([e["asked"] for e in self.events("spent")], [True])

    def test_a_diff_stops_a_restart_as_a_question_does(self):
        for status, minutes, reason in (("gone", 0, "has gone"), ("working", 46, "ran past its time limit")):
            with self.subTest(status):
                self.setUp()
                self.now += minutes * 60
                run = self.leaves(status)
                self.assertEqual((run.status, run.ruled), ("parked", {}))
                self.assertIn(reason, run.reason)

    def test_only_a_yes_that_applies_the_diff_is_logged_as_an_answer(self):
        self.ask()
        (self.kept() / "protected-edit.md").write_text(edit(diff(SETTINGS, "{}", "[]"), SETTINGS))
        for code, logged in ((1, []), (0, [("apply", "card")])):  # the first yes finds a changed diff, which is a new stop
            digest = self.now_run().edit_digest
            answered = asks.watch(self.engine, {}, self.engine.store, ["apply-edit", "repo/DE-1", digest], "board")
            self.assertEqual(self.command(digest)[0], code)
            answered(code)
            self.assertEqual([(e["choice"], e["via"]) for e in self.events("decided")], logged)

    def test_a_yes_applies_it_logs_it_and_the_step_goes_on(self):
        self.assertEqual(self.command(self.ask().edit_digest)[0], 0)
        self.assertEqual(self.text(), '{"a": 1}\n')
        [event] = self.events("protected_edit_applied")
        self.assertEqual((event["step"], event["files"], event["digest"]), ("build", [SETTINGS], hashlib.sha256(GOOD.encode()).hexdigest()))
        logged = [json.loads(line) for line in (self.engine.store.root / "audit.jsonl").read_text().splitlines()]
        self.assertEqual([(e["step"], e["by"]) for e in logged if e["type"] == "protected_edit_applied"], [("build", "terminal")])
        self.assertIn("Commit that change", self.told())
        run = self.now_run()
        self.assertEqual((run.status, run.current["id"]), ("running", "build"))
        run = self.finish_agent(run, run.agent, "build")
        self.assertEqual((run.current["id"], run.edit_told), ("polish", ""))

    def test_a_yes_typed_in_a_terminal_applies_it_and_is_logged_as_an_answer(self):
        self.ask()
        self.engine.environ = {}
        for typed, code, logged in (("no", 1, []), (" APPLY ", 0, [("apply", "terminal")])):
            answered = asks.watch(self.engine, {}, self.engine.store, ["apply-edit", "repo/DE-1"], "")
            with typing(typed):
                self.assertEqual(self.command()[0], code)
            answered(code)
            self.assertEqual([(e["choice"], e["via"]) for e in self.events("decided")], logged)
        self.assertEqual((self.text(), len(self.events("protected_edit_applied"))), ('{"a": 1}\n', 1))
        self.assertIn("Commit that change", self.told())
        run = self.now_run()
        self.assertEqual(self.finish_agent(run, run.agent, "build").current["id"], "polish")

    def test_each_applied_diff_keeps_its_copy(self):
        self.ask()
        self.yes()
        second = edit(diff(SETTINGS, '{"a": 1}', '{"a": 2}'), SETTINGS)
        self.ask(second)
        self.yes()
        self.assertEqual([(self.kept() / f"protected-edit-{n}.md").read_text() for n in (1, 2)], [GOOD, second])

    def test_a_bad_diff_goes_back_with_the_reason(self):
        run = self.ask(edit(diff("src/app.py", "x", "y") + diff(SETTINGS, "{}", "[]"), SETTINGS, "src/app.py"))
        self.assertEqual((run.status, self.text(), self.text("src/app.py")), ("running", "{}\n", "x\n"))
        self.assertIn("touches `src/app.py`", self.told())
        (self.kept() / "ask.md").write_text("Which?")
        self.assertIn("also left `ask.md`", (self.ask(), self.told())[1])

    def test_a_step_that_changes_nothing_may_not_ask(self):
        run = self.now_run()
        run.current["read_only"] = True
        self.engine.save(run)
        self.assertEqual(self.ask().status, "running")
        self.assertIn("changes no files", self.told())

    def test_bad_diffs_run_out_of_rounds_and_your_note_or_retry_renews_them(self):
        for rounds, go in ((1, self.engine.retry), (3, lambda run: self.engine.retry(run, "Try again"))):
            run = self.now_run()
            run.edit_rounds = rounds
            self.engine.save(run)
            for _ in range(rounds):
                self.assertEqual(self.ask("no").status, "running")
            run = self.ask("no")
            self.assertEqual((run.status, lead.stopped(run)), ("parked", ""))
            self.assertIn("It holds no diff.", run.reason)
            with self.assertRaisesRegex(KeyError, "no diff waiting"):
                self.command("x")
            self.assertEqual(go(run).status, "running")
        self.assertEqual(self.ask("no").status, "running")

    def test_a_run_takes_its_rounds_from_its_cell_and_two_without(self):
        self.assertEqual(self.run_.edit_rounds, 2)
        for cell, rounds in (("S-low", 1), ("M-high", 3), ("M-low", 2)):
            size, risk = cell.split("-")
            with self.subTest(cell), mock.patch.multiple(launch, make_source=mock.DEFAULT, floor_of=lambda *a: "", needs_labels=lambda *a: False, size_of=lambda *a: (size, "you"), risk_of=lambda *a: (risk, "you"), prepare_source=lambda *a: mock.Mock(**{"analysis.return_value": False})):
                engine = mock.Mock(**{"start.side_effect": lambda *a, **k: Run("repo", "7", "/", "main", {"steps": []})})
                self.assertEqual(launch.begin(engine, {"repos": {"repo": {"path": "/x"}}}, "repo", "7").edit_rounds, rounds)
        self.assertNotIn("rounds", profiles.shipped()["M-low"])


class Yes(Edits):
    def test_one_that_stopped_fitting_goes_back_unapplied(self):
        self.ask()
        self.put(SETTINGS, "[]\n")
        code, said = self.yes()
        self.assertEqual((code, self.text(), self.now_run().status), (1, "[]\n", "running"))
        self.assertIn("git can't apply it", self.told())
        self.assertIn("was not applied", self.told())

    def test_a_diff_that_has_gone_applies_nothing(self):
        self.ask()
        (self.kept() / "protected-edit.md").unlink()
        with typing("apply"):
            self.assertEqual(self.command()[0], 1)
        self.assertEqual((self.text(), self.now_run().status), ("{}\n", "running"))

    def test_a_yes_never_covers_another_diff(self):
        old = self.ask().edit_digest
        with self.assertRaisesRegex(KeyError, "another diff"):
            self.command("0" * 64)
        changed = edit(diff(SETTINGS, "{}", "[]"), SETTINGS)
        (self.kept() / "protected-edit.md").write_text(changed)
        self.assertEqual((self.command(old)[0], self.text()), (1, "{}\n"))
        run = self.now_run()
        self.assertEqual((run.status, run.edit_digest == old), ("waiting", False))
        self.assertEqual((self.yes()[0], self.text()), (0, "[]\n"))

    def test_a_yes_never_covers_files_that_changed_since_though_the_diff_still_fits(self):
        self.put(SETTINGS, "1\n2\n3\n4\n{}\n")
        old = self.ask(edit(f"--- a/{SETTINGS}\n+++ b/{SETTINGS}\n@@ -2,4 +2,4 @@\n 2\n 3\n 4\n-{{}}\n+[]\n", SETTINGS)).edit_digest
        self.put(SETTINGS, "one\n2\n3\n4\n{}\n")
        self.assertEqual((self.command(old)[0], self.text()), (1, "one\n2\n3\n4\n{}\n"))
        self.assertEqual((self.yes()[0], self.text()), (0, "one\n2\n3\n4\n[]\n"))

    def test_a_record_that_was_altered_is_never_shown_or_written(self):
        run = self.ask()
        run.edit_shown["files"]["src/app.py"] = run.edit_shown["files"][SETTINGS]
        self.engine.save(run)
        self.assertEqual(protected_edit.edit_text(run, self.kept() / "protected-edit.md"), protected_edit.CHANGED)
        self.assertEqual((self.yes()[0], self.text(), self.text("src/app.py")), (1, "{}\n", "x\n"))
        self.assertEqual((self.yes()[0], self.text(), self.text("src/app.py")), (0, '{"a": 1}\n', "x\n"))

    def test_a_path_out_of_bounds_is_refused_right_before_the_write(self):
        outside = self.root / ".claude/x.md"
        for path in (str(outside), "../.claude/x.md", ".git/.claude/x.md", "src/app.py"):
            with self.subTest(path), self.assertRaisesRegex(protected_edit.Bad, "isn't a protected file"):
                protected_edit._write(self.work, {path: [[], [0o644, ""]]}, 1)
        self.assertFalse(outside.exists())

    def test_only_a_person_may_apply_it(self):
        digest = self.ask().edit_digest
        self.engine.person = False
        for args in ((), (digest,)):
            with self.assertRaisesRegex(KeyError, "only a person"):
                self.command(*args)
        self.assertEqual((self.text(), self.now_run().status), ("{}\n", "waiting"))

    def test_run_agents_and_the_lead_tab_are_refused_the_command_but_not_your_session_after_the_handover(self):
        self.assertFalse(refused(agent_settings(self.work, base="main", acting=False)["permissions"]["deny"], "Bash", "workshop apply-edit repo/DE-1 abc"))
        self.assertTrue(refused(agent_settings(self.work, base="main")["permissions"]["deny"], "Bash", "workshop apply-edit repo/DE-1 abc"))
        tools, wrote = Tools.__new__(Tools), {}
        tools.lead_token = ""
        with mock.patch("workshop.tools.run"), mock.patch("workshop.tools.run_json", return_value={"result": {"root_pane": {"pane_id": "p"}}}), mock.patch("workshop.tools.settings_file", side_effect=lambda path, settings: wrote.update(settings)):
            tools._lead_tab("s", self.root / "lead", "", None, ["workshop"], LEAD_TAB, LEAD_TAB, resume=True)
        self.assertTrue(refused(wrote["permissions"]["deny"], "Bash", "workshop apply-edit repo/DE-1 abc"))

    def test_a_terminal_shows_it_whole_and_waits_for_the_word_outside_the_lock(self):
        self.ask(edit(added(".claude/a.md", *(["line"] * 2100), "la\u200bst"), ".claude/a.md"))
        for typed, code in (("no", 1), ("", 1), ("yes please", 1), (" Yes ", 0)):
            taken = []
            said = io.StringIO()
            with typing(lambda _: (self.assertEqual(taken, []), typed)[1]), contextlib.redirect_stdout(said):
                self.assertEqual(protected_edit.command(self.engine, {}, ["apply-edit", "DE-1"], lambda act: (taken.append(1), act())), code)
            self.assertEqual((self.work / ".claude/a.md").exists(), code == 0)
            self.assertIn("New rights can take effect at once", said.getvalue())
            self.assertIn("+la<U+200B>st", said.getvalue())

    def test_a_pane_closed_at_the_question_leaves_the_card_as_it_was(self):
        before = self.ask()
        for gone in (EOFError, KeyboardInterrupt):
            with typing(gone):
                self.assertEqual(self.command()[0], 1)
        self.assertEqual((self.now_run(), self.text()), (before, "{}\n"))

    def test_a_file_that_changes_at_the_question_applies_nothing_and_says_so(self):
        self.ask()
        with typing(lambda _: self.put(SETTINGS, "[]\n") or "yes"):
            code, said = self.command()
        self.assertEqual((code, self.text()), (1, "[]\n"))
        self.assertIn("nothing was applied", said.lower())

    def test_a_terminal_that_could_not_show_the_diff_takes_no_yes(self):
        self.ask()
        said = io.StringIO()
        with mock.patch.object(protected_edit, "_shown", side_effect=OSError("No space left on device")), typing("apply"), contextlib.redirect_stdout(said):
            self.assertEqual(protected_edit.command(self.engine, {}, ["apply-edit", "DE-1"], lambda act: act()), 1)
        self.assertEqual((self.text(), self.now_run().status), ("{}\n", "waiting"))
        self.assertIn("No space left on device", said.getvalue())

    def test_a_terminal_that_called_the_diff_changed_applies_nothing_even_if_it_is_put_back(self):
        self.ask()
        file = self.kept() / "protected-edit.md"
        file.write_text("another")

        def back(_):
            file.write_text(GOOD)
            return "apply"

        with typing(back), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(protected_edit.command(self.engine, {}, ["apply-edit", "DE-1"], lambda act: act()), 1)
        self.assertEqual((self.text(), self.now_run().status), ("{}\n", "waiting"))

    def test_a_second_look_after_a_stop_partway_applies_nothing(self):
        self.ask()
        with mock.patch.object(protected_edit, "_write", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.yes()
        self.assertEqual((self.command(protected_edit.RECHECK)[0], self.text(), self.now_run().status), (1, "{}\n", "waiting"))

    def test_new_hooks_need_one_yes_but_a_scripts_hooks_still_stop_the_run(self):
        self.tools.read_file = lambda path: Path(path).read_text() if Path(path).is_file() and self.work in Path(path).parents else None
        self.tools.file_at = lambda *args: None
        hooks = '{"hooks": {"Stop": ["x"]}}'
        card = "\n".join(edit_card(self.ask(edit(diff(SETTINGS, "{}", hooks), SETTINGS))))
        self.assertIn('A yes also accepts these hooks, which run outside the deny list:\n- `Stop`: `["x"]`', card)
        self.yes()
        run = self.now_run()
        self.assertEqual(self.engine._untrusted_hooks(run), {})
        self.assertEqual(self.finish_agent(run, run.agent, "build").status, "running")
        self.put(SETTINGS, '{"hooks": {"Stop": ["script"]}}\n')
        self.assertNotIn("hooks", "\n".join(edit_card(self.ask(edit(added(".claude/a.md", "one"), ".claude/a.md")))))
        self.yes()
        self.assertTrue(self.engine._untrusted_hooks(self.now_run()))
        run = self.ask(edit(diff(SETTINGS, '{"hooks": {"Stop": ["script"]}}', '{"hooks": {"Stop": ["y"]}}'), SETTINGS))
        self.assertIn("A yes does not accept these hooks", "\n".join(edit_card(run)))
        self.yes()
        self.assertTrue(self.engine._untrusted_hooks(self.now_run()))

    def test_with_no_slot_or_no_agent_it_stays_applied_and_the_agent_hears_later(self):
        self.ask()
        self.engine.full = lambda: True
        self.tools.statuses[self.run_.agent] = "gone"
        self.assertEqual((self.yes()[0], self.text()), (0, '{"a": 1}\n'))
        run = self.now_run()
        self.assertTrue(run.queued_at)
        self.engine.full = lambda: False
        run = self.engine.resume_answer(run)
        self.assertEqual((run.status, run.phase), ("running", "prompted"))
        self.assertIn("Commit that change", self.sent())

    def sent(self):
        return "\n".join(path.read_text() for path in self.kept().glob("prompt-*.md")) + self.told()


class CutOff(Edits):
    """Workshop stopped partway through a yes, so its record is still in the run."""

    def setUp(self):
        super().setUp()
        self.put(".claude/old.md", "x\n")
        (self.work / ".claude/old.md").chmod(0o755)
        rename = "diff --git a/.claude/old.md b/.claude/new.md\nsimilarity index 100%\nrename from .claude/old.md\nrename to .claude/new.md\n"
        self.digest = self.ask(edit(f"{rename}diff --git a/{SETTINGS} b/{SETTINGS}\n" + diff(SETTINGS, "{}", "[]"), ".claude/new.md", SETTINGS)).edit_digest
        with mock.patch.object(protected_edit, "_write", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.yes()
        self.assertEqual((self.text(), self.now_run().status, self.events("protected_edit_applied")), ("{}\n", "waiting", []))

    def applied_whole(self):
        run, new = self.now_run(), self.work / ".claude/new.md"
        self.assertEqual((self.text(), new.read_text(), new.stat().st_mode & 0o777, run.edit_write, run.edit_shown), ("[]\n", "x\n", 0o755, False, {}))
        self.assertFalse((self.work / ".claude/old.md").exists())
        [event] = self.events("protected_edit_applied")
        self.assertEqual((event["step"], event["files"]), ("build", [".claude/new.md", SETTINGS]))

    def half(self):
        """Workshop got as far as the first file."""
        self.put(SETTINGS, "[]\n")

    def heard(self):
        return "\n".join(path.read_text() for path in self.kept().glob("prompt-*.md")) + self.told()

    def test_no_tick_finishes_it_and_the_card_asks_for_the_yes_again(self):
        self.half()
        for _ in range(2):
            advance_all(self.engine)
        run = self.now_run()
        self.assertEqual((run.status, self.text(), (self.work / ".claude/old.md").exists()), ("waiting", "[]\n", True))
        self.assertIn("it may be half in place", "\n".join(edit_card(run)))

    def test_a_second_yes_applies_it_whole_from_the_record_alone(self):
        saved = self.now_run()
        (self.kept() / "protected-edit.md").unlink()
        self.half()
        self.assertEqual(self.command(self.digest)[0], 0)
        self.applied_whole()
        self.assertIn("Commit that change", self.told())
        self.engine.save(saved)  # stopped after the log, before the run was saved
        self.assertEqual(self.command(self.digest)[0], 0)
        self.applied_whole()

    def test_a_second_yes_writes_nothing_where_a_file_holds_neither_text(self):
        self.put(SETTINGS, "mine\n")
        for _ in range(2):
            self.assertEqual(self.command(self.digest)[0], 1)
        run = self.now_run()
        self.assertEqual((run.status, self.text(), (self.work / ".claude/old.md").exists(), len(self.events("check_failed"))), ("waiting", "mine\n", True, 1))
        self.assertIn(f"`{SETTINGS}` holds neither", run.reason)
        self.put(SETTINGS, "{}\n")
        self.assertEqual(self.command(self.digest)[0], 0)
        self.applied_whole()

    def test_a_second_yes_writes_nothing_from_an_altered_record(self):
        run = self.now_run()
        run.edit_shown["files"][SETTINGS][1] = run.edit_shown["files"][".claude/new.md"][1]
        self.engine.save(run)
        self.assertEqual((self.command(self.digest)[0], self.text(), self.now_run().status), (1, "{}\n", "waiting"))

    def test_what_moves_the_run_on_writes_nothing_and_says_what_may_have_changed(self):
        saved = self.now_run()
        diffed = (self.kept() / "protected-edit.md").read_text()
        for go in (lambda run: self.engine.answer(run, "No"), self.engine.retry, self.engine.accept, self.engine.drop):
            for half in (False, True):
                with self.subTest(go=go, half=half):
                    (self.kept() / "protected-edit.md").write_text(diffed)
                    self.put(SETTINGS, "[]\n" if half else "{}\n")
                    self.engine.save(saved)
                    before = len(self.events("check_failed"))
                    go(self.now_run())
                    run = self.now_run()
                    self.assertEqual((self.text(), run.edit_write, run.edit_digest), ("[]\n" if half else "{}\n", False, ""))
                    self.assertTrue((self.work / ".claude/old.md").exists())
                    self.assertEqual("no file changed" in run.edit_told, not half)
                    self.assertEqual(f"`{SETTINGS}` may hold part" in run.edit_told, half)
                    self.assertEqual(len(self.events("check_failed")) - before, int(half))
        self.assertEqual(self.events("protected_edit_applied"), [])

    def test_the_agent_hears_that_a_file_may_hold_part_of_it(self):
        self.half()
        self.engine.answer(self.now_run(), "No")
        self.assertIn(f"`{SETTINGS}` may hold part", self.heard())
        self.assertNotIn("no file changed", self.heard())

    def test_a_copy_that_a_kill_left_is_removed_or_named(self):
        saved, spare = self.now_run(), self.work / ".claude/.settings.json.workshop"
        spare.write_text("[")
        self.engine.answer(self.now_run(), "No")
        self.assertFalse(spare.exists())
        self.assertIn("no file changed", self.now_run().edit_told)
        self.engine.save(saved)
        spare.mkdir()  # which can't be removed as a file
        self.engine.answer(self.now_run(), "No")
        self.assertIn("`.claude/.settings.json.workshop` may hold part", self.now_run().edit_told)

    def test_a_second_yes_that_fails_leaves_no_copy_behind(self):
        spare, real = self.work / ".claude/.settings.json.workshop", Path.replace
        spare.write_text("[")

        def full(source, target):
            if Path(target).name == "new.md":
                raise OSError("disk full")
            return real(source, target)

        with mock.patch.object(Path, "replace", full):
            self.assertIn("disk full", self.command(self.digest)[1])
        self.assertIn("no file changed", self.now_run().edit_told)
        self.assertFalse(spare.exists())

    def test_a_restart_waits_until_it_is_settled(self):
        with self.assertRaisesRegex(Exception, "half in place"):
            self.engine.start("repo", "DE-1", self.root, "main", self.now_run().pipeline, self.source, restart=True)

    def test_files_behind_a_link_hold_up_this_run_until_that_is_cleared(self):
        outside = self.root / "outside"
        (self.work / ".claude").rename(outside)
        (self.work / ".claude").symlink_to(outside)
        self.assertEqual(self.command(self.digest)[0], 1)
        self.assertEqual((self.now_run().status, (outside / "settings.json").read_text()), ("waiting", "{}\n"))
        asked, *reasons = self.now_run().reason.splitlines()
        self.assertIn("only partly applied", asked)
        self.assertEqual(reasons, ["- `.claude/new.md`: the step needs it", f"- `{SETTINGS}`: the step needs it"])
        (self.work / ".claude").unlink()
        outside.rename(self.work / ".claude")
        self.assertEqual(self.command(self.digest)[0], 0)
        self.applied_whole()


class Killed(Edits):
    """Workshop is killed partway through a yes, at each call that makes, moves or removes a file or a folder, or sets its mode."""

    HOOKS = '{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo hi"}]}]}}'
    OLD = {SETTINGS: "{}\n", ".claude/a": "x\n", ".claude/gone/b.md": "x\n"}
    NEW = {SETTINGS: f"{HOOKS}\n", ".claude/a/c.md": "one\n", ".mcp.json": "{}\n"}

    def setUp(self):
        super().setUp()
        for path, text in self.OLD.items():
            self.put(path, text)
        gone = [f"diff --git a/{path} b/{path}\ndeleted file mode 100644\n--- a/{path}\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n" for path in (".claude/a", ".claude/gone/b.md")]
        body = "".join([diff(SETTINGS, "{}", self.HOOKS), *gone, added(".claude/a/c.md", "one"), added(".mcp.json", "{}")])
        self.digest = self.ask(edit(body, *{**self.OLD, **self.NEW})).edit_digest

    def files(self):
        return {name: path.read_text() for path in self.work.rglob("*") if path.is_file() and (name := path.relative_to(self.work).as_posix()).startswith((".claude/", ".mcp.json", "..mcp.json"))}

    def killed_at(self, call):
        """Whether the yes got as far as this call. It dies there, in a process of its own, with no clean-up."""
        calls = 0

        def counted(real):
            def run(path, *args, **kwargs):
                nonlocal calls
                calls += str(self.root) in str(path)
                if calls == call:
                    os._exit(9)
                return real(path, *args, **kwargs)
            return run

        child = os.fork()
        if not child:
            try:
                with contextlib.ExitStack() as patches:
                    for name in ("chmod", "mkdir", "replace", "rmdir", "unlink"):
                        patches.enter_context(mock.patch.object(os, name, counted(getattr(os, name))))
                    os._exit(self.command(self.digest)[0])
            finally:
                os._exit(1)
        code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
        self.assertIn(code, (0, 9))
        return code == 9

    def test_after_a_kill_at_any_point_a_yes_finishes_it_and_a_note_tells_the_truth(self):
        halves = 0
        for call in itertools.count(1):
            for then in ("yes", "note"):
                with self.subTest(call=call, then=then):
                    self.setUp()
                    if not self.killed_at(call):
                        self.assertEqual(self.files(), self.NEW)
                        self.assertGreater(halves, 5)  # or the kills missed the write
                        return
                    left = self.files()
                    halves += left not in (self.OLD, self.NEW)
                    self.engine = self.fresh_engine()
                    self.engine.person = True
                    advance_all(self.engine)
                    self.assertEqual(self.files(), left)
                    run = self.now_run()
                    if then == "note" and run.edit_digest:
                        self.engine.answer(run, "No")
                        now, told = self.files(), self.now_run().edit_told
                        self.assertEqual(now, {path: text for path, text in left.items() if not path.endswith(".workshop")})
                        changed = [path for path in {**self.OLD, **now} if now.get(path) != self.OLD.get(path)]
                        self.assertEqual("no file changed" in told, not changed)
                        self.assertEqual([path for path in changed if f"`{path}`" not in told], [])
                        continue
                    if run.edit_digest:
                        self.assertEqual(self.command(run.edit_digest)[0], 0)
                    self.assertEqual((self.files(), len(self.events("protected_edit_applied"))), (self.NEW, 1))


class Other(Edits):
    """Every way on that isn't a yes leaves the files alone, and the next agent hears so."""

    def not_applied(self):
        said = "\n".join(path.read_text() for path in self.kept().glob("prompt-*.md")) + self.told()
        self.assertIn("was not applied", said)
        run = self.now_run()
        self.assertEqual((self.text(), run.edit_digest, run.status), ("{}\n", "", "running"))
        self.assertTrue((self.kept() / "refused-edit.md").exists())

    def test_a_note_and_an_answer_that_says_apply(self):
        self.engine.answer(self.ask(), "apply")
        self.assertIn("answered:\n\napply", self.told())
        self.not_applied()

    def test_a_ticket_comment_that_says_apply(self):
        run = self.ask()
        self.source.said = [Comment(run.blocked_at + 1, True, "me", "apply")]
        self.engine.unblock(run)
        self.assertIn("answered:\n\napply", self.told())
        self.not_applied()

    def test_a_retry(self):
        self.engine.retry(self.ask())
        self.not_applied()

    def test_a_pass(self):
        self.engine.accept(self.ask())
        self.assertEqual(self.now_run().current["id"], "polish")
        self.not_applied()


class Card(Edits):
    """The card has the ask and opens the terminal. No key on it applies a diff."""

    def setUp(self):
        super().setUp()
        self.board = Board(self.engine, {"repos": {}}, lambda: self.now)
        self.sent = []
        self.board.send = lambda *args, **kwargs: self.sent.append(args)

    def open(self, text=GOOD):
        run = self.ask(text)
        self.board.reload()
        [card] = self.board.answers(run)
        self.board.begin_note(card)
        return card

    def type(self, text):
        self.board.insert(text)
        self.board.type_key(ENTER)

    def test_it_has_the_file_the_reason_the_count_and_the_command_but_no_diff(self):
        self.put(".claude/draft.md", "copied in\n" * 3)
        copy = "diff --git a/.claude/draft.md b/.claude/b.md\nsimilarity index 100%\ncopy from .claude/draft.md\ncopy to .claude/b.md\n"
        self.open(edit(diff(SETTINGS, "{}", '{"a": 1}') + copy, SETTINGS, ".claude/b.md"))
        shown = " ".join(line.text.strip() for line in self.board.note(100))
        for part in (f"`{SETTINGS}`: the step needs it", "Lines added: 4. Lines taken out: 1.", "`workshop apply-edit repo/DE-1`"):  # a copy counts in full
            self.assertIn(part, shown)
        everything = shown + "\n".join(line.text for line in self.board.detail(("repo", "DE-1"), WIDE))
        for part in ("copied in", '"a": 1', "@@"):
            self.assertNotIn(part, everything)

    def test_enter_opens_the_terminal_and_leaves_the_run_stopped(self):
        card = self.open()
        self.board.type_key(ENTER)
        self.assertEqual((self.tools.edits_opened, self.sent, self.board.asking), ([card.key], [], None))
        self.assertEqual((self.text(), self.now_run().status), ("{}\n", "waiting"))
        self.board.begin_note(card)  # still there to answer

    def test_the_command_is_said_where_no_terminal_opens(self):
        self.open()
        with mock.patch.object(self.tools, "open_edit", side_effect=ToolError("herdr has gone")):
            self.board.type_key(ENTER)
        self.assertIn("Run `workshop apply-edit repo/DE-1` in your own. herdr has gone", self.board.message)

    def test_the_terminal_opens_beside_the_board_and_runs_the_command(self):
        ran = []
        with mock.patch("workshop.tools.run_json", side_effect=lambda *args: ran.append(args) or {"result": {"pane": {"pane_id": "w1:p9"}}}), mock.patch("workshop.tools.run", side_effect=lambda *args, **_: ran.append(args)):
            Tools().open_edit("repo/DE-1")
        split, command = ran
        self.assertEqual((split[:4], split[-1]), (("herdr", "pane", "split", "--current"), "--focus"))
        self.assertEqual(command, ("herdr", "pane", "run", "w1:p9", f"{Path.home()}/.local/bin/workshop apply-edit repo/DE-1"))

    def test_words_are_a_note_and_a_yes_typed_here_does_nothing(self):
        card = self.open()
        for typed in (" APPLY ", "yes"):
            self.type(typed)
            self.assertEqual((self.sent, self.tools.edits_opened, self.board.asking), ([], [], card))
            self.board.typed, self.board.cursor = "", 0
        self.type("another way")
        self.assertEqual(self.sent, [("retry", card.key, "another way")])

    def test_it_says_when_an_edit_may_be_half_in_place(self):
        self.ask()
        with mock.patch.object(protected_edit, "_write", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.yes()
        self.board.reload()
        [card] = self.board.answers(self.now_run())
        self.assertIn("it may be half in place", " ".join(card.context))


class Printed(Edits):
    """What the terminal prints before it asks for a yes."""

    def printed(self, text, width=80):
        self.ask(text)
        said = io.StringIO()
        with typing("no", width), contextlib.redirect_stdout(said):
            self.assertEqual(protected_edit.command(self.engine, {}, ["apply-edit", "DE-1"], lambda act: act()), 1)
        return said.getvalue().split("\n")

    def test_the_end_of_a_padded_line_never_looks_like_a_line_of_its_own(self):
        for tail in ("-  deny everything", "9 | -  deny everything", "\u6f22" * 50 + "- deny everything"):
            for width in (40, 80, 121):
                with self.subTest(tail=tail, width=width):
                    self.setUp()
                    rows = self.printed(edit(added(".claude/a.md", "one", "x" + " " * 600 + tail, "three"), ".claude/a.md"), width)
                    self.assertLessEqual(max(map(columns, rows[: rows.index("Nothing was applied.")])), width)
                    diffed = rows[rows.index("") + 1 : rows.index("Nothing was applied.")]
                    lines = {}
                    for row in diffed:
                        gutter, text = row[:4], row[4:]
                        if gutter.strip():
                            lines[len(lines) + 1] = ""
                            self.assertEqual(gutter, f"{len(lines)} | ")
                        lines[len(lines)] += text
                    self.assertEqual("\n".join(lines.values()), protected_edit.edit_text(self.now_run(), self.kept() / "protected-edit.md").strip("\n"))
                    self.assertEqual(diffed[diffed.index("9 | +three") - 1][:4], "    ")  # where the tail ends

    def test_a_padded_reason_or_hook_never_looks_like_a_line_of_the_diff(self):
        hooks = json.dumps({"hooks": {"Stop": ["x" + " " * 200 + "9 | -deny"]}})
        rows = self.printed(f"- `{SETTINGS}`: fine{' ' * 200}9 | -deny\n\n" + diff(SETTINGS, "{}", hooks))
        self.assertEqual([row for row in rows[: rows.index("")] if row[:1].strip()], [])
        self.assertIn("fine 9 | -deny", " ".join(rows))

    def test_a_tab_above_the_diff_prints_as_a_code(self):
        (self.kept() / "brief.md").write_text("# DE-1: a\t9 | -title\n")
        name = ".claude/a\t9 | -name.md"
        hooks = json.dumps({"hooks": {"Stop\t9 | -hook": ["x"]}})
        quoted = name.replace("\t", "\\t")
        new = f'diff --git "a/{quoted}" "b/{quoted}"\nnew file mode 100644\n--- /dev/null\n+++ "b/{quoted}"\n@@ -0,0 +1 @@\n+one\n'
        rows = self.printed(f"- `{name}`: fine\t9 | -reason\n" + edit(new + diff(SETTINGS, "{}", hooks), SETTINGS), 200)
        above = "\n".join(rows[: rows.index("")])
        self.assertNotIn("\t", above)
        for part in ("title", "name", "reason", "hook"):
            self.assertIn(f"<U+0009>9 | -{part}", above)

    def test_control_codes_bidirectional_marks_and_tabs_print_as_codes(self):
        text = "\n".join(self.printed(edit(added(".claude/a.md", "a\tb\x1b[2Kc\rd\u202ee\u200bf"), ".claude/a.md"), 200))
        self.assertIn("+a<U+0009>b<U+001B>[2Kc<U+000D>d<U+202E>e<U+200B>f", text)

    def test_it_starts_with_the_ticket_the_file_and_the_reason(self):
        (self.kept() / "brief.md").write_text("# DE-1: Run the new check\n\nMore.\n")
        rows = self.printed(GOOD)
        self.assertEqual(rows[0].strip(), "repo/DE-1  Run the new check")
        self.assertIn(f"- `{SETTINGS}`: the step needs it", [row.strip() for row in rows])

    def test_the_diff_is_the_one_workshop_made_and_not_the_agents_text(self):
        self.put(".claude/draft.md", "copied in\n")
        self.put(".claude/.gitattributes", "* -diff\n")
        text = "\n".join(self.printed(edit("diff --git a/.claude/draft.md b/.claude/b.md\nsimilarity index 100%\ncopy from .claude/draft.md\ncopy to .claude/b.md\n", ".claude/b.md")))
        self.assertIn("+copied in", text)
        self.assertNotIn("copy from", text)

    def test_settings_too_deep_to_read_are_still_shown(self):
        run = self.ask(edit(diff(SETTINGS, "{}", "[" * 200_000), SETTINGS))
        self.assertEqual(run.status, "waiting")
        self.assertIn("can't be read as settings", "\n".join(edit_card(run)))

    def test_visible_keeps_what_shows(self):
        self.assertEqual(visible("é\t漢\r\n\u202e\ufe0f"), "é\t漢<U+000D>\n<U+202E><U+FE0F>")


class Terminal(Edits):
    """The command in a real terminal device, as its width decides whether a yes counts."""

    def resize(self, terminal, width):
        fcntl.ioctl(terminal, termios.TIOCSWINSZ, struct.pack("HHHH", 24, width, 0, 0))

    def answer(self, width, then=None, columns=""):
        """Types `yes`, after a change to the second width where there is one. Returns the exit code and what it printed."""
        self.setUp()
        self.ask()
        child, terminal = pty.fork()
        if not child:
            code = 7
            signal.alarm(20)
            try:
                self.resize(0, width)
                sys.stdin, sys.stdout = open(0), open(1, "w")
                sys.__stdin__, sys.__stdout__, sys.stderr = sys.stdin, sys.stdout, sys.stdout
                os.environ["COLUMNS"] = columns
                code = protected_edit.command(self.engine, {}, ["apply-edit", "repo/DE-1"], lambda act: act())
                sys.stdout.flush()
            finally:
                os._exit(code)
        said, waits = b"", then
        if not waits:
            os.write(terminal, b"yes\n")
        with contextlib.suppress(OSError):  # how Linux says the other end has closed
            while got := os.read(terminal, 65536):
                said += got
                if b"to apply it: " in said and waits:
                    self.resize(terminal, then)
                    os.write(terminal, b"yes\n")
                    waits = None
        os.close(terminal)
        return os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), said.decode()

    def test_one_under_40_columns_says_why_and_takes_no_yes(self):
        for width, columns in ((39, ""), (39, "200"), (16, "")):
            with self.subTest(width=width, columns=columns):
                code, said = self.answer(width, columns=columns)
                self.assertEqual((code, self.text(), self.now_run().status), (1, "{}\n", "waiting"))
                self.assertIn(f"This terminal is {width} columns wide", said)
                self.assertNotIn("@@", said)
        code, said = self.answer(40, columns="20")
        self.assertEqual((code, self.text()), (0, '{"a": 1}\n'), said)

    def test_a_yes_piped_in_applies_nothing(self):
        self.ask()
        (self.root / "typed").write_text("yes\n")
        with (self.root / "typed").open() as piped, mock.patch.object(sys, "stdin", piped):
            code, said = self.command()
        self.assertEqual((code, self.text(), self.now_run().status), (1, "{}\n", "waiting"))
        self.assertIn("no terminal width here", said)

    def test_one_that_changed_width_after_the_print_applies_nothing(self):
        for then in (60, 100):
            with self.subTest(then=then):
                code, said = self.answer(80, then)
                self.assertEqual((code, self.text(), self.now_run().status), (1, "{}\n", "waiting"))
                self.assertIn("Open the diff again", said)
        self.assertEqual((self.answer(80)[0], self.text()), (0, '{"a": 1}\n'))


class Told(unittest.TestCase):
    def test_every_step_that_may_change_files_is_told_how_to_ask(self):
        for fields in ({}, {"fixing": True, "pr": "u"}, {"resolving": True, "fixing": True, "pr": "u"}, {"replying": True, "pr": "u"}):
            run = Run("r", "1", "/", "main", {"steps": []}, **fields)
            for step, told in (({"id": "x"}, True), ({"id": "x", "read_only": True}, False), ({"id": "x", "interactive": True}, False)):
                with self.subTest(**fields, **step):
                    self.assertEqual(PROTECTED in step_prompt(run, step, "Do it.", {}), told)


if __name__ == "__main__":
    unittest.main()
