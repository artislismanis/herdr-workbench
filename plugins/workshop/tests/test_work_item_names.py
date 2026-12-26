"""The code says "work item" for the unit of work, and behaves as it did when it said "brief" and "ticket"."""

import isolation  # noqa: F401
import ast
import contextlib
import io
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import asdict, fields
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
sys.path.insert(0, str(PLUGIN / "evals"))

import escaped  # noqa: E402
from workshop import hidden, lead, scoring, workstreams  # noqa: E402
from workshop.board import Board  # noqa: E402
from workshop.boardview import WORK_ITEM_LINES, plain, work_item_context, wrapped  # noqa: E402
from workshop.features import hidden_check, protected_edit  # noqa: E402
from workshop.pipeline import contract_text  # noqa: E402
from workshop.store import FORMAT, SIZING, Run, Store, write_json  # noqa: E402
from board_fakes import as_saved, run  # noqa: E402

CODE = PLUGIN / "workshop"
MODULES = ("board", "boardview", "card", "stopcards", "store", "engine", "sources", "tools", "lead", "learn", "merging", "tick", "where", "scoring", "hidden", "features/hidden_check", "features/protected_edit")
FILES = [*(CODE / f"{name}.py" for name in MODULES), *sorted(CODE.glob("engine_*.py")), PLUGIN / "evals" / "escaped.py"]
OLD = re.compile("brief|ticket", re.IGNORECASE)
# The card of a decision, the handover, the verb and the text a chat is given.
OTHER_MEANINGS = {"BRIEF", "BRIEF_ROWS", "BRIEF_LINE", "briefing", "_brief_lead", "lead_brief"}
# A function and its name for a card or for the text of a chat.
OTHER_ARGUMENTS = {("ask_again", "brief"), ("merge_listed", "brief"), ("open_workstream_lead", "brief"), ("_lead_tab", "brief")}
# Saved names, config values, tags on spend and the pipeline, which stay until each has a move of its own.
SAVED = {(name, "ticket") for name in ("board.py", "engine.py", "engine_premise.py", "engine_reviews.py", "engine_steps.py", "lead.py", "scoring.py", "tick.py", "hidden_check.py", "escaped.py")} | {("protected_edit.py", "tickets"), ("reconcile.py", "ticket")}
RECORDS = [CODE / f"{name}.py" for name in ("workstreams", "reconcile", "workstream_lead", "features/lead_wait")]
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
                self.assertEqual(found - OTHER_ARGUMENTS, set())

    def test_only_saved_names_and_config_values_are_the_old_words(self):
        found = {
            (path.name, node.value)
            for path in [*FILES, *RECORDS, CODE / "boardlog.py"]
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.fullmatch("#?(brief|ticket)s?", node.value)
        }
        self.assertEqual(found, SAVED)

    def test_no_test_file_is_named_with_an_old_word(self):
        self.assertEqual([path.name for path in (PLUGIN / "tests").rglob("*") if "__pycache__" not in path.parts and OLD.search(path.name)], [])

    def test_each_task_case_builds_with_its_own_work_item(self):
        evals = PLUGIN / "evals" / "tasks"
        cases = {name: evals / name / "work-item.md" for name in ("clear", "vague", "saved-file")}
        cases |= {name: evals / "fixture" / "prepare.md" for name in ("interview-work-item", "interview-work-item-requirements")}
        for name, source in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as work:
                subprocess.run(["bash", str(evals / "fixture" / "build.sh"), name], cwd=work, check=True, capture_output=True)
                self.assertEqual((Path(work) / "run" / "work-item.md").read_bytes(), source.read_bytes())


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


def old_records(store):
    """Each record as its file holds it, so these copies read the old names whatever the table says."""
    return {path.parent.name: json.loads(path.read_text(encoding="utf-8")) for path in sorted((store.root / workstreams.FOLDER).glob("*/record.json"))}


def old_find(store, ref):
    own = ref.replace("/", "--")
    records = old_records(store)
    for name in sorted(records, key=lambda name: (name != own, name)):
        if any(t.get("ticket") == ref for t in records[name].get("tickets", [])):
            return name, records[name]
    return "", {}


def old_after(store):
    found = {}
    for record in old_records(store).values():
        for one in record.get("tickets", []):
            if one.get("after") and one.get("ticket"):
                found.setdefault(one["after"], []).append(one["ticket"])
    return found


