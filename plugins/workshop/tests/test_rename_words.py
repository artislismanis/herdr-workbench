import isolation  # noqa: F401
import contextlib
import importlib.util
import io
import os
import random
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "rename_words.py"
spec = importlib.util.spec_from_file_location("rename_words", SCRIPT)
rename_words = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rename_words)

TABLE = """
[names]
ticket = "work_item"
[attrs]
status = { to = "state", except = ["response"] }
[kwargs]
kind = { to = "type", values = ["gate"] }
[strings]
"parked" = "held"
[words]
"implement" = "build"
[files]
"implement" = "build"
[skip]
paths = ["old/"]
"""
# each entry's own line, and beside it a word that stays
BEFORE = {
    "a.py": "ticket = ticket_id\n"
            "run.status = response.status\n"
            'step(kind="gate", other="gate")\nstep(kind="ci")\ndef step(kind="gate"): pass\n'
            'said = ["parked", "parked here"]\n'
            'x = f"{run.status} {{implement}} {ticket}"  # implement\nimplement = 1\n',
    "implement.md": "implement, implemented and implement-1\n",
    "implement-notes.md": "nothing\n",
    "old/notes.md": "implement\n",
}
AFTER = {
    "a.py": "work_item = ticket_id\n"
            "run.state = response.status\n"
            'step(type="gate", other="gate")\nstep(kind="ci")\ndef step(kind="gate"): pass\n'
            'said = ["held", "parked here"]\n'
            'x = f"{run.state} {{build}} {work_item}"  # build\nimplement = 1\n',
    "build.md": "build, implemented and implement-1\n",
    "implement-notes.md": "nothing\n",
    "old/notes.md": "implement\n",
}


