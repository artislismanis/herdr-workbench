"""`workshop pairs`, which checks both sides of a hand-copied value: features/pairs.md. Real git, with an origin."""

import isolation  # noqa: F401
import json
import os
import random
import re
import sys
import tempfile
import tomllib
import unittest
from contextlib import chdir
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_engine_steps  # noqa: E402
from test_engine_dropping import git  # noqa: E402
from test_features import run as workshop  # noqa: E402
from workshop.engine_proof import PAIRS_CHANGED  # noqa: E402
from workshop.features import pairs  # noqa: E402
from workshop.pipeline import REPO_PAIRS, expand, prompt_text, validate  # noqa: E402
from workshop.review import section  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import refuses_words  # noqa: E402

API, CLIENT = '@app.get("/users")\n', 'fetch("/users")\n'
SIDES = [{"file": "api.py", "pattern": r'@app\.get\("([^"]+)"\)'}, {"file": "client.ts", "pattern": r'fetch\("([^"]+)"\)'}]


def table(name="users route", sides=SIDES):
    """A pair in TOML. JSON strings, numbers and lists read the same there."""
    inline = ", ".join("{ " + ", ".join(f"{key} = {json.dumps(value)}" for key, value in side.items()) + " }" for side in sides)
    return "[[pair]]\n" + (f"name = {json.dumps(name)}\n" if name is not None else "") + f"sides = [{inline}]\n"


class Repo(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        (self.root / "config.toml").write_text("[repos]\n", encoding="utf-8")
        names = {f"GIT_{who}_{what}": "t@x" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
        patch = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.root / "config.toml"), "XDG_STATE_HOME": str(self.root / "state"), "WORKSHOP_REPOS": str(self.root / "repos"), **names})
        patch.start()
        self.addCleanup(patch.stop)
        self.work = self.root / "work"
        git(self.root, "init", "-q", "--bare", "-b", "main", "origin.git")
        git(self.root, "clone", "-q", "-c", "maintenance.autoDetach=false", "origin.git", "work")
        self.write({"api.py": API, "client.ts": CLIENT, ".workshop/pairs.toml": table()})
        self.commit()
        git(self.work, "push", "-q", "origin", "main")
        git(self.work, "remote", "set-head", "origin", "main")
        git(self.work, "checkout", "-q", "-b", "topic")

    def write(self, files):
        for name, text in files.items():
            (self.work / name).parent.mkdir(parents=True, exist_ok=True)
            (self.work / name).write_text(text, encoding="utf-8")

    def own(self, text, repo="work"):
        """Writes the map in the config folder, and returns its path."""
        file = self.root / "repos" / repo / "pairs.toml"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    def commit(self):
        git(self.work, "add", "-A")
        git(self.work, "commit", "-qm", "x", "--allow-empty")

    def pairs(self, *argv):
        with chdir(self.work):
            return workshop("pairs", *argv)

    def passes(self, *argv):
        code, out, err = self.pairs(*argv)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def fails(self, *said, argv=()):
        code, out, err = self.pairs(*argv)
        self.assertEqual(code, 1, out)
        for words in said:
            self.assertIn(words, out + err)
        return out + err


class Changes(Repo):
    def test_a_change_to_one_side_fails_and_names_both_files(self):
        for name, text in {"api.py": API, "client.ts": CLIENT}.items():
            with self.subTest(name):
                self.write({"api.py": API, "client.ts": CLIENT, name: text.replace("users", "people")})
                uncommitted = self.fails("'users route'", "api.py", "client.ts", f"`{name}` went from '/users' to '/people'")
                self.commit()
                self.assertEqual(self.fails(), uncommitted)

    def test_a_change_to_both_or_to_neither_value_passes(self):
        self.write({"api.py": API.replace("users", "people"), "client.ts": CLIENT.replace("users", "people")})
        self.passes()
        self.write({"api.py": "import app\n" + API * 2, "client.ts": CLIENT})
        self.passes()

    def test_a_one_sided_change_that_makes_the_values_equal_passes(self):
        self.write({"api.py": API.replace("users", "people")})
        self.commit()
        git(self.work, "push", "-q", "origin", "topic:main")
        self.write({"client.ts": CLIENT.replace("users", "people")})
        self.passes()

    def test_a_side_with_no_value_at_the_base_passes(self):
        self.write({"new.ts": CLIENT.replace("users", "u"), ".workshop/pairs.toml": table(sides=[SIDES[0], {**SIDES[1], "file": "new.ts"}])})
        self.passes()
        self.write({"api.py": API.replace("users", "people")})
        self.passes()

    def test_every_pair_is_checked(self):
        self.write({"api.py": API.replace("users", "people"), ".workshop/pairs.toml": table("one") + table("two", [SIDES[0], {"file": "gone.ts", "pattern": "x"}]) + table("three")})
        self.fails("Pair 1 'one'", "Pair 2 'two'", "Pair 3 'three'", "3 failed")


