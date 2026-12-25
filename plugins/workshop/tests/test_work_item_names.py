"""The code of the engine and the board says "work item" for the unit of work, and behaves as it did when it said "brief" and "ticket"."""

import isolation  # noqa: F401
import ast
import json
import random
import re
import sys
import tempfile
import unittest
from dataclasses import asdict, fields
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from workshop import workstreams  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.boardview import WORK_ITEM_LINES, plain, work_item_context, wrapped  # noqa: E402
from workshop.store import FORMAT, SIZING, Run, Store, write_json  # noqa: E402
from board_fakes import run  # noqa: E402

CODE = PLUGIN / "workshop"
FILES = [*(CODE / f"{name}.py" for name in ("board", "boardview", "card", "stopcards", "store", "engine")), *sorted(CODE.glob("engine_*.py"))]
OLD = re.compile("brief|ticket", re.IGNORECASE)
# The card of a decision, the handover and the verb.
OTHER_MEANINGS = {"BRIEF", "BRIEF_ROWS", "BRIEF_LINE", "briefing", "_brief_lead"}
CARD_PARAMETERS = {("ask_again", "brief")}  # the function and its name for the card
# Saved names and config values, which stay until each has a move of its own.
SAVED = {("board.py", "ticket"), ("engine.py", "ticket"), ("engine_premise.py", "ticket"), ("engine_reviews.py", "ticket"), ("engine_steps.py", "ticket")}
ROUNDS = 200


def names(tree, function=""):
    """Each name the code gives or uses, with the function it's in."""
    for node in ast.iter_child_nodes(tree):
        for part in ("name", "id", "attr", "arg", "asname"):
            if isinstance(found := getattr(node, part, None), str):
                yield function, found
        yield from names(node, node.name if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else function)


class Names(unittest.TestCase):
    def test_no_name_says_brief_or_ticket_for_the_unit_of_work(self):
        self.assertGreater(len(FILES), 10)
        for path in FILES:
            with self.subTest(file=path.name):
                found = {(function, name) for function, name in names(ast.parse(path.read_text(encoding="utf-8"))) if OLD.search(name) and name not in OTHER_MEANINGS}
                self.assertEqual(found - CARD_PARAMETERS, set())

    def test_only_saved_names_and_config_values_are_the_old_words(self):
        found = {
            (path.name, node.value)
            for path in [*FILES, CODE / "boardlog.py"]
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.fullmatch("#?(brief|ticket)s?", node.value)
        }
        self.assertEqual(found, SAVED)


def old_title(store, run):
    brief = store.folder(run) / "work-item.md"
    if not brief.exists():
        return ""
    first = brief.read_text(encoding="utf-8").partition("\n")[0]
    return first.removeprefix("# ").removeprefix(f"{run.key}: ")


def old_brief(store, run):
    path = store.files(run) / "work-item.md"
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def old_context(brief, width):
    parts = [part.text for line in brief.partition("\n")[2].splitlines() if line.strip() for part in wrapped(line, width - 4)]
    if not parts:
        return []
    more = [plain("  └ more in work-item.md", "dim")] if len(parts) > WORK_ITEM_LINES else []
    return [plain("  The work item", "dim"), *(plain(f"  │ {text}", "dim") for text in parts[:WORK_ITEM_LINES]), *more, plain()]


def old_for_brief(store, repo, key, body, upstream):
    name, record = workstreams.find(store, f"{repo}/{key}")
    if not name:
        return "", upstream
    added = ""
    design = record.get("design", "").strip()
    original = name.removeprefix(f"{repo}--")
    if design and key != original:
        members = {t.get("ticket") for t in record.get("tickets", [])}
        upstream = [(blocker, rest) for blocker, text in upstream if (rest := text.replace(design, "").strip() if f"{repo}/{blocker}" in members else text)]
        if design not in body:
            added = f"\n## The design this work item comes from\n\nThis work item builds one part of the design of {original}, as signed off.\n\n{design}\n"
    if entries := [e for e in record.get("log", []) if e.get("ticket") == f"{repo}/{key}"]:
        added += "\n## Changes since the design\n\n" + "".join(f"- {e.get('kind', '')}: {e.get('text', '')}" + (f" ({e['pr']})" if e.get("pr") else "") + "\n" for e in entries)
    lower = workstreams.below(record, f"{repo}/{key}")
    if entries := [e for e in record.get("log", []) if e.get("ticket") in lower and e.get("kind") == "interface"]:
        added += "\n## Changes below it\n\nA part this work item builds on changed what this work item may rely on.\n\n" + "".join(f"- {e['ticket']}, interface: {e.get('text', '')}" + (f" ({e['pr']})" if e.get("pr") else "") + "\n" for e in entries)
    return added, upstream


