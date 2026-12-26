"""The clash of two plans and the follow-up work items say "work item" in the code, and "ticket" in their saved files: docs/reference/run-files.md, The names in the saved files."""

import isolation  # noqa: F401
import json
import random
import re
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_follow_ups_acceptance as filing
import test_plan_clash as clashing
from board_fakes import as_saved, run as made
from workshop import findings, followups, saved_names
from workshop.store import FORMAT, Store

PLUGIN = Path(__file__).resolve().parents[1]
CODE = PLUGIN / "workshop"
OPERATOR = PLUGIN.parents[1] / "docs" / "reference" / "operator.md"
CASES = 200
FILED = {"number": 1, "repo": "r", "key": "1", "finding": "F1", "title": "Café", "state": "filed", "duplicate": "", "ticket": "42"}
WAITING = {"number": 2, "repo": "r", "key": "1", "finding": "F2", "title": "Two", "state": "waiting", "duplicate": ""}
FOLLOW_UPS = b'{\n  "drafts": [\n    {\n      "number": 1,\n      "title": "Caf\\u00e9",\n      "state": "filed",\n      "ticket": "42"\n    }\n  ]\n}'
OLD_FAULTS = b'[\n  {\n    "finding": "F1",\n    "summary": "Caf\\u00e9",\n    "ticket": "42",\n    "link": "#42"\n  },\n  {\n    "finding": "F2",\n    "mark": "def"\n  }\n]'


def an_entry(rng):
    """A saved clash, follow-up work item or old fault. Its other values can hold the old word, and stay as they are."""
    values = ("", "ticket", "work_item", "DE-1", "é", 3, None, {"ticket": "DE-2"}, ["ticket"])
    names = [*rng.sample(("id", "ours", "theirs", "title", "ruling", "why"), rng.randrange(7)), *["ticket"] * (rng.random() < 0.8)]
    rng.shuffle(names)
    return {name: rng.choice(values) for name in names}


def in_code(entry):
    return {"work_item" if name == "ticket" else name: value for name, value in entry.items()}


def old_dump(found):
    """How the version before this one wrote each of the three files."""
    return json.dumps(found, indent=2)


class Saved(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "workshop")
        self.engine = SimpleNamespace(store=self.store)
        self.run_ = made()
        self.store.save(self.run_)
        self.faults = self.store.files(self.run_) / findings.OLD_FAULTS
        self.follow_ups = self.store.root / followups.STATE
        self.saved_run = self.store.path("r", "1")

    def old_run(self, entries):
        return {"format": FORMAT} | as_saved(asdict(replace(self.run_, plan_clash={"asked": True, "settled": {"ticket": {"pick": "ticket"}}, "open": entries})))

    def files(self, entries):
        """Each file: its path, what the old version put in it, how to read its entries and how to write what was read."""
        return (
            (self.saved_run, self.old_run(entries), lambda: self.store.load("r", "1"), lambda run: run.plan_clash["open"], self.store.save),
            (self.follow_ups, {"since": "ticket", "drafts": entries}, lambda: followups.read_state(self.engine), followups.follow_ups_of, lambda state: self.store.write(followups.STATE, state)),
            (self.faults, entries, lambda: followups._filings(self.engine, self.run_), lambda filings: filings, lambda filings: followups._save_filings(self.engine, self.run_, filings)),
        )

    def test_a_read_and_a_write_give_the_same_bytes_and_the_version_before_reads_ticket(self):
        rng = random.Random(1305)
        for _ in range(CASES):
            entries = [an_entry(rng) for _ in range(rng.randrange(4))]
            for path, old, read, entries_of, write in self.files(entries):
                with self.subTest(file=path.name, entries=entries):
                    path.write_text(old_dump(old), encoding="utf-8")
                    found = read()
                    self.assertEqual(entries_of(found), [in_code(one) for one in entries])
                    path.unlink()
                    write(found)
                    self.assertEqual(path.read_text(encoding="utf-8"), old_dump(old))
                    with mock.patch.object(saved_names, "ROWS", ()):
                        self.assertEqual(entries_of(read()), entries)

    def test_fixed_bytes_stay(self):
        run = old_dump(self.old_run([{"id": "c1", "ticket": "DE-1", "ours": "é", "theirs": "b", "risk": "low"}])).encode()
        self.assertIn(b'"ticket": "DE-1"', run)
        for (path, _, read, entries_of, write), text in zip(self.files([]), (run, FOLLOW_UPS, OLD_FAULTS), strict=True):
            with self.subTest(file=path.name):
                path.write_bytes(text)
                found = read()
                self.assertEqual((entries_of(found)[0]["work_item"], "ticket" in entries_of(found)[0]), ("DE-1" if path == self.saved_run else "42", False))
                write(found)
                self.assertEqual(path.read_bytes(), text)

    def test_the_findings_keep_each_name(self):
        ledger = {"F1": {"ticket": "a", "work_item": "b"}, "ticket": {"cause": "ticket"}}
        path = self.store.files(self.run_) / findings.FILE
        findings.save(path, ledger)
        self.assertEqual(path.read_text(encoding="utf-8"), old_dump(ledger))

    def test_the_json_of_the_command_has_work_item_and_keeps_the_rest(self):
        self.follow_ups.write_text(old_dump({"drafts": [FILED, WAITING]}), encoding="utf-8")
        first = {"number": 1, "finding": "F1", "title": "Café", "state": "filed", "work_item": "42"}
        second = {"number": 2, "finding": "F2", "title": "Two", "state": "waiting"}
        self.assertEqual(followups.show(self.engine, True), json.dumps([{"repo": "r", "key": "1", "drafts": [first, second]}], indent=2))

    def test_an_old_fault_with_no_work_item_is_not_filed_and_no_file_means_none(self):
        self.assertEqual(followups.old_faults(self.engine, self.run_), [])
        self.faults.write_bytes(OLD_FAULTS)
        self.assertEqual([one["finding"] for one in followups.old_faults(self.engine, self.run_)], ["F1"])