class Base(Repo):
    def test_a_change_that_landed_on_the_base_since_is_not_blamed_on_the_branch(self):
        git(self.work, "checkout", "-q", "main")
        self.write({"api.py": API.replace("users", "people")})
        self.commit()
        git(self.work, "push", "-q", "origin", "main")
        git(self.work, "checkout", "-q", "topic")
        self.passes()

    def test_a_stacked_run_is_compared_with_the_layer_below_and_base_overrides_it(self):
        self.write({"api.py": API.replace("users", "people")})
        self.commit()
        git(self.work, "push", "-q", "origin", "topic:below")
        self.fails()
        Store(self.root / "state" / "workshop").save(Run(repo="r", key="1", repo_path=str(self.work), base="below", pipeline={"name": "ticket", "steps": []}, worktree=str(self.work)))
        self.passes()
        self.fails(argv=("--base", "origin/main"))

    def test_a_base_that_cannot_be_found_fails_and_names_the_flag(self):
        self.fails("--base <ref>", "`nowhere`", argv=("--base", "nowhere"))
        git(self.work, "remote", "set-head", "origin", "--delete")
        self.fails("--base <ref>")

    def test_a_wrong_argument_prints_the_usage(self):
        for argv in (("--base",), ("main",), ("--base", "main", "x")):
            self.fails("workshop pairs [--base <ref>]", argv=argv)


class Maps(Repo):
    def test_no_map_and_an_empty_map_pass_and_say_so(self):
        self.write({".workshop/pairs.toml": ""})
        self.assertIn("no map", self.passes())
        (self.work / ".workshop/pairs.toml").unlink()
        self.assertIn("no map", self.passes())

    def test_a_side_that_cannot_be_checked_is_named_with_why(self):
        (self.root / "secret").write_text(API, encoding="utf-8")
        (self.work / "out.py").symlink_to(self.root / "secret")
        (self.work / "loop.py").symlink_to("loop.py")
        self.write({".gitignore": "ignored.py\n", "ignored.py": API, "blank.py": '@app.get("")\n'})
        for file, why in {
            "gone.py": "`gone.py` is missing or isn't a file",
            "loop.py": "`loop.py` is missing or isn't a file",
            "client.ts": "the pattern for `client.ts` finds no value",
            str(self.work / "api.py"): "must be a path from the root of the repo",
            "../secret": "must be a path from the root of the repo",
            "out.py": "`out.py` is a link that leads out of the repo",
            "nul\0.py": "can't be read",
            "ignored.py": "`ignored.py` isn't a file git would commit",
        }.items():
            with self.subTest(file):
                self.write({".workshop/pairs.toml": table(sides=[{**SIDES[0], "file": file}, SIDES[1]])})
                self.assertNotIn("/users", self.fails("Pair 1 'users route'", why))

    def test_a_link_inside_the_repo_is_followed_at_both_ends(self):
        (self.work / "link.py").symlink_to("api.py")
        self.write({".workshop/pairs.toml": table(sides=[{**SIDES[0], "file": "link.py"}, SIDES[1]])})
        self.commit()
        git(self.work, "push", "-q", "origin", "topic:main")
        self.passes()
        self.write({"api.py": API.replace("users", "people")})
        self.fails("`link.py` went from")

    def test_a_side_git_cannot_follow_at_the_base_fails_until_the_map_has_the_real_path(self):
        self.write({"was/a": "x"})
        (self.work / "slash.py").symlink_to("api.py/")
        (self.work / "gap.py").symlink_to("gap/../api.py")
        self.commit()
        git(self.work, "push", "-q", "origin", "topic:main")
        git(self.work, "rm", "-rq", "was")
        (self.work / "gap").mkdir()
        self.write({"was": API, "api.py": API.replace("users", "people")})
        for file in ("slash.py", "gap.py", "was"):
            with self.subTest(file):
                self.write({".workshop/pairs.toml": table(sides=[{**SIDES[0], "file": file}, SIDES[1]])})
                self.fails(f"Pair 1 'users route': `{file}` isn't a plain file at", "put the real path in the map")
        self.write({".workshop/pairs.toml": table()})
        self.fails("`api.py` went from")

    def test_a_bad_map_is_named_with_no_traceback(self):
        for text, said in {
            "[[pair]\n": "isn't valid TOML",
            "x = " + "[" * 5000: "isn't valid TOML",
            '[[pairs]]\nname = "x"\n': "It has: pairs",
            '[pair]\nname = "x"\n': "holds only `[[pair]]` tables",
            "pair = [1]\n": "Pair 1: it needs",
            table(None): "Pair 1: it needs",
            table("n", SIDES[:1]): "Pair 1 'n': it needs",
            table("n", [*SIDES, SIDES[0]]): "Pair 1 'n': it needs",
            table("n", [SIDES[0], {"file": 3, "pattern": "x"}]): "Pair 1 'n': it needs",
            table("n", [SIDES[0], {"file": "client.ts", "pattern": "("}]): "Pair 1 'n': the pattern for `client.ts` isn't a valid",
            table("n", [SIDES[0], {"file": "client.ts", "pattern": "a{99999999999999999999}"}]): "Pair 1 'n': the pattern for `client.ts` isn't a valid",
        }.items():
            with self.subTest(text[:60]):
                self.write({".workshop/pairs.toml": text})
                self.fails(said)