class Repo(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.count = 0

    def repo(self, files, track=True):
        self.count += 1
        root = self.temp / str(self.count)
        root.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        self.write(root, files)
        if track:
            subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        return root

    def write(self, root, files):
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(text if isinstance(text, bytes) else text.encode())

    def read(self, root):
        return {str(path.relative_to(root)): path.read_bytes().decode("utf-8", "replace")
                for path in root.rglob("*") if path.is_file() and ".git" not in path.relative_to(root).parts}

    def table(self, text, name="t.toml"):
        (self.temp / name).write_text(text, encoding="utf-8")
        return str(self.temp / name)

    def run_script(self, root, *tables, apply=True):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rename_words.main([str(root), *(tables or [self.table(TABLE)]), *(["--apply"] if apply else [])])
        return code, out.getvalue()


class Swaps(Repo):
    def test_each_type_of_entry_swaps_its_word_and_leaves_the_one_beside_it(self):
        root = self.repo(BEFORE)
        self.assertEqual(self.run_script(root)[0], 0)
        self.assertEqual(self.read(root), AFTER)

    def test_a_keyword_rule_leaves_an_unpacking_and_a_lambda_and_lists_their_lines(self):
        table = self.table('[kwargs]\nstatus = { to = "state", values = ["done"] }\n')
        kept = ('a, status = "done", 1\n'
                'f = lambda a, status="done": status\n'
                'g(key=lambda a, status="done": status)\n')
        calls = 'h(a, status="done")\nh(key=lambda: 1, status="done")\nh(x[1:], {a: 1}, status="done")\n'
        root = self.repo({"a.py": kept + calls})
        out = self.run_script(root, table)[1]
        self.assertEqual(self.read(root), {"a.py": kept + calls.replace("status", "state")})
        self.assertEqual([line for line in out.splitlines() if line.startswith("left")],
                         [f"left as it is: a.py:{n}: `status` in an unpacking or a `lambda`, so edit it by hand" for n in (1, 2, 3)])

    def swapped(self, table, name, text):
        root = self.repo({name: text})
        self.assertEqual(self.run_script(root, self.table(table))[0], 0)
        return self.read(root)

    def test_each_entry_that_goes_by_its_place_swaps_there_alone(self):
        state = '[attrs]\nstatus = { to = "stands" }\n[beside]\ndone = "finished"\n'
        for table, old, new in (
            ('[code]\n\'e["type"] == "held"\' = \'e["type"] == "limit"\'\n', 'e["type"]  == "held"\nx = "held"\n', 'e["type"] == "limit"\nx = "held"\n'),
            (state, 'run.status = "done"\nrun.step = "done"\n', 'run.stands = "finished"\nrun.step = "done"\n'),
            (state + '[calls]\nnames = ["make"]\n', 'make("1", "done", why="done")\nmake(["done"])\nother("done")\n', 'make("1", "finished", why="done")\nmake(["done"])\nother("done")\n'),
            ('[code]\n\'status="done"\' = \'stands="finished"\'\n', 'def f(a, status="done"):\n    return status, a.status\ndef g(status):\n    return status\n', 'def f(a, stands="finished"):\n    return stands, a.status\ndef g(status):\n    return status\n'),
            ('[tests]\nticket = "work_item"\n', 'def test_a_ticket_ends(): pass\nx = "test_a_ticket_ends"\ndef a_ticket(): pass\n', 'def test_a_work_item_ends(): pass\nx = "test_a_work_item_ends"\ndef a_ticket(): pass\n'),
        ):
            with self.subTest(old):
                self.assertEqual(self.swapped(table, "a.py", old), {"a.py": new})

    def test_the_name_of_a_module_is_no_name_of_a_test(self):
        root = self.repo({"test_ticket.py": "", "a.py": 'import test_ticket\nx = "test_ticket"\n'})
        before = self.read(root)
        self.run_script(root, self.table('[tests]\nticket = "work_item"\n'))
        self.assertEqual(self.read(root), before)

    def test_a_prose_word_leaves_code_and_kept_phrases_and_follows_a_link(self):
        table = '[prose]\nticket = "work item"\n[keep]\nphrases = ["first ticket"]\n'
        old = "A ticket, `ticket`, a/ticket, {ticket} and the first ticket. [It](#a-ticket-here)\n"
        self.assertEqual(self.swapped(table, "a.md", old), {"a.md": old.replace("A ticket", "A work item").replace("a-ticket-here", "a-work-item-here")})
        self.assertEqual(self.swapped(table, "a.json", old), {"a.json": old})

    def test_a_word_of_once_swaps_while_the_old_phrase_is_there_and_never_again(self):
        table = self.table('[words]\n"team lead" = "Lead"\n[once]\nwhile = "team lead"\nwords = { "Lead" = "Principal" }\n')
        root = self.repo({"a.md": "The Lead asks a team lead.\n", "b.py": 'who = "Lead"\n'})
        self.run_script(root, table)
        after = {"a.md": "The Principal asks a Lead.\n", "b.py": 'who = "Principal"\n'}
        self.assertEqual({name: (root / name).read_text() for name in after}, after)
        self.run_script(root, table)
        self.assertEqual({name: (root / name).read_text() for name in after}, after)

    def test_a_folder_is_renamed_with_what_it_holds(self):
        self.assertEqual(self.swapped('[folders]\nimplement = "build"\n', "a/implement/implement.md", "x\n"), {"a/build/implement.md": "x\n"})

    def test_a_bracket_in_the_text_of_an_f_string_opens_and_closes_nothing(self):
        table = self.table('[kwargs]\nstatus = { to = "state", values = ["done"] }\n')
        kept = 'x = f"({n}"\na, status = "done", 1\n'
        call = 'h(f"{n})", status="done")\n'
        root = self.repo({"a.py": kept, "b.py": call})
        out = self.run_script(root, table)[1]
        self.assertEqual(self.read(root), {"a.py": kept, "b.py": call.replace("status", "state")})
        self.assertIn("left as it is: a.py:2: `status` in an unpacking", out)

    def test_a_second_apply_changes_nothing(self):
        root = self.repo(BEFORE)
        self.run_script(root)
        first = self.read(root)
        self.assertIn("Changed 0 lines in 0 files, and 0 file names.", self.run_script(root)[1])
        self.assertEqual(self.read(root), first)

    def test_with_no_flag_it_prints_each_change_and_writes_nothing(self):
        root = self.repo(BEFORE)
        out = self.run_script(root, apply=False)[1]
        self.assertIn("a.py:2\n- run.status = response.status\n+ run.state = response.status\n", out)
        self.assertIn("implement.md -> build.md", out)
        self.assertEqual(self.read(root), BEFORE)

    def test_an_untracked_file_the_history_and_its_own_files_stay(self):
        kept = {name: "# implement\n" for name in ("CHANGELOG.md", "docs/decisions/1.md", "scripts/rename_words.py",
                "scripts/rename/t.toml", "scripts/move_state.py", "plugins/workshop/tests/test_rename_words.py", "plugins/workshop/tests/test_move_state.py", "plugins/workshop/evals/free/recorded/gh.json")}
        root = self.repo(kept)
        self.write(root, {"untracked.md": "implement\n"})
        self.run_script(root)
        self.assertEqual(self.read(root), kept | {"untracked.md": "implement\n"})

    def test_a_python_script_with_no_suffix_is_read_as_python_and_keeps_its_mode(self):
        root = self.repo({"gh": "#!/usr/bin/env python3\nimplement = 'implement'\n"})
        (root / "gh").chmod(0o755)
        self.run_script(root)
        self.assertEqual((root / "gh").read_text(), "#!/usr/bin/env python3\nimplement = 'build'\n")
        self.assertTrue(os.access(root / "gh", os.X_OK))

    def test_a_file_it_cant_read_is_named_and_the_others_still_go_through(self):
        broken, latin = 'x = """implement\n', "implement café\n".encode("latin-1")
        root = self.repo({"broken.py": broken, "implement.txt": latin, "ok.md": "implement\n"})
        code, out = self.run_script(root)
        self.assertEqual(code, 0)
        self.assertIn("left as it is: broken.py: ", out)
        self.assertIn("left as it is: implement.txt: ", out)
        self.assertEqual(((root / "broken.py").read_text(), (root / "implement.txt").read_bytes(), (root / "ok.md").read_text()), (broken, latin, "build\n"))

    def test_a_file_where_one_swap_leads_to_another_is_left_and_named(self):
        table = self.table('[words]\n"workstream lead" = "Lead"\n"Lead agent" = "Operator"\n')
        root = self.repo({"a.md": "the workstream lead agent\n"})
        self.assertIn("left as it is: a.md: one swap leads to another", self.run_script(root, table)[1])
        self.assertEqual(self.read(root), {"a.md": "the workstream lead agent\n"})

    def test_a_name_with_a_space_or_another_alphabet_is_read_and_renamed(self):
        table = self.table('[words]\nimplement = "build"\n[files]\n"my implement" = "my build"\n"план" = "plan"\n')
        root = self.repo({"a dir/my implement.md": "implement\n", "план.md": "implement\n"})
        self.run_script(root, table)
        self.assertEqual(self.read(root), {"a dir/my build.md": "build\n", "plan.md": "build\n"})

    def test_a_rename_onto_a_file_that_is_there_names_both_and_writes_nothing(self):
        for track in (True, False):
            files = {"implement.md": "implement\n", "other.md": "implement\n"}
            root = self.repo(files)
            self.write(root, {"build.md": "mine\n"})
            if track:
                subprocess.run(["git", "add", "-A"], cwd=root, check=True)
            code, out = self.run_script(root)
            self.assertEqual(code, 1)
            self.assertIn("implement.md -> build.md: build.md is already there", out)
            self.assertEqual(self.read(root), files | {"build.md": "mine\n"})

    def test_after_a_stop_partway_a_second_apply_ends_as_one_whole_run_does(self):
        files = {"implement.md": "implement\n", "self-review.md": "implement\n", "z.py": "x = 'implement'\n"}
        table = self.table('[words]\nimplement = "build"\n[files]\nimplement = "build"\nself-review = "your-review"\n')
        whole = self.repo(files)
        self.run_script(whole, table)
        real = {"replace": (os, os.replace), "git": (rename_words, rename_words.git)}
        for call, stops in (("replace", range(3)), ("git", range(2, 4))):  # the first two git calls only read
            for stop in stops:
                root, calls = self.repo(files), []

                def cut(*args, call=call, stop=stop):
                    if len(calls) == stop:
                        raise KeyboardInterrupt
                    calls.append(args)
                    return real[call][1](*args)

                with mock.patch.object(real[call][0], call, cut), self.assertRaises(KeyboardInterrupt):
                    self.run_script(root, table)
                self.assertNotEqual(self.read(root), self.read(whole))
                self.run_script(root, table)
                self.assertEqual(self.read(root), self.read(whole), f"stopped at {call} {stop}")


class Tables(Repo):
    def faults(self, *texts):
        return rename_words.load([self.table(text, f"{n}.toml") for n, text in enumerate(texts)])[1]

    def test_two_new_words_for_one_old_word_fail(self):
        self.assertEqual(self.faults('[words]\nticket = "work item"\n', '[words]\nticket = "card"\n'),
                         ["`ticket` has two new words, in 0.toml and 1.toml"])
        self.assertTrue(self.faults('[words]\nticket = "work item"\n', '[words]\nticket = "work-item"\n'))

    def test_the_forms_of_one_new_word_count_as_one(self):
        self.assertEqual(self.faults('[words]\nticket = "work item"\n', '[names]\nticket = "work_item"\n[files]\nticket = "work-item"\n'), [])

    def test_a_new_word_that_is_an_old_word_fails(self):
        for texts in (('[words]\na = "b"\nb = "c"\n',), ('[words]\na = "b"\n', '[files]\nb = "c"\n'),
                      ('[words]\n"Lead tab" = "Principal"\nlead = "the lead"\n',)):
            self.assertIn("holds the old word", "".join(self.faults(*texts)), texts)

    def test_an_unknown_section_or_key_is_refused_by_name_and_nothing_is_written(self):
        root = self.repo({"implement.md": "implement\n"})
        for text, key in (("[word]\na = 'b'\n", "`word`"), ("a = 'b'\n", "`a`"), ("[words]\na = 1\n", "words.a"),
                          ('[attrs]\na = { to = "b", only = [] }\n', "attrs.a"), ('[kwargs]\na = { values = [] }\n', "kwargs.a"),
                          ('[skip]\nfiles = []\n', "skip.files"), ("[words\n", "")):
            code, out = self.run_script(root, self.table(text, "bad.toml"))
            self.assertEqual(code, 1, text)
            self.assertIn("bad.toml: ", out)
            self.assertIn(key, out)
        self.assertEqual(self.read(root), {"implement.md": "implement\n"})

    def test_the_names_of_saved_data_swap_nothing_in_a_checkout(self):
        saved = '[saved.states]\nticket = "held"\nbuild = "implement"\n'
        self.assertEqual(rename_words.load([self.table(TABLE + saved)]), rename_words.load([self.table(TABLE)]))
        self.assertEqual(self.faults("saved = 1\n"), ["0.toml: unknown section `saved`"])

    def test_the_real_tables_swap_each_article_plural_and_capital_of_a_word(self):
        tables = rename_words.load(sorted(rename_words.TABLES.glob("*.toml")))[0]
        for old, new in (("An independent review", "A second AI review"), ("Independent review", "Second AI review"),
                         ("independent reviews", "second AI reviews"), ("Independent reviews", "Second AI reviews"),
                         ("an implement run", "a build run"), ("An implement run", "A build run"),
                         ("the independent reviewer", "the second AI reviewer"), ("an independent reviewer", "a second AI reviewer"),
                         ("A lead agent", "An Operator"),
                         ("an `implement` run", "a `build` run"),
                         ("Your self-review", "Your review"), ("self-reviews", "your-reviews"),
                         ("your self-reviews", "your reviews"), ("workstream leads", "Leads"),
                         ("(#a-floor-for-one-ticket)", "(#a-floor-for-one-work-item)"),
                         ("(tickets.md#work-handed-to-another-ticket)", "(tickets.md#work-handed-to-another-work-item)")):
            self.assertEqual(rename_words.swap(old, False, tables), new)

    def test_the_real_tables_pass(self):
        paths = sorted(rename_words.TABLES.glob("*.toml"))
        self.assertEqual([path.name[:3] for path in paths], ["838", "839", "840", "841", "842", "843"])
        self.assertEqual(rename_words.load(paths)[1], [])


class Rules(Repo):
    """Each rule on inputs made from a fixed seed."""

    WORDS = ["ticket", "a ticket", "work item", "work_item", "work-item", "lead", "Lead tab", "lead agent", "implement", "build"]

    def made(self, seed):
        random_ = random.Random(seed)
        olds = random_.sample(["implement", "parked", "Lead tab", "lead agent"], 3)
        table = "[words]\n" + "".join(f'"{old}" = "{new}"\n' for old, new in zip(olds, ["build", "held", "Lead"]))
        line = lambda: " ".join(random_.choices(olds + ["the", "workstream", "Lead", "agent", "tab", "x-implement"], k=random_.randint(1, 6)))
        files = {f"{name}.md": "".join(line() + "\n" for _ in range(3)) for name in random_.sample(["implement", "parked", "a b", "план"], 3)}
        files["m.py"] = f"x = {line()!r}  # {line()}\n"
        return self.repo(files), self.table(table + '[files]\nimplement = "build"\n')

    def test_a_second_apply_never_changes_anything(self):
        for seed in range(40):
            root, table = self.made(seed)
            self.run_script(root, table)
            once = self.read(root)
            self.run_script(root, table)
            self.assertEqual(self.read(root), once, seed)

    def test_with_no_flag_no_file_ever_changes(self):
        for seed in range(40):
            root, table = self.made(seed)
            before = self.read(root)
            self.run_script(root, table, apply=False)
            self.assertEqual(self.read(root), before, seed)

    def test_tables_pass_only_with_one_new_word_each_and_no_old_word_among_the_new(self):
        random_, seen = random.Random(1217), set()
        form = lambda word: word.replace("_", " ").replace("-", " ")
        holds = lambda new, old: f" {old} " in f" {new} "  # every made-up word is split by spaces alone
        for _ in range(400):
            pairs = [[(random_.choice(self.WORDS), random_.choice(self.WORDS)) for _ in range(random_.randint(1, 2))] for _ in range(2)]
            every = [(section, old, new) for section, table in zip(("words", "files"), pairs) for old, new in dict(table).items()]
            bad = (any(a == b and form(x) != form(y) for _, a, x in every for _, b, y in every)
                   or any(holds(new, old) for _, _, new in every for _, old, _ in every))
            texts = [f"[{section}]\n" + "".join(f'"{old}" = "{new}"\n' for old, new in dict(table).items())
                     for section, table in zip(("words", "files"), pairs)]
            found = rename_words.load([self.table(text, f"{n}.toml") for n, text in enumerate(texts)])[1]
            self.assertEqual(bool(found), bad, texts)
            seen.add(bad)
        self.assertEqual(seen, {True, False})


if __name__ == "__main__":
    unittest.main()
