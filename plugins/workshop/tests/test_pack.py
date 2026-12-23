import isolation  # noqa: F401
import gc
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import pack  # noqa: E402
from workshop.tools import Tools  # noqa: E402

BASE = {
    "app/money.py": "def round_up(value):\n    return int(value) + 1\n\n\ndef total(items):\n    return round_up(sum(items))\n\n\ndef gone():\n    return 1\n",
    "app/bill.py": "from app.money import total\n\n\ndef bill(items):\n    return total(items)\n\n\ndef old_user():\n    return gone()\n",
    "tests/test_money.py": "from app.money import total\n\n\ndef test_total():\n    assert total([1]) == 2\n",
    "deploy.sh": "#!/bin/sh\nstamp() {\n  date\n}\nship() {\n  echo ship\n}\n",
    "release.sh": "#!/bin/sh\n. ./deploy.sh\nship now\n",
    ".gitignore": ".env\n",
}
CHANGE = {
    "app/money.py": "def round_up(value):\n    return int(value) + 1\n\n\ndef total(items):\n    return round_up(sum(items)) + 0\n",
    "deploy.sh": "#!/bin/sh\nstamp() {\n  date\n}\nship() {\n  stamp\n  echo ship\n}\n",
    "app/new.py": "open('ran', 'w')\n\n\ndef fresh():\n    return 2\n",
    ".env": "SECRET=hunter2\n",
}