class OwnMap(Repo):
    def setUp(self):
        super().setUp()
        (self.work / REPO_PAIRS).unlink()

    def test_a_map_in_the_config_folder_alone_is_checked_and_named(self):
        own = self.own(table())
        self.assertIn("1 checked", self.passes())
        self.write({"api.py": API.replace("users", "people")})
        said = self.fails(f"`{own}`: Pair 1 'users route': `api.py` went from", f"fix or delete it in `{own}`.")
        self.assertNotIn(REPO_PAIRS, said)

    def test_a_worktree_reads_the_map_filed_under_the_main_checkout(self):
        own = self.own(table())
        self.own("[[pair]\n", "elsewhere")
        git(self.work, "worktree", "add", "-q", "-b", "other", "../elsewhere", "origin/main")
        self.work = self.root / "elsewhere"
        (self.work / REPO_PAIRS).unlink()
        self.passes()
        self.write({"api.py": API.replace("users", "people")})
        self.fails(f"`{own}`: Pair 1")

    def test_a_checkout_with_its_git_folder_elsewhere_goes_by_its_own_name(self):
        git(self.root, "clone", "-q", "--separate-git-dir", "apart", "origin.git", "split")
        self.work = self.root / "split"
        own = self.own("[[pair]\n", "split")
        self.fails(f"`{own}` isn't valid TOML")

    def test_a_worktree_of_a_bare_repo_goes_by_the_name_of_the_git_folder(self):
        git(self.root / "origin.git", "worktree", "add", "-q", "../tree", "main")
        self.work = self.root / "tree"
        own = self.own("[[pair]\n", "origin.git")
        self.fails(f"`{own}` isn't valid TOML")

    def test_pairs_from_both_maps_are_checked_and_each_names_its_own(self):
        own = self.own(table("mine"))
        self.write({REPO_PAIRS: table("shared"), "api.py": API.replace("users", "people")})
        self.fails(f"`{REPO_PAIRS}`: Pair 1 'shared'", f"`{own}`: Pair 1 'mine'", "2 checked", "2 failed", f"in `{REPO_PAIRS}` or `{own}`.")

    def test_a_pair_with_the_same_name_comes_from_the_config_folder_alone(self):
        self.own(table())
        self.write({REPO_PAIRS: table(sides=SIDES[:1]) + table("other") + table()})
        self.assertIn("2 checked", self.passes())
        self.write({"api.py": API.replace("users", "people")})
        self.assertNotIn(f"`{REPO_PAIRS}`: Pair 1", self.fails(f"`{REPO_PAIRS}`: Pair 2 'other'", "2 failed"))

    def test_a_name_that_is_no_string_is_reported_from_either_map(self):
        for name in ("['x']", "{ a = 1 }", "1"):
            with self.subTest(name):
                bad = f"[[pair]]\nname = {name}\n"
                own = self.own(bad)
                self.write({REPO_PAIRS: bad})
                self.fails(f"`{REPO_PAIRS}`: Pair 1: it needs", f"`{own}`: Pair 1: it needs", "2 failed")

    def test_a_bad_map_in_either_place_fails_and_gives_its_path(self):
        for text, said in {"[[pair]\n": "isn't valid TOML", "x = 1\n": "holds only `[[pair]]` tables"}.items():
            with self.subTest(text):
                own = self.own(text)
                self.write({REPO_PAIRS: table()})
                self.fails(f"`{own}` {said}")
                self.own(table())
                self.write({REPO_PAIRS: text})
                self.fails(f"`{REPO_PAIRS}` {said}")

    def test_a_map_in_the_config_folder_can_be_a_link_but_not_to_nothing(self):
        own = self.own(table())
        own.rename(self.root / "dotfile.toml")
        own.symlink_to(self.root / "dotfile.toml")
        self.assertIn("1 checked", self.passes())
        (self.root / "dotfile.toml").unlink()
        self.fails(f"`{own}` can't be read")
        own.unlink()
        own.parent.rmdir()
        own.parent.symlink_to(self.root / "gone")
        self.fails(f"`{own}` can't be read")

    def test_a_folder_in_place_of_the_map_fails(self):
        own = self.own("")
        own.unlink()
        own.mkdir()
        self.fails(f"`{own}` can't be read")

    def test_no_map_in_either_place_passes_and_gives_both_paths(self):
        said = self.passes()
        self.assertIn(f"no map of pairs in `{REPO_PAIRS}` or `{self.root / 'repos/work/pairs.toml'}`", said)


