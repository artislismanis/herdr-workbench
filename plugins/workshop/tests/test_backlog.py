import isolation  # noqa: F401
import json
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import __main__ as cli  # noqa: E402
from workshop.backlog import SNAPSHOT, asked_in_chat, column, poll, pr_scope  # noqa: E402
from workshop.chat import CHAT  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import GitHubSource, Item, JiraSource  # noqa: E402
from workshop.store import Store  # noqa: E402
from cli_patch import cli_patch  # noqa: E402


def item(*labels, queued=False):
    return Item("1", "A work item", list(labels), queued)


class Stages(unittest.TestCase):
    def test_the_furthest_label_wins(self):
        self.assertEqual(column(item(), {}), "new")
        self.assertEqual(column(item("planned"), {}), "planned")
        self.assertEqual(column(item("planned", "designed"), {}), "designed")
        self.assertEqual(column(item("designed", queued=True), {}), "queued")

    def test_labels_can_be_renamed(self):
        self.assertEqual(column(item("spec-ok"), {"designed": "spec-ok"}), "designed")
        self.assertEqual(column(item("designed"), {"designed": "spec-ok"}), "new")


class Asked(unittest.TestCase):
    def test_a_taken_ask_isnt_asked_of_you(self):
        store = Store(Path(tempfile.mkdtemp()))
        store.write(CHAT, {"found": {"a": {"ts": "1.5"}, "b": {"ts": "2.0", "taken": True}}})
        self.assertEqual(asked_in_chat(store), {"a": 1.5})