def old_planned(store, repo, key):
    return next((t["owns"] for t in old_find(store, f"{repo}/{key}")[1].get("tickets", []) if t.get("ticket") == f"{repo}/{key}" and t.get("owns")), None)


def old_below(record, ref):
    after = {t.get("ticket"): t.get("after", "") for t in record.get("tickets", [])}
    found = []
    while (ref := after.get(ref, "")) and ref not in found:
        found.append(ref)
    return found


def old_for_brief(store, repo, key, body, upstream):
    name, record = old_find(store, f"{repo}/{key}")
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
    lower = old_below(record, f"{repo}/{key}")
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
            write_json(self.store.root / workstreams.FOLDER / "r--7" / "record.json", {"design": design, "tickets": chain, "log": entries})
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
        on_disk = as_saved({f.name: f for f in plain_fields})
        path = self.store.path("r", "1")
        for _ in range(ROUNDS):
            saved = {"format": FORMAT} | as_saved(asdict(run()) | {f.name: self.value(f.type) for f in plain_fields})
            write_json(path, saved)
            self.store.save(self.store.load("r", "1"))
            again = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(set(again), set(saved))
            self.assertEqual({name: again[name] for name in on_disk}, {name: saved[name] for name in on_disk})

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


def old_public_text(tasks, brief=""):
    return "\n".join([tasks, brief, *hidden.done_lines(tasks)])


def old_judge(engine, run, step, failed):
    tests = engine._hidden_tests(run)
    due = {tests[at]["line"]: at for at in failed if engine._line_text(run, tests[at]["line"]) in run.hidden_failed_before}
    answers = hidden_check._check(engine, run, step, due) if due else {}
    folder = engine.store.files(run) / hidden.FOLDER
    problems, wrong = [], {}
    for at, problem in failed.items():
        number = tests[at]["line"]
        answer, reason = answers.get(number, ("", ""))
        if answer in hidden_check.WRONG:
            wrong[number] = (answer, reason)
            continue
        if answer == "code":
            tasks, brief = (path.read_text(encoding="utf-8", errors="replace") if (path := engine.store.files(run) / name).exists() else "" for name in ("tasks.md", "work-item.md"))
            if not hidden.quotes(folder, reason, run.hidden_entries, old_public_text(tasks, brief)):
                problem = f"{problem} The fault is in the code: {reason}"
        problems.append(problem)
    return problems, wrong


def old_printed(engine, run, text, width):
    brief = engine.store.files(run) / "work-item.md"
    title = brief.read_text(encoding="utf-8", errors="replace").partition("\n")[0].removeprefix("# ").removeprefix(f"{run.key}: ") if brief.exists() else ""
    lines = text.removesuffix("\n").split("\n")
    wide = len(str(len(lines)))
    head = [f"{run.repo}/{run.key}  {title}".rstrip(), *protected_edit.edit_card(run, listed=text != protected_edit.CHANGED)]
    rows = [row for line in head for row in protected_edit._rows(protected_edit.visible(line).replace("\n", " ").replace("\t", protected_edit.TAB), " " * (wide + 3), " " * (wide + 1) + "> ", width)]
    return [*rows, "", *(row for n, line in enumerate(lines, 1) for row in protected_edit._rows(line.replace("\t", protected_edit.TAB), f"{n:>{wide}} | ", " " * (wide + 3), width))]