class Generated(unittest.TestCase):
    """Each rule on many inputs, from a fixed seed."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.random = random.Random(1298)

    def board(self):
        return Board(mock.Mock(store=self.store), {"repos": {}}, lambda: 0.0)

    def text(self, lines=12):
        words = ("# ", "1: ", "Title", "é", "│", " ", "word " * 30, "- item", "`code`", "## Head", "")
        return "\n".join("".join(self.random.choices(words, k=self.random.randint(0, 4))) for _ in range(self.random.randint(0, lines)))

    def test_the_board_reads_and_draws_the_work_item_as_the_old_code_did(self):
        found, board = run(), self.board()
        path = self.store.files(found) / "work-item.md"
        for _ in range(ROUNDS):
            path.unlink(missing_ok=True)
            if self.random.random() > 0.1:
                path.write_text(self.text(), encoding="utf-8")
            board.titles.clear()  # two files written in one tick of the clock can look the same
            text, width = old_brief(self.store, found), self.random.randint(20, 160)
            self.assertEqual((board.title(found), board.work_item_text(found)), (old_title(self.store, found), text))
            self.assertEqual(work_item_context(text, width), old_context(text, width))

    def test_a_run_with_no_work_item_file_has_no_title_and_no_text(self):
        board = self.board()
        self.assertEqual((board.title(run()), board.work_item_text(run()), work_item_context("", 80)), ("", "", []))

    def test_a_workstream_adds_what_the_old_code_added(self):
        keys, added = ("7", "8", "9", "10"), 0
        (self.store.root / workstreams.FOLDER / "r--7").mkdir(parents=True)
        for _ in range(ROUNDS):
            design = self.random.choice(("", "The design.", "Two\nlines."))
            listed = self.random.sample(keys, self.random.randint(1, 4))
            entries = [{"ticket": f"r/{self.random.choice(keys)}", "kind": self.random.choice(workstreams.KINDS), "text": self.random.choice(("Renamed.", "Moved.")), "pr": self.random.choice(("", "https://example.test/pr/1"))} for _ in range(self.random.randint(0, 5))]
            chain = [{"ticket": f"r/{key}", "after": f"r/{self.random.choice(keys)}" if self.random.random() > 0.3 else ""} for key in listed]
            self.store.write(f"{workstreams.FOLDER}/r--7/record.json", {"design": design, "tickets": chain, "log": entries})
            upstream = [(key, f"{self.random.choice(('Step one.', ''))}\n{design}") for key in self.random.sample(keys, 2)]
            given = (self.store, "r", self.random.choice(keys), self.random.choice(("Body", f"Body\n{design}")), upstream)
            new = workstreams.for_work_item(*given)
            self.assertEqual(new, old_for_brief(*given))
            added += bool(new[0])
        self.assertGreater(added, ROUNDS // 4)

    def value(self, kind):
        some = {str: lambda: self.random.choice(("", "a", "é", "r/7")), bool: lambda: self.random.random() > 0.5, int: lambda: self.random.randint(0, 9), float: lambda: self.random.randint(0, 99) / 4}
        return some[kind]()

    def test_a_saved_run_loads_and_saves_the_same_names_and_values(self):
        settled = {"repo", "key", "state", "held_as", "reason_code", "code_before_hold", "landed", "outcome", "outcome_text", "folder"}  # a save works some of these out again
        plain_fields = [f for f in fields(Run) if f.type in (str, bool, int, float) and f.name not in settled]
        self.assertIn("work_item_changed", {f.name for f in plain_fields})
        path = self.store.path("r", "1")
        for _ in range(ROUNDS):
            saved = {"format": FORMAT} | asdict(run()) | {f.name: self.value(f.type) for f in plain_fields}
            write_json(path, saved)
            self.store.save(self.store.load("r", "1"))
            again = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(set(again), set(saved))
            self.assertEqual({f.name: again[f.name] for f in plain_fields}, {f.name: saved[f.name] for f in plain_fields})

    def test_a_saved_size_starts_or_asks_about_its_work_item_and_stays_as_it_was(self):
        for _ in range(ROUNDS):
            ref, ask = f"r/{self.random.randint(1, 99)}", self.random.random() > 0.5
            entry = {"ticket": ref, "size": self.random.choice(("", "S", "M", "L")), "why": "Why.", "label": self.random.random() > 0.5, "ask": ask}
            self.store.write(SIZING, {ref: entry})
            before, board = (self.store.root / SIZING).read_bytes(), self.board()
            with mock.patch.object(board, "send") as send:
                board.ask_size(ref)
            self.assertEqual([call.args for call in send.call_args_list], [] if ask else [("prepare", ref)])
            self.assertEqual(board.asking and board.asking.key, ref if ask else None)
            self.store.write(SIZING, self.store.read(SIZING))
            self.assertEqual((self.store.root / SIZING).read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
