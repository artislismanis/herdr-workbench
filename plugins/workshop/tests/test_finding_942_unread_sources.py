"""A source `workshop focus` can't read is said to be unread, and the brief and the clash line don't contradict it."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from test_focus import NOW, PR, World, focus
from workshop import backlog
from workshop.tools import lead_brief


class UnreadSources(World):
    def healthy(self):
        self.doCleanups()
        self.setUp()
        self.poll()
        self.top()
        self.event("step", 1)
        for name in ("snoozed.json", "settled.json"):
            self.store.write(name, {})

    def unread(self):
        return sum(line["unread"] for line in self.lines())

    def test_a_missing_damaged_or_wrongly_shaped_file_is_unread(self):
        cases = {
            "events.jsonl": (None, "not json\n", "[]\n"),
            "board.json": (None, "", "[]"),
            "top.json": ("{oops", "[]"),
            "snoozed.json": ("{oops", "[]"),
            "settled.json": ("{oops", "[]"),
            "runs/r--1.json": ("", "[]", "{}"),
        }
        for name, contents in cases.items():
            for text in contents:
                with self.subTest(name=name, text=text):
                    self.healthy()
                    path = self.store.root / name
                    self.assertTrue(path.exists(), path)
                    path.unlink() if text is None else path.write_text(text, encoding="utf-8")
                    self.assertTrue(self.unread())

    def test_one_damaged_source_adds_one_line(self):
        self.healthy()
        before = self.unread()
        (self.store.root / "board.json").write_text("{oops", encoding="utf-8")
        self.assertEqual(self.unread(), before + 1)

    def test_a_repo_path_that_is_gone_is_unread(self):
        self.healthy()
        before = self.unread()
        with mock.patch.object(focus, "github_repo", backlog.github_repo, create=True):
            self.assertGreater(self.unread(), before)

    def test_a_clash_on_a_parked_run_is_not_repeated(self):
        self.health["mergeable"] = "CONFLICTING"
        self.pr_run(status="parked")
        self.assertEqual(self.said("clash"), "")

    def test_a_clash_on_a_snoozed_pr_is_not_repeated(self):
        self.health["mergeable"] = "CONFLICTING"
        self.poll(prs=[{"url": PR, "mine": True, "move": "you", "state": "open", "head": "abc"}])
        self.store.write("snoozed.json", {PR: {"until": NOW + 600}})
        self.assertEqual(self.said("clash"), "")

    def test_the_brief_has_one_rule_on_when_to_act(self):
        brief = lead_brief("")
        self.assertFalse("in the same look" in brief and "two looks in a row" in brief)


if __name__ == "__main__":
    unittest.main()