class Renamed(unittest.TestCase):
    """Each function with a new name, on many inputs from a fixed seed."""

    CODE_LINE = "assert login('sam').refused_until_reset"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root)
        self.random = random.Random(1302)
        self.engine = mock.Mock(store=self.store, clock=lambda: 0.0)

    def text(self):
        words = ("# 1: Title", "{work_item}", "{", "}", '"', "'", "é", "\n", "\t", " ", "- word", self.CODE_LINE, "## Done when\n\n- It stays locked.\n")
        return "".join(self.random.choices(words, k=self.random.randint(0, 12)))

    def put(self, path, text):
        """The file holding this text, or no file where the text is None."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        if text is not None:
            path.write_text(text, encoding="utf-8")

    def maybe(self):
        return self.text() if self.random.random() > 0.2 else None

    def hidden_test(self, folder):
        self.put(folder / "tree" / "tests" / "t.py", f"{self.CODE_LINE}\n")
        return {"line": 1, "files": ["tests/t.py"], "test": "tests/t.py::test_locks"}

    def test_the_text_the_builder_reads_and_its_faults_are_as_before(self):
        folder, quoted = self.root / "hidden-tests", 0
        entry = self.hidden_test(folder)
        for _ in range(ROUNDS):
            tasks, report, work_item = self.text(), self.text(), self.text()
            extra = self.random.sample([{"line": 2, "reason": "None fits."}, {"line": 0}, {"line": 3, "files": [], "test": ""}], self.random.randint(0, 3))
            self.put(folder / "manifest.json", json.dumps({"lines": [entry, *extra]}))
            self.assertEqual(hidden.public_text(tasks, work_item), old_public_text(tasks, work_item))
            said = any(code in report for code in hidden.code_lines(folder / "tree" / "tests" / "t.py", old_public_text(tasks, work_item)))
            expected = hidden.problems(folder, tasks, "") + (["The report holds a line of `tree/tests/t.py`. The builder reads it, so take all test code out of it."] if said else [])
            self.assertEqual(hidden.problems(folder, tasks, report, work_item), expected)
            quoted += said
        self.assertTrue(0 < quoted < ROUNDS)

    def test_a_proof_is_judged_as_before(self):
        found, sent = run(hidden_failed_before=["line 1"]), 0
        files = self.store.files(found)
        entry = self.hidden_test(files / hidden.FOLDER)
        self.engine._hidden_tests.return_value = [entry, {"line": 2}]
        self.engine._line_text = lambda run, number: f"line {number}"
        for _ in range(ROUNDS):
            found.hidden_entries = [entry]
            self.put(files / "tasks.md", self.maybe())
            self.put(files / "work-item.md", self.maybe())
            said = {number: (self.random.choice(hidden_check.ANSWERS), self.random.choice(("no lock", self.CODE_LINE))) for number in (1, 2)}
            failed = {at: f"Failed {at}." for at in self.random.sample((0, 1), self.random.randint(1, 2))}
            with mock.patch.object(hidden_check, "_check", return_value=said):
                new = hidden_check.judge(self.engine, found, {"id": "proof"}, failed)
                self.assertEqual(new, old_judge(self.engine, found, {"id": "proof"}, failed))
            sent += any("The fault is in the code" in problem for problem in new[0])
        self.assertTrue(0 < sent < ROUNDS)

    def test_an_edit_is_printed_as_before(self):
        found = run(reason="Change the settings?")
        for _ in range(ROUNDS):
            self.put(self.store.files(found) / "work-item.md", self.maybe())
            text, width = self.random.choice((self.text(), protected_edit.CHANGED)), self.random.randint(40, 160)
            self.assertEqual(protected_edit.printed(self.engine, found, text, width), old_printed(self.engine, found, text, width))

    def test_the_operator_is_asked_in_the_same_words(self):
        found = run()
        self.assertIn("{work_item}", lead.ASK)
        for name, value in (("set_aside", False), ("spent_today", 0.0), ("workflow_files", []), ("repo_guidance", "")):
            self.fake(lead, name, return_value=value)
        self.fake(lead.learn, "standing", return_value="")
        self.engine.tools.claude.return_value = {"result": "{}"}
        for _ in range(ROUNDS):
            asked, work_item = f"Ask: {self.text()}", self.maybe()
            self.put(self.store.files(found) / "work-item.md", work_item)
            with mock.patch.object(lead, "question", return_value=asked):
                lead.consult(self.engine, found, {})
            old = lead.ASK.replace("{work_item}", "{brief}").format(question=asked, workflow="none", decisions="None yet.", guidance="None.", brief=lead.read(self.store.files(found) / "work-item.md"))
            self.assertEqual(self.engine.tools.claude.call_args.args[0], old)

    def test_a_look_for_decisions_calls_each_answer_by_its_work_item(self):
        self.engine.tools.claude.return_value = {"result": '{"proposals": []}'}
        for _ in range(ROUNDS):
            log = [{"id": n, "repo": "r", "key": str(n), "at": "2026-10-31T12:30:00Z", "act": "answer", "question": self.text(), "answer": self.text(), "by": lead.BY_PERSON} for n in range(1, self.random.randint(2, 4))]
            with mock.patch.object(lead.answers, "not_principals", return_value=log), mock.patch.object(lead, "spent_today", return_value=0.0):
                lead.consult_proposals(self.engine, {})
            shown = [{"id": e["id"], "repo": e["repo"], "work_item": e["key"], "date": "2026-10-31", "act": e["act"], "question": e["question"], "answer": e["answer"]} for e in log]
            prompt = self.engine.tools.claude.call_args.args[0]
            self.assertEqual(prompt, lead.PROPOSE.format(opening="what a person answered the team's runs", answers=json.dumps(shown, indent=1), known="None."))
            self.assertNotIn('"ticket":', prompt)

    def test_a_delivery_is_graded_in_the_same_words(self):
        found = run()
        self.store.save(found)
        rubric = self.root / "rubric.md"
        rubric.write_text("Be {good}.", encoding="utf-8")
        scorer = scoring.Scorer("q", {"good": 1.0, "bad": 0.0}, 0.5, "run", 100, 0.5, "m", rubric)
        delivery = scoring.Delivery("r", "1", "2026-10-31T12:30:00Z", {"at": "2026-10-31T13:30:00Z", "fork": "f", "head": "h"}, [])
        self.engine.tools.claude.return_value = {"result": "good", "usd": 0.0, "model": "m", "turns": 1, "tokens_in": 1, "tokens_out": 1, "minutes": 0.1}
        self.engine._numbered.return_value = {}
        self.assertIn("{work_item}", contract_text("score.md"))
        for _ in range(ROUNDS):
            work_item, diff = self.text(), self.text()
            self.put(self.store.files(found) / "work-item.md", work_item)
            self.engine.tools.patch.return_value = diff
            scoring.grade(self.engine, {"repos": {"r": {"path": str(self.root)}}}, scorer, delivery)
            text = (self.store.files(found) / "work-item.md").read_text(encoding="utf-8")
            old = contract_text("score.md").replace("{work_item}", "{ticket}").format(labels="- good\n- bad", rubric="Be {good}.", folder=self.store.files(found), ticket=text, reports="None.", diff=diff)
            self.assertEqual(self.engine.tools.claude.call_args.args[0], old)

    def fake(self, module, name, **given):
        patcher = mock.patch.object(module, name, **given)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_case_gets_the_work_item_it_got_before(self):
        folder, left = self.root / "runs" / "r--7", 0
        comments = lambda: []  # noqa: E731
        self.fake(escaped, "state_root", return_value=self.root)
        self.fake(escaped, "chosen", return_value={"repo": "r", "key": "7", "type": "reverted", "by": "c1"})
        self.fake(escaped, "config", return_value={"repos": {"r": {"path": str(self.root)}}})
        self.fake(escaped, "reviewed", return_value=("f", "h"))
        self.fake(escaped, "make_source", return_value=mock.Mock(comments=lambda key, since: []))
        self.fake(escaped, "git", return_value=b"tree\n")
        self.fake(escaped, "patch", return_value=b"")
        self.fake(escaped, "graders")
        self.fake(escaped, "check")
        for _ in range(ROUNDS // 4):
            body = self.text().replace("\t", " ")
            read = {"key": "7", "title": "T", "body": body} | self.random.choice(({}, {"description": body}))
            self.put(folder / "work-item.md", f"# 7: T\n\n{body}\n")
            self.put(folder / "ticket.json", self.random.choice((None, "{", '{"ticket": {"key": "7"}}', json.dumps({"ticket": read}), json.dumps({"ticket": read | {"body": "Older."}}))))
            shutil.rmtree(self.root / "held-drafts", ignore_errors=True)
            with mock.patch.object(escaped.promote, "held_out", return_value=self.root / "held"):
                draft = escaped.make([], "https://example.test/pr/9", "", "A fault.")
            written = (draft / "run" / "work-item.md").read_text(encoding="utf-8")
            expected = escaped.work_item(folder, comments)
            self.assertEqual(written, expected)
            left += expected == escaped.LEFT_OUT
        self.assertTrue(0 < left < ROUNDS // 4)

    def test_the_escaped_command_says_what_it_said_before(self):
        draft = self.root / "draft"
        self.fake(escaped, "state_root", return_value=self.root)
        self.fake(escaped, "read_jsonl", return_value=[])
        self.fake(escaped, "make", return_value=draft)
        file = draft / "run" / "work-item.md"
        said = f"The draft is in {draft}\nRead {draft / 'graders' / 'found-fault.md'} first. It must say what the review missed.\n"
        for _ in range(ROUNDS):
            self.put(file, self.random.choice((escaped.LEFT_OUT, self.text())))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(escaped.main(["https://example.test/pr/9"]), 0)
            old = said + (f"{file}: {escaped.LEFT_OUT}" if file.read_text(encoding="utf-8") == escaped.LEFT_OUT else "")
            self.assertEqual(out.getvalue(), old)


if __name__ == "__main__":
    unittest.main()