class Always(Repo):
    BROKEN = ({"file": "gone"}, {"file": "/etc/hostname"}, {"file": "../config.toml"}, {"file": "out"}, {"file": "ignored"}, {"pattern": "("}, {"pattern": "nothing"}, {"pattern": ""}, {"file": None}, {"pattern": 1})

    def generated(self, seed):
        """A map with files at the base and edits on them, and the pairs that can't be checked."""
        pick = random.Random(seed)
        git(self.work, "checkout", "-qf", "-B", "topic", "origin/main")
        git(self.work, "clean", "-qfdx")
        (self.work / "out").symlink_to(self.root / "config.toml")
        files = [f"f{n}" for n in range(4)]
        self.write({".gitignore": "ignored\n", "ignored": "v0 = 1\n", **{file: "".join(f"v{n} = {pick.randrange(3)}\n" for n in range(3)) for file in files}})
        self.commit()
        git(self.work, "update-ref", "refs/remotes/origin/gen", "HEAD")
        for file in pick.sample(files, pick.randrange(4)):
            self.write({file: "".join(f"v{n} = {pick.randrange(3)}\n" for n in range(3))})
        if pick.random() < 0.5:
            self.commit()
        text, unchecked = "", []
        for number in range(1, pick.randrange(1, 5) + 1):
            sides = [{"file": pick.choice(files), "pattern": f"^v{pick.randrange(3)} = (.*)$"} for _ in range(2)]
            if pick.random() < 0.3:
                pick.choice(sides).update(pick.choice(self.BROKEN))
                unchecked.append(number)
            text += table(f"p{number}", [{key: value for key, value in side.items() if value is not None} for side in sides])
        self.write({".workshop/pairs.toml": text})
        return unchecked

    def generated_in_two(self, seed):
        """The generated map split over both places, some names in both. Returns each pair that can't be checked, with its map."""
        unchecked, pick = self.generated(seed), random.Random(seed)
        file = self.work / REPO_PAIRS
        tables = ["[[pair]]" + part for part in file.read_text(encoding="utf-8").split("[[pair]]")[1:]]
        places = [pick.choice(("repo", "own", "both")) for _ in tables]
        shared = [number for number, place in enumerate(places, 1) if place != "own"]
        mine = [number for number, place in enumerate(places, 1) if place != "repo"]
        self.write({REPO_PAIRS: "".join(tables[n - 1] if places[n - 1] == "repo" else table(f"p{n}", SIDES[:1]) for n in shared)})
        own = self.own("".join(tables[n - 1] for n in mine))
        return [(own, mine.index(n) + 1, n) if n in mine else (REPO_PAIRS, shared.index(n) + 1, n) for n in unchecked]

    def test_exit_0_never_comes_with_a_pair_from_either_map_that_could_not_be_checked(self):
        seen = set()
        for seed in range(200, 260):
            with self.subTest(seed):
                unchecked = self.generated_in_two(seed)
                code, out, _ = self.pairs("--base", "origin/gen")
                self.assertTrue(code == 1 or not unchecked, out)
                for source, number, name in unchecked:
                    self.assertIn(f"`{source}`: Pair {number} 'p{name}': ", out)
                    seen.add(source == REPO_PAIRS)
                self.assertNotIn(pairs.SHAPE, out if not unchecked else "")
                seen.add(code)
        self.assertEqual(seen, {0, 1, True, False})

    def test_a_second_run_with_two_maps_says_the_same_and_changes_no_file(self):
        def held():
            return {path: path.read_bytes() for top in (self.work, self.root / "repos") for path in top.rglob("*") if path.is_file()}

        for seed in range(300, 320):
            with self.subTest(seed):
                self.generated_in_two(seed)
                before, first = held(), self.pairs("--base", "origin/gen")
                self.assertEqual((self.pairs("--base", "origin/gen"), held()), (first, before))

    def old_code(self):
        """The exit code of the command as it was with one map, on the helpers that stayed the same."""
        if not os.path.lexists(self.work / REPO_PAIRS):
            return 0
        try:
            found = tomllib.loads(pairs._read(self.work, REPO_PAIRS)[1])
        except (ValueError, RecursionError, ToolError):
            return 1
        if set(found) - {"pair"} or not isinstance(found.get("pair", []), list):
            return 1
        fork = git(self.work, "merge-base", "origin/gen", "HEAD").strip()
        return int(any([pairs._faults(self.work, fork, pair) for pair in found.get("pair", [])]))

    def test_with_no_map_in_the_config_folder_it_passes_and_fails_as_the_old_code_did(self):
        codes = set()
        for seed in range(400, 440):
            with self.subTest(seed):
                self.generated(seed)
                file, spoil = self.work / REPO_PAIRS, seed % 8
                if spoil == 0:
                    file.unlink()
                elif spoil < 4:
                    file.write_text(("", "[[pair]\n", "x = 1\n")[spoil - 1], encoding="utf-8")
                old = self.old_code()
                self.assertEqual(self.pairs("--base", "origin/gen")[0], old)
                codes.add((min(spoil, 4), old))
        self.assertEqual(codes, {(0, 0), (1, 0), (2, 1), (3, 1), (4, 0), (4, 1)})

    def test_exit_0_never_comes_with_a_pair_that_could_not_be_checked(self):
        codes = set()
        for seed in range(60):
            with self.subTest(seed):
                unchecked = self.generated(seed)
                code, out, _ = self.pairs("--base", "origin/gen")
                self.assertTrue(code == 1 or not unchecked, out)
                for number in unchecked:
                    self.assertIn(f"Pair {number} 'p{number}'", out)
                codes.add((code, bool(unchecked)))
        self.assertEqual(codes, {(0, False), (1, False), (1, True)})

    def test_a_second_run_says_the_same_and_changes_no_file(self):
        def held():
            return {path: path.read_bytes() for path in self.work.rglob("*") if path.is_file()}

        for seed in range(100, 130):
            with self.subTest(seed):
                self.generated(seed)
                before, first = held(), self.pairs("--base", "origin/gen")
                self.assertEqual((self.pairs("--base", "origin/gen"), held()), (first, before))


