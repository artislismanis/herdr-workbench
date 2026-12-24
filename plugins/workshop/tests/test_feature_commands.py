"""A command lives in its own feature file and page, so two PRs that each add one share no line."""

import isolation  # noqa: F401
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from test_features import added, run
from workshop import __main__ as cli, features
from workshop.features import protected_edit
from workshop.launch import busy

ROOT = Path(__file__).resolve().parents[3]
PAGE = ROOT / "docs/reference/commands.md"
PAGES = ROOT / "plugins/workshop/workshop/features"
MOVED = ("status", "stats")
SHOWS_THE_LOCK = """from ..launch import busy
from . import Command


def command(engine, cfg, argv, locked):
    locked(lambda: print(busy(engine.store.root)))


COMMANDS = {{"{name}": Command("{name} <[repo/]key>", 1, command, reads=True, names_run=True)}}
"""
SHOWS_ITS_WORDS = """from . import Command


def command(engine, cfg, argv, locked):
    print(*argv)


COMMANDS = {{"words": Command("words <word>", 1, command{marks})}}
"""


def feature_commands():
    return features.gather("COMMANDS", cli.COMMANDS, "__main__.py")


class Configured(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.config = self.home / "config.toml"
        self.config.write_text("[repos]\n", encoding="utf-8")
        patch = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.config), "XDG_STATE_HOME": folder.name})
        patch.start()
        self.addCleanup(patch.stop)


class TwoBranches(Configured):
    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=self.repo, capture_output=True, text=True, check=True).stdout

    def workshop(self, *args):
        done = subprocess.run([sys.executable, "-m", "workshop", *args], cwd=self.plugin, capture_output=True, text=True, env=os.environ | {"PYTHONPATH": str(self.plugin)})
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_each_adds_a_command_that_takes_a_run_and_they_merge(self):
        self.repo = self.home / "repo"
        self.plugin = self.repo / "plugins/workshop"
        shutil.copytree(ROOT / "plugins/workshop", self.plugin, ignore=shutil.ignore_patterns("__pycache__", "tests", "evals"))
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "base")
        for name in ("aaa", "aab"):
            self.git("checkout", "-q", "-b", name, "main")
            (self.plugin / f"workshop/features/{name}.py").write_text(SHOWS_THE_LOCK.format(name=name), encoding="utf-8")
            (self.plugin / f"workshop/features/{name}.md").write_text(f"# What {name} does\n", encoding="utf-8")
            self.git("add", ".")
            self.git("commit", "-q", "-m", name)
        self.git("merge", "-q", "--no-edit", "aaa")
        changed = self.git("diff", "--name-only", "main", "HEAD").split()
        self.assertEqual(changed, [f"plugins/workshop/workshop/features/{name}.{kind}" for name in ("aaa", "aab") for kind in ("md", "py")])
        listed = cli.forms(self.workshop("help").strip())
        for name in ("aaa", "aab"):
            self.assertEqual(listed.count(f"{name} <[repo/]key>"), 1)
            self.assertIn(f"the lock has been held for {name} r/5 for", self.workshop(name, "r/5"))