class Repo(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.git("init", "-q")
        self.base = self.commit(BASE)

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x", "-c", "commit.gpgsign=false", *args], cwd=self.work, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, files):
        for name, text in files.items():
            (self.work / name).parent.mkdir(parents=True, exist_ok=True)
            (self.work / name).write_text(text)

    def commit(self, files):
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-qm", "x")
        return self.git("rev-parse", "HEAD^{tree}")

    def built(self, change, **options):
        self.write(change)
        return pack.build(self.work, self.base, Tools().snapshot(self.work), **options)


def section(text, title):
    return text.partition(f"\n## {title}\n")[2].partition("\n## ")[0]


class Fixture(Repo):
    def test_it_holds_the_changed_functions_and_what_is_round_them(self):
        text = self.built(CHANGE)
        changed, callers, callees, tests = (section(text, title) for title in ("Changed functions", "Callers", "Callees", "Tests that name a changed function"))
        self.assertIn("### app/money.py:5 total", changed)
        self.assertIn("### app/new.py:4 fresh", changed)
        self.assertNotIn("round_up(value)", changed)
        self.assertIn("### app/bill.py:4 bill", callers)
        self.assertIn("### app/money.py:1 round_up", callees)
        self.assertIn("### tests/test_money.py:4 test_total", tests)
        self.assertIn("matched by name", text)

    def test_a_removed_function_brings_the_callers_left_behind(self):
        text = self.built(CHANGE)
        self.assertIn("`gone` in `app/money.py` is removed or renamed.", text)
        self.assertIn("### app/bill.py:8 old_user", section(text, "Callers"))

    def test_a_shell_script_is_read_by_grep(self):
        text = self.built(CHANGE)
        self.assertIn("### deploy.sh:5 ship", section(text, "Changed functions"))
        self.assertIn("- release.sh:3: ship now", section(text, "Callers"))
        self.assertIn("- release.sh:2: . ./deploy.sh", section(text, "Callers"))
        self.assertIn("### deploy.sh:2 stamp", section(text, "Callees"))

    def test_new_files_are_in_an_ignored_one_is_not_and_nothing_runs(self):
        text = self.built(CHANGE)
        self.assertIn("+def fresh():", section(text, "The diff"))
        self.assertNotIn("hunter2", text)
        self.assertFalse((self.work / "ran").exists())

    def test_it_holds_no_commit_id_or_folder_so_the_same_change_builds_the_same_pack(self):
        first = self.built(CHANGE)
        self.assertNotIn(str(self.work), first)
        self.commit({})
        self.assertNotIn(self.git("rev-parse", "HEAD")[:10], first)

    def test_a_skipped_path_is_in_no_part(self):
        text = self.built(CHANGE | {"tests/test_secret.py": "def test_hidden():\n    assert total([9]) == 'sentinel'\n"}, skip=["tests/test_secret.py"])
        self.assertNotIn("sentinel", text)
        self.assertNotIn("test_secret", text)


class Odd(Repo):
    def test_a_file_ast_cannot_parse_still_gives_a_pack(self):
        text = self.built({"app/money.py": "def total(:\n"})
        self.assertIn("`ast` can't parse `app/money.py`", text)
        self.assertIn("+def total(:", text)

    def test_a_deleted_file_still_gives_a_pack_with_its_callers(self):
        (self.work / "app/money.py").unlink()
        text = self.built({})
        self.assertIn("`app/money.py` is deleted.", text)
        self.assertIn("### app/bill.py:4 bill", section(text, "Callers"))

    def test_an_empty_diff_still_gives_a_pack(self):
        self.assertIn("The diff is empty.", self.built({}))

    def test_two_functions_of_one_name_are_listed_apart(self):
        text = self.built({"app/other.py": "def round_up(value):\n    return value\n", "app/money.py": CHANGE["app/money.py"]})
        self.assertIn("### app/money.py:1 round_up", text)
        self.assertIn("### app/other.py:1 round_up", text)


class Matched(Repo):
    def test_a_function_is_not_listed_for_a_removal_next_to_it(self):
        self.base = self.commit({"app/two.py": "def first():\n    return 1\n\n\ndef second():\n    return 2\n"})
        text = self.built({"app/two.py": "def first():\n    return 1\n"})
        self.assertNotIn("first", section(text, "Changed functions"))

    def test_a_function_name_in_a_workflow_is_no_caller(self):
        self.base = self.commit({".github/workflows/ci.yml": "name: total\n"})
        text = self.built({"app/money.py": CHANGE["app/money.py"]})
        self.assertNotIn("ci.yml", section(text, "Callers"))

    def test_a_workflow_that_runs_a_changed_script_is_a_caller(self):
        self.base = self.commit({".github/workflows/ci.yml": "run: ./deploy.sh\n"})
        self.assertIn("- .github/workflows/ci.yml:1: run: ./deploy.sh", section(self.built({"deploy.sh": CHANGE["deploy.sh"]}), "Callers"))

    def test_lines_grep_found_come_after_parsed_callers(self):
        text = self.built({"release.sh": "#!/bin/sh\n. ./deploy.sh\nship it\n", "deploy.sh": CHANGE["deploy.sh"], "app/money.py": CHANGE["app/money.py"]})
        callers = section(text, "Callers")
        self.assertLess(callers.index("### app/bill.py:4 bill"), callers.index("- release.sh:3"))


    def test_a_removed_setter_is_noted_though_its_getter_stays(self):
        getter = "class C:\n    @property\n    def v(self):\n        return self._v\n"
        self.base = self.commit({"app/c.py": getter + "\n    @v.setter\n    def v(self, value):\n        self._v = value\n", "use/c.py": "def use(c):\n    v(c)\n"})
        text = self.built({"app/c.py": getter})
        self.assertEqual(text.count("`C.v` in `app/c.py` is removed or renamed."), 1)
        self.assertIn("### use/c.py:1 use", section(text, "Callers"))
        self.assertNotIn("app/c.py:2 C.v", section(text, "Changed functions"))

    def test_a_removed_getter_and_setter_give_one_note(self):
        both = "    @property\n    def v(self):\n        return self._v\n\n    @v.setter\n    def v(self, value):\n        self._v = value\n"
        self.base = self.commit({"app/c.py": "class C:\n    x = 1\n\n" + both})
        text = self.built({"app/c.py": "class C:\n    x = 1\n"})
        self.assertEqual(text.count("`C.v` in `app/c.py` is removed or renamed."), 1)


class Limits(Repo):
    def test_a_build_past_its_time_limit_stops(self):
        self.write({"app/money.py": CHANGE["app/money.py"]})
        after, start = Tools().snapshot(self.work), pack.time.monotonic()
        clock = mock.Mock(side_effect=[start, *[start + 11] * 1000])
        with mock.patch.object(pack.time, "monotonic", clock), self.assertRaisesRegex(pack.ToolError, "ran past"):
            pack.build(self.work, self.base, after)

    def late(self, name, within=None):
        """The pack where time runs out as `pack.<name>` is called, or once `pack.<within>` has started."""
        self.write(CHANGE)
        after, clock, real = Tools().snapshot(self.work), [0.0], getattr(pack, name)

        def run_out(*args):
            clock[0] = pack.SECONDS + 1
            return real(*args)

        with mock.patch.object(pack.time, "monotonic", lambda: clock[0]), mock.patch.object(pack, name, run_out), self.assertRaises(pack.ToolError) as raised:
            pack.build(self.work, self.base, after)
        return getattr(raised.exception, "text", "")

    def test_time_out_after_the_diff_gives_the_parts_built_so_far(self):
        text = self.late("callees")
        self.assertIn("Time ran out, so these parts are missing or incomplete: Callees.\n", text)
        self.assertIn("+def fresh():", section(text, "The diff"))
        self.assertIn("### app/money.py:5 total", section(text, "Changed functions"))
        self.assertIn("### app/bill.py:4 bill", section(text, "Callers"))

    def test_time_out_in_the_callers_names_each_part_not_built(self):
        text = self.late("callers")
        self.assertIn("missing or incomplete: Callers, Callees, Tests that name a changed function.\n", text)
        self.assertIn("### app/money.py:5 total", section(text, "Changed functions"))

    def test_callers_found_before_time_ran_out_are_kept(self):
        self.write(CHANGE)
        after, clock, real, hits = Tools().snapshot(self.work), [0.0], pack.Tree.grep_words, []

        def run_out(tree, words):
            found = real(tree, words)
            hits.append(found)
            return found

        def parsed_then_late(module):
            clock[0] = pack.SECONDS + 1 if hits else clock[0]
            return called(module)

        called = pack.called
        with mock.patch.object(pack.time, "monotonic", lambda: clock[0]), mock.patch.object(pack.Tree, "grep_words", run_out), mock.patch.object(pack, "called", parsed_then_late), self.assertRaises(pack.Partial) as raised:
            pack.build(self.work, self.base, after)
        self.assertIn("### app/bill.py:4 bill", section(raised.exception.text, "Callers"))

    def test_callees_found_before_time_ran_out_are_kept_and_the_collector_is_on_again(self):
        self.write(CHANGE)
        after, clock, real = Tools().snapshot(self.work), [0.0], pack.Tree.grep

        def run_out(tree, *args, **options):
            found = real(tree, *args, **options)
            clock[0] = pack.SECONDS + 1 if pack.GREP_DEF in args else clock[0]
            return found

        with mock.patch.object(pack.time, "monotonic", lambda: clock[0]), mock.patch.object(pack.Tree, "grep", run_out), self.assertRaises(pack.Partial) as raised:
            pack.build(self.work, self.base, after)
        self.assertIn("### app/money.py:1 round_up", section(raised.exception.text, "Callees"))
        self.assertTrue(gc.isenabled())

    def test_the_collector_is_off_while_the_parts_are_gathered_and_on_again_after(self):
        seen, real = [], pack.gather

        def look(*args):
            seen.append(gc.isenabled())
            return real(*args)

        with mock.patch.object(pack, "gather", look):
            self.built(CHANGE)
        self.assertEqual(([False], True), (seen, gc.isenabled()))

    def test_five_callees_of_one_name_are_shown_and_the_rest_counted(self):
        self.base = self.commit({f"use/h{n}.py": "def helper():\n    return 1\n" for n in range(6)})
        text = self.built({"app/x.py": "def go():\n    return helper()\n"})
        self.assertEqual(section(text, "Callees").count(" helper\n"), 5)
        self.assertIn("callees named `helper`: 1 left out", text)

    def test_a_long_caller_and_a_long_test_are_cut_round_the_line(self):
        filler = "".join(f"    x{n} = {n}\n" for n in range(300))
        self.base = self.commit({"use/long.py": f"def long_use(items):\n{filler}    total(items)\n{filler}", "tests/test_long.py": f"def test_long():\n{filler}    total([1])\n{filler}"})
        text = self.built({"app/money.py": CHANGE["app/money.py"]})
        for title, call in (("Callers", "total(items)"), ("Tests that name a changed function", "total([1])")):
            said = section(text, title)
            self.assertIn(f"[...]\n    x290 = 290\n", said)
            self.assertIn(call, said)
            self.assertNotIn("x150 = 150", said)

    def test_a_big_or_binary_file_is_not_read(self):
        for name, tail in (("big", "#" * pack.BIG_FILE), ("binary", "\0")):
            with self.subTest(name):
                text = self.built({f"{name}.sh": f"{name}_run() {{\n  date\n}}\n{tail}\n"})
                self.assertNotIn(f"{name}_run", section(text, "Changed functions"))


class Search(Repo):
    def test_the_callers_are_searched_for_with_one_pattern(self):
        with mock.patch.object(pack.subprocess, "run", wraps=subprocess.run) as ran:
            self.built(CHANGE)
        (search,) = [call.args[0] for call in ran.call_args_list if call.args[0][:2] == ["git", "grep"] and "-n" in call.args[0] and pack.GREP_DEF not in call.args[0]]
        self.assertIn("-P", search)
        self.assertEqual(1, search.count("-e"))

    def test_a_git_with_no_pcre_builds_the_same_pack(self):
        first, real = self.built(CHANGE), subprocess.run

        def no_pcre(args, **options):
            return subprocess.CompletedProcess(args, 128, b"", b"cannot use Perl-compatible regexes") if "-P" in args else real(args, **options)

        with mock.patch.object(pack.subprocess, "run", no_pcre):
            self.assertEqual(first, self.built(CHANGE))

    def test_a_pattern_too_long_to_run_builds_the_same_pack(self):
        first, real = self.built(CHANGE), subprocess.run

        def too_long(args, **options):
            if "-P" in args:
                raise OSError(7, "Argument list too long")
            return real(args, **options)

        with mock.patch.object(pack.subprocess, "run", too_long):
            self.assertEqual(first, self.built(CHANGE))


class Capped(Repo):
    def test_files_past_the_reading_limit_are_listed(self):
        self.base = self.commit({f"use/u{n}.py": "def use(items):\n    return total(items)\n" for n in range(pack.READ[0] + 5)})
        self.assertIn("files that name one and weren't read for callers: 7 left out", self.built({"app/money.py": CHANGE["app/money.py"]}))

    def test_what_the_cap_cuts_is_listed_and_counts_towards_it(self):
        self.base = self.commit({f"use/u{n}.py": "".join(f"def use_{n}_{m}(items):\n    return total(items)\n\n\n" for m in range(10)) for n in range(30)})
        text = self.built({"app/money.py": CHANGE["app/money.py"]}, cap=12_000)
        self.assertLessEqual(len(text), 12_000)
        self.assertIn("## Cut by the cap", text)
        self.assertRegex(text, r"- callers of `total`: \d{3} left out")

    def test_a_diff_that_fills_the_cap_leaves_room_for_the_rest(self):
        body = "".join(f"    x{n} = {n}\n" for n in range(4000))
        text = self.built({"app/money.py": f"def round_up(value):\n    return int(value) + 1\n\n\ndef total(items):\n{body}    return round_up(sum(items))\n"})
        self.assertLessEqual(len(text), pack.CAP)
        for title, found in (("Callers", "app/bill.py:4 bill"), ("Callees", "app/money.py:1 round_up"), ("Tests that name a changed function", "test_total")):
            self.assertIn(found, section(text, title), title)


if __name__ == "__main__":
    unittest.main()