class Poll(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.cfg = {"repos": {"a": {}, "b": {}}}
        self.lists = {"a": [item("planned")], "b": [item()]}
        self.prs = [{"url": "u"}]

    def poll(self, at=100.0):
        def source(name, repo, jira):
            found = self.lists[name]
            if isinstance(found, Exception):
                raise found
            return mock.Mock(backlog=lambda: found)

        def prs(scope, now, asked=None, chat_only=False):
            if isinstance(self.prs, Exception):
                raise self.prs
            self.scope = scope
            return self.prs

        with mock.patch("workshop.backlog.make_source", source), mock.patch("workshop.backlog.fetch", prs):
            return poll(self.cfg, self.store, lambda: at)

    def test_saves_each_repos_work_items_with_their_stage(self):
        self.poll()
        saved = json.loads((self.store.root / SNAPSHOT).read_text(encoding="utf-8"))
        self.assertEqual(saved["repos"]["a"], {"polled_at": 100.0, "error": "", "items": [{"key": "1", "title": "A work item", "url": "", "column": "planned"}]})

    def test_saves_the_one_size_and_risk_each_work_item_is_labelled(self):
        self.lists["a"] = [item("size-m", "Risk-Low"), item("size-s", "size-l", "risk-high"), item("huge", "scary")]
        self.cfg["backlog"] = {"large": "huge", "high_risk": "scary"}
        found = [(i.get("size"), i.get("risk")) for i in self.poll()["repos"]["a"]["items"]]
        self.assertEqual(found, [("M", "low"), ("S", None), ("L", "high")])
        self.cfg["backlog"] = {}
        found = [(i.get("size"), i.get("risk")) for i in self.poll()["repos"]["a"]["items"]]
        self.assertEqual(found, [("M", "low"), (None, "high"), (None, None)])

    def test_a_failed_repo_keeps_its_last_list_and_says_why(self):
        self.poll()
        self.lists["a"] = ToolError("gh issue failed")
        repos = self.poll(200.0)["repos"]
        self.assertEqual((repos["a"]["polled_at"], len(repos["a"]["items"]), repos["a"]["error"]), (100.0, 1, "gh issue failed"))
        self.assertEqual(repos["b"]["polled_at"], 200.0)

    def test_saves_prs_and_a_failure_keeps_the_last_list(self):
        self.cfg["prs"] = {"search": "org:x"}
        self.assertEqual(self.poll()["prs"], {"polled_at": 100.0, "error": "", "items": [{"url": "u"}]})
        self.assertEqual(self.scope, "org:x")
        self.prs = ToolError("gh api failed")
        self.assertEqual(self.poll(200.0)["prs"], {"polled_at": 100.0, "error": "gh api failed", "items": [{"url": "u"}]})

    def test_saves_your_unreviewed_green_pr_as_ready_to_merge(self):
        self.prs = [{"url": "u", "mine": True, "move": "others", "state": "awaiting review", "checks": "SUCCESS", "waiting_on": [], "decision": "", "base": "main"}]
        tools = mock.Mock(**{"open_below.return_value": [], "review_asked.return_value": False})
        with mock.patch("workshop.backlog.Tools", return_value=tools):
            (saved,) = self.poll()["prs"]["items"]
        self.assertEqual((saved["move"], saved["state"]), ("you", "ready to merge"))

    def test_prs_default_to_the_configured_repos(self):
        tmp = Path(tempfile.mkdtemp())
        for name, url in (("a", "git@github.com:org/a.git"), ("b", "https://github.com/org/b")):
            subprocess.run(["git", "init", "-q", str(tmp / name)], check=True)
            subprocess.run(["git", "-C", str(tmp / name), "remote", "add", "origin", url], check=True)
        (tmp / "c").mkdir()
        self.cfg["repos"] = {"a": {"path": str(tmp / "a")}, "b": {"path": str(tmp / "b")}, "c": {"path": str(tmp / "c")}, "d": {}}
        self.assertEqual(pr_scope(self.cfg), "repo:org/a repo:org/b")
        self.cfg["prs"] = {"search": "org:x"}
        self.assertEqual(pr_scope(self.cfg), "org:x")

    def test_a_repo_that_never_worked_shows_its_error(self):
        self.lists["a"] = OSError("no network")
        self.assertEqual(self.poll()["repos"]["a"], {"polled_at": 0.0, "items": [], "error": "no network"})


class GitHub(unittest.TestCase):
    def test_lists_open_issues_and_leaves_out_claimed_ones(self):
        issues = [{"number": 1, "title": "x", "html_url": "u", "labels": [{"name": "ai"}]}, {"number": 2, "title": "y", "html_url": "v", "labels": [{"name": "ai-claimed"}]}, {"number": 3, "title": "z", "html_url": "w", "labels": []}]
        with mock.patch("workshop.etags.read", return_value=issues):
            found = GitHubSource(Path("."), "ai").backlog()
        self.assertEqual([(i.key, i.queued) for i in found], [("1", True), ("3", False)])


class Jira(unittest.TestCase):
    def test_the_repo_label_sets_the_scope(self):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t"})
        issue = {"key": "DE-1", "fields": {"summary": "x", "labels": ["etl", "ai"]}}
        with mock.patch.object(source, "_call", return_value={"issues": [issue]}) as call:
            found = source.backlog()
        self.assertIn("labels+%3D+%22etl%22", call.call_args.args[1])
        self.assertNotIn("assignee", call.call_args.args[1])
        self.assertEqual((found[0].key, found[0].queued, found[0].url), ("DE-1", True, "https://x.test/browse/DE-1"))

    def test_queued_work_items_go_by_priority_then_oldest_update_and_the_rest_stay_newest_first(self):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t"})
        newest_first = [("DE-1", "3", ["ai"]), ("DE-2", "", []), ("DE-3", "10001", ["ai"]), ("DE-4", "", ["ai"]), ("DE-5", "3", ["ai"]), ("DE-6", "1", []), ("DE-7", "2", ["ai"])]
        issues = [{"key": key, "fields": {"summary": key, "labels": labels, "priority": {"id": rank} if rank else None}} for key, rank, labels in newest_first]
        with mock.patch.object(source, "_call", return_value={"issues": issues}) as call:
            found = source.backlog()
        self.assertEqual([i.key for i in found], ["DE-7", "DE-5", "DE-1", "DE-3", "DE-4", "DE-2", "DE-6"])
        self.assertIn("priority", call.call_args.args[1])
        call.assert_called_once()

    def test_every_open_work_item_has_the_claimed_ones_and_each_page(self):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t"})
        issue = lambda key, *labels: {"key": key, "fields": {"summary": key, "labels": ["etl", *labels]}}  # noqa: E731
        pages = [{"issues": [issue("DE-1")], "nextPageToken": "a+b"}, {"issues": [issue("DE-2", "ai-claimed")], "isLast": True}]
        with mock.patch.object(source, "_call", side_effect=pages) as call:
            found = source.backlog(every=True)
        self.assertEqual([i.key for i in found], ["DE-1", "DE-2"])
        first, second = (urllib.parse.parse_qs(c.args[1].partition("?")[2]) for c in call.call_args_list)
        self.assertEqual(first["jql"], ['labels = "etl" AND statusCategory != Done ORDER BY updated DESC'])
        self.assertEqual(second, first | {"nextPageToken": ["a+b"]})


class Tick(unittest.TestCase):
    def test_a_full_workshop_still_polls_and_only_after_the_lock(self):
        engine = mock.Mock()
        engine.tools.reads = Counter()
        engine.store.all.return_value = [mock.Mock(stands="working", blocked_at=0, worktree="")]
        engine.store.read.return_value = {}
        engine.clock.return_value = 0.0
        with tempfile.TemporaryDirectory() as tmp:
            root = engine.store.root = Path(tmp)
            free = []
            with cli_patch("poll", side_effect=lambda *a: free.append(cli.locked(root, lambda: None))) as polled, cli_patch("read_limits"), cli_patch("warm_work_items"), cli_patch("look_outcomes", return_value=[]), cli_patch("name_check", return_value=False):
                cli.timed_tick(engine, {"repos": {}, "max_active": 1}, root)
        polled.assert_called_once()
        self.assertEqual(free, [True])


class History(unittest.TestCase):
    def test_a_half_written_line_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            (store.root / "events.jsonl").write_text('{"type": "a"}\n{"type": "b', encoding="utf-8")
            self.assertEqual(store.history(), [{"type": "a"}])


if __name__ == "__main__":
    unittest.main()


class LeadOutsideTheLock(unittest.TestCase):
    def apply(self, asked_now: str) -> mock.Mock:
        engine = mock.Mock()
        engine.store.load.return_value.hold_reason = ""
        engine.store.read.return_value = {}
        with mock.patch.object(cli.lead, "question", return_value=asked_now), mock.patch.object(cli.lead, "settle") as settle:
            cli.ask_lead(engine, {}, [("r", "1", "question", {"question": "Which table?"})])
        return settle

    def test_what_it_found_applies_while_the_run_still_asks_it(self):
        self.apply("Which table?").assert_called_once()

    def test_an_answer_given_meanwhile_wins(self):
        self.apply("").assert_not_called()