class Review(test_engine_steps.Standards):
    locals().update(dict.fromkeys(name for name in dir(test_engine_steps.Standards) if name.startswith("test_")))  # its tests run in their own file

    def needs_you(self, *edited):
        self.tools.edited_files = list(edited)
        run = self.reviewed(self.to_verify())
        self.assertEqual(run.stands, "finished")
        return "\n".join(section((self.kept() / "ai-review.md").read_text(encoding="utf-8"), "needs you"))

    def test_a_change_that_leaves_the_map_alone_is_not(self):
        self.assertNotIn("pairs.toml", self.needs_you("api.py"))

    def test_a_change_to_the_map_is_said_under_needs_you_after_the_line_on_the_standards(self):
        self.assertIn("- This PR changes `.workshop/standards.md`, and was judged by the base branch's copy. Check that change yourself.\n" + PAIRS_CHANGED, self.needs_you(".workshop/pairs.toml", ".workshop/standards.md"))


class Told(Repo):
    def test_a_run_agent_may_run_it(self):
        self.assertFalse(refuses_words(["pairs", "--base", "main"], ()))

    def test_the_learn_sweep_is_told_of_the_map(self):
        self.assertRegex(prompt_text("sweep-learn.md"), "- `qa`: .*`workshop pairs`.*`.workshop/pairs.toml`")

    def test_the_examples_on_the_page_work(self):
        blocks = re.findall(r"```toml\n(.*?)```", Path(pairs.__file__).with_suffix(".md").read_text(encoding="utf-8"), re.S)
        self.write({".workshop/pairs.toml": next(block for block in blocks if "[[pair]]" in block)})
        self.passes()
        self.write({"client.ts": CLIENT.replace("users", "people")})
        self.fails("'users route'")
        steps = next(tomllib.loads(block) for block in blocks if "[step.pairs]" in block)
        self.assertEqual(next(step for step in validate(expand(steps, "ticket"))["steps"] if step["id"] == "pairs")["kind"], "command")