class Clash(clashing.Clashes):
    def test_a_clash_the_old_version_saved_is_weighed_and_settles_once(self):
        self.clashing()
        path = self.engine.store.path("repo", "DE-2")
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["plan_clash"]["open"] = [{"id": "c1", "ticket": "DE-1", "ours": clashing.OURS, "theirs": clashing.THEIRS, "risk": "medium", "why": "it is new", "advice": "DE-2", "advised": "it is safer"}]
        path.write_text(old_dump(saved), encoding="utf-8")
        self.says()
        self.assertEqual(self.look().stands, "working")
        self.look()
        (event,) = self.logged("plan_clash_settled")
        self.assertEqual((event["clash"], event["other"], event["by"]), ("c1", "DE-1", "lead"))
        shown = self.tools.asked[0]["prompt"]
        self.assertIn('"work_item": "DE-1"', shown)
        self.assertNotIn("ticket", shown)

    def test_a_reply_with_the_old_name_alone_goes_to_the_person(self):
        self.clashing()
        self.tools.replies = [json.dumps({"clashes": [{"ticket": "DE-1", "clash": True, "risk": "low", "pick": "DE-1", "why": "Older"}]})]
        run = self.look()
        self.assertEqual((run.stands, run.current["id"]), ("wait", "tasks"))
        self.assertIn("The answer of the Operator can't be read", run.reason)
        self.assertEqual([e["reason"].partition(":")[0] for e in self.logged("check_failed")], ["plan clash"])


class Filing(filing.FollowUps):
    def test_filing_a_number_twice_files_one_work_item_whoever_saved_the_first(self):
        rng = random.Random(1305)
        self.merged()
        path = self.engine.store.root / followups.STATE
        for case in range(30):
            count = rng.randint(1, 5)
            old = {number for number in range(1, count + 1) if rng.random() < 0.4}
            path.write_text(old_dump({"drafts": [
                {"number": number, "repo": self.NAME, "key": "DE-1", **filing.draft(f"F{number}", f"Case {case} number {number}")} | ({"state": "filed", "ticket": f"old-{number}"} if number in old else {"state": "waiting"})
                for number in range(1, count + 1)
            ]}), encoding="utf-8")
            before = set(self.work_items())
            asked = [[rng.randint(1, count) for _ in range(rng.randint(1, 4))] for _ in range(3)]
            with self.subTest(old=old, asked=asked):
                for numbers in asked:
                    followups.decide(self.engine, self.cfg, "file", list(map(str, numbers)))
                numbers = {number for some in asked for number in some}
                self.assertEqual(len(set(self.work_items()) - before), len(numbers - old))
                filed = {one["number"]: one["ticket"] for one in json.loads(path.read_text(encoding="utf-8"))["drafts"] if one["state"] == "filed"}
                self.assertEqual(set(filed), numbers | old)
                again = followups.decide(self.engine, self.cfg, "file", list(map(str, sorted(filed))))
                self.assertEqual(again.splitlines(), [f"{number}: already filed as {filed[number]}." for number in sorted(filed)])
                self.assertTrue(all(filed[number] == f"old-{number}" for number in old))


class Words(unittest.TestCase):
    def left(self, path, word, *allowed, under=""):
        """Each line of a file, or of its part under a heading, that still has the word once what may stay is taken out."""
        text = path.read_text(encoding="utf-8")
        if under:
            text = re.split(r"\n#+ ", text.partition(f"{under}\n")[2])[0]
        self.assertTrue(text)
        for one in allowed:
            self.assertIn(one, text)  # an entry that is used up goes
            text = text.replace(one, "")
        return [line for line in text.splitlines() if re.search(word, line, re.IGNORECASE)]

    def test_only_the_label_on_a_model_call_says_ticket(self):
        for name, count in (("features/plan_clash.py", 1), ("followups.py", 2)):
            with self.subTest(file=name):
                self.assertEqual(self.left(CODE / name, "ticket", '"ticket": run.key'), [])
                self.assertEqual((CODE / name).read_text(encoding="utf-8").count('"ticket": run.key'), count)
        self.assertEqual(self.left(CODE / "prompts" / "weigh-clash.md", "ticket"), [])

    def test_no_follow_up_work_item_is_called_a_draft(self):
        draft = r"(?<![a-z])drafts?(?![a-z])"
        self.assertEqual(self.left(CODE / "followups.py", draft, '"drafts"'), [])
        self.assertEqual(self.left(OPERATOR, draft, "drafts a work item", "workshop drafts them", "`drafts`", under="### Follow-up work items"), [])
        self.assertEqual(self.left(PLUGIN / "lead-chat.md", draft, under="## Follow-up work items"), [])

    def test_reconcile_never_says_brief(self):
        self.assertEqual(self.left(CODE / "reconcile.py", r"brief(?!ing)"), [])


if __name__ == "__main__":
    unittest.main()