class Marks(Configured):
    def test_apply_edit_names_its_run_in_the_message_on_the_lock(self):
        self.assertNotIn("apply-edit", cli.NAMES_A_RUN)
        said = replace(protected_edit.COMMANDS["apply-edit"], run=lambda engine, cfg, argv, locked: locked(lambda: print(busy(engine.store.root))))
        with mock.patch.dict(protected_edit.COMMANDS, {"apply-edit": said}):
            self.assertIn("the lock has been held for apply-edit r/5 for", run("apply-edit", "r/5")[1])

    def test_a_command_with_no_mark_names_no_word_in_the_message_on_the_lock(self):
        with added(words=SHOWS_THE_LOCK.format(name="words").replace(", names_run=True", "")):
            self.assertIn("the lock has been held for words for", run("words", "secret")[1])

    def test_a_marked_command_typed_with_no_word_still_runs(self):
        with added(words=SHOWS_THE_LOCK.format(name="words").replace(", 1,", ", 0,")):
            self.assertIn("the lock has been held for words for", run("words")[1])

    def test_json_works_before_or_after_the_other_words_and_comes_last(self):
        with added(words=SHOWS_ITS_WORDS.format(marks=", json=True")):
            for typed in (("--json", "a", "b"), ("a", "--json", "b"), ("a", "b", "--json")):
                with self.subTest(typed):
                    self.assertEqual(run("words", *typed), (0, "words a b --json", ""))
            self.assertEqual(run("words", "a"), (0, "words a", ""))

    def test_json_is_not_one_of_the_words_a_command_needs(self):
        with added(words=SHOWS_ITS_WORDS.format(marks=", json=True")):
            self.assertEqual(run("words", "--json")[:2], (2, ""))

    def test_a_command_that_does_not_take_json_keeps_the_word_where_it_was(self):
        with added(words=SHOWS_ITS_WORDS.format(marks="")):
            self.assertEqual(run("words", "a", "--json", "b"), (0, "words a --json b", ""))


class Moved(Configured):
    def test_they_come_from_feature_files_and_help_lists_each_once(self):
        listed = [form.split()[0] for form in cli.forms(run("help")[1])]
        for name in MOVED:
            self.assertNotIn(name, cli.COMMANDS)
            self.assertTrue(feature_commands()[name].reads)
        self.assertEqual((listed.count("status"), listed.count("stats")), (1, 3))  # `stats --by-arm` and `--by-version` are forms of their own

    def test_their_help_prints_the_same_forms(self):
        self.assertEqual(run("status", "--help"), (0, "Usage: workshop status [--json]", ""))
        self.assertEqual(run("stats", "--help"), (0, "Usage: workshop stats [--json | --share [--since <date>]] | stats --by-arm [--json] | stats --by-version [--json]", ""))

    def test_a_broken_config_is_named_before_a_wrong_since(self):
        self.config.write_text("max_usd = -1\n", encoding="utf-8")
        code, _, err = run("stats", "--since", "soon")
        self.assertEqual(code, 1)
        self.assertIn("max_usd", err)


class Notes(Configured):
    def noted(self, text):
        """The feature commands that a paragraph, bullet, heading or table row of `text` opens with."""
        names = "|".join(map(re.escape, feature_commands()))
        return re.findall(rf"(?m)^[\s#|*-]*`(?:workshop )?({names})[ `]", text)

    def test_the_commands_page_has_no_note_on_a_feature_command(self):
        self.assertEqual(self.noted(PAGE.read_text(encoding="utf-8")), [])

    def test_a_note_in_any_form_is_found(self):
        for line in ("`workshop status`: Every run.", "| `stats` | `first_pass` | |", "- `workshop hold off`: ends it.", "### `workshop rate`"):
            with self.subTest(line):
                self.assertEqual(len(self.noted(f"Text.\n\n{line}\n")), 1)
        self.assertEqual(self.noted("- `stats_lines(events)`: lines.\n`workshop start`: Starts it.\n"), [])

    def test_each_page_holds_every_json_field_its_command_prints(self):
        for name, calls in {"status": [()], "stats": [(), ("--by-arm",), ("--by-version",)]}.items():
            section = (PAGES / f"{name}.md").read_text(encoding="utf-8").partition("\n## JSON output\n")[2]
            for words in calls:
                code, out, err = run(name, *words, "--json")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual([field for field in json.loads(out) if f"`{field}`" not in section], [], name)

    def test_the_section_on_json_links_both_pages(self):
        section = PAGE.read_text(encoding="utf-8").partition("\n### JSON output\n")[2]
        for name in MOVED:
            self.assertIn(f"/features/{name}.md", section)


if __name__ == "__main__":
    unittest.main()
