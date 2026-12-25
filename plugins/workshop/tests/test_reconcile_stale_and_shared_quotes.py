import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_reconcile import OLD, Reconcile  # noqa: E402

from workshop import reconcile, sources, workstreams  # noqa: E402
from workshop.sources import JiraSource, prepared  # noqa: E402

FIRST = f"### Approach\n\nThe first plan.\n\n{OLD}\n"
SECOND = "### Approach\n\nThe second plan.\n"
TOKEN = "ghp_" + "a1B2c3D4e5F6" * 3  # made up, in the shape `leaks` looks for
SECRET = f"### Approach\n\nThe first plan.\n\n{OLD}\n\nSign in with {TOKEN}.\n"
REQUIRED = "Every export keeps its column order."
TEAM = [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")]
ENTRY = {"kind": "interface", "text": "`Table.load` is now `Table.read`."}


def jira_of(description, attachments):
    jira = JiraSource.__new__(JiraSource)  # its own `get` and `body`, with only Jira's answers faked
    jira.base, jira.auth = "https://jira.test", "none"
    fields = {"summary": "Title", "description": description, "comment": {"comments": []}, "issuetype": {"name": "Task"}, "issuelinks": [], "attachment": [{"filename": name, "content": f"https://jira.test/{name}", "created": "1"} for name in attachments]}
    jira._call = lambda method, path, body=None: {"fields": fields}
    return jira


class StaleAndSharedQuotes(Reconcile):
    def quoted(self, sibling, quote, landed="DE-1"):
        self.merge(landed)
        self.look({"entries": [ENTRY], "proposals": [{"sibling": f"repo/{sibling}", "quote": quote, "change": "Call `Table.read`.", "entry": 1}]})
        self.assertEqual(len(self.tools.asked), 1)  # the look ran
        return [c["sibling"] for c in self.cards()]

    def brief(self, key, text):
        run = self.run_of(key)
        (self.store.files(run) / "work-item.md").write_text(text, encoding="utf-8")

    def attached(self, description, attachments, key):
        jira = jira_of(description, attachments)
        opened = mock.patch.object(sources, "jira_open", lambda req, timeout: attachments[req.full_url.rsplit("/", 1)[1]].encode())
        return jira, opened, mock.patch.object(reconcile, "make_source", lambda *args: jira)

    def test_a_brief_from_before_a_second_sign_off_loses_the_first_design(self):
        workstreams.split(self.store, "repo", TEAM, FIRST)
        self.brief("DE-3", f"Build part three.\n\n## The design this work item comes from\n\n{FIRST}\n")
        workstreams.split(self.store, "repo", TEAM, SECOND)
        workstreams.split(self.store, "repo", TEAM, "### Approach\n\nThe third plan.\n")
        self.assertEqual(self.quoted("DE-3", OLD), [])

    def test_a_part_that_builds_on_the_landed_one_keeps_its_card_from_the_first_design(self):
        workstreams.split(self.store, "repo", TEAM, FIRST)
        self.brief("DE-2", f"Build part two.\n\n## The design this work item comes from\n\n{FIRST}\n")
        workstreams.split(self.store, "repo", TEAM, SECOND)
        self.assertEqual(self.quoted("DE-2", OLD), ["repo/DE-2"])

    def test_a_jira_part_loses_the_first_design_whether_the_record_kept_it_or_not(self):
        for first in (FIRST, SECRET):
            with self.subTest(clean=first is FIRST):
                self.setUp()
                workstreams.split(self.store, "repo", TEAM, first)
                workstreams.split(self.store, "repo", TEAM, SECOND)
                jira, opened, make = self.attached("Build only PR 3.", {"design.md": first}, "DE-3")
                run = self.run_of("DE-3")
                with opened, make, mock.patch.object(self.engine, "source_for", lambda run: jira):
                    self.engine._write_work_item(run)
                    self.assertIn(OLD, (self.store.files(run) / "work-item.md").read_text(encoding="utf-8"))
                    self.assertEqual(self.quoted("DE-3", OLD), [])

    def test_a_jira_part_that_builds_on_the_landed_one_keeps_its_card_from_the_first_design(self):
        workstreams.split(self.store, "repo", TEAM, SECRET)
        workstreams.split(self.store, "repo", TEAM, SECOND)
        jira, opened, make = self.attached("Build only PR 2.", {"design.md": SECRET}, "DE-2")
        run = self.run_of("DE-2")
        with opened, make, mock.patch.object(self.engine, "source_for", lambda run: jira):
            self.engine._write_work_item(run)
            self.assertEqual(self.quoted("DE-2", OLD), ["repo/DE-2"])

    def test_an_original_edited_after_sign_off_loses_the_design_above_its_blockers_heading(self):
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1")], "### Approach\n\nAs signed off.\n")
        edited = f"### Approach\n\nAs edited, first part.\n\n```markdown\n## What the work items before it agreed\n```\n\n{OLD}\n"
        self.tracker.bodies["DE-1"] = prepared("Add a table. Keep it small.", "Design", edited)
        self.assertEqual(self.quoted("DE-1", "As edited, first part.", "DE-2"), [])

    def test_the_original_work_item_text_of_an_edited_original_still_makes_a_card(self):
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1")], "### Approach\n\nAs signed off.\n")
        edited = "### Approach\n\nAs edited.\n\n```markdown\n## What the work items before it agreed\n```\n"
        self.tracker.bodies["DE-1"] = prepared(f"Add a table. {OLD}", "Design", edited)
        self.assertEqual(self.quoted("DE-1", OLD, "DE-2"), ["repo/DE-1"])

    def test_a_jira_part_loses_the_shared_requirements(self):
        workstreams.split(self.store, "repo", TEAM, SECOND)
        jira, opened, make = self.attached("Build only PR 3.", {"requirements.md": REQUIRED}, "DE-3")
        run = self.run_of("DE-3")
        with opened, make, mock.patch.object(self.engine, "source_for", lambda run: jira):
            self.engine._write_work_item(run)
            self.assertEqual(self.quoted("DE-3", REQUIRED), [])

    def test_a_jira_part_that_builds_on_the_landed_one_keeps_its_card_from_the_shared_requirements(self):
        workstreams.split(self.store, "repo", TEAM, SECOND)
        jira, opened, make = self.attached("Build only PR 2.", {"requirements.md": REQUIRED}, "DE-2")
        run = self.run_of("DE-2")
        with opened, make, mock.patch.object(self.engine, "source_for", lambda run: jira):
            self.engine._write_work_item(run)
            self.assertEqual(self.quoted("DE-2", REQUIRED), ["repo/DE-2"])

    def test_a_split_keeps_each_earlier_design_without_a_secret(self):
        for design in (FIRST, SECRET, SECOND, "### Approach\n\nThe fourth plan.\n"):
            workstreams.split(self.store, "repo", TEAM, design)
        record = json.loads((self.store.root / "workstreams/repo--DE-1/record.json").read_text(encoding="utf-8"))
        self.assertEqual(record["design"], "### Approach\n\nThe fourth plan.\n".strip())
        self.assertEqual(record["older"], ["The design.", FIRST.strip(), SECOND.strip()])  # the first is the setup's
        self.assertNotIn(TOKEN, json.dumps(record))

    def test_a_split_of_the_same_design_adds_nothing_to_the_earlier_ones(self):
        workstreams.split(self.store, "repo", TEAM, FIRST)
        workstreams.split(self.store, "repo", TEAM, FIRST)
        self.assertEqual(self.store.read("workstreams/repo--DE-1/record.json")["older"], ["The design."])


def load_tests(loader, tests, pattern):  # only the new tests, not every test of the class they reuse
    return unittest.TestSuite([StaleAndSharedQuotes(n) for n in loader.getTestCaseNames(StaleAndSharedQuotes) if n in StaleAndSharedQuotes.__dict__])


if __name__ == "__main__":
    unittest.main()
