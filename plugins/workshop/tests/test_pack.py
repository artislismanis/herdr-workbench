import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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
