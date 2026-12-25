"""No work starts on a work item without one size label and one risk label."""

import isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_multi_source
from workshop import followups, launch
from workshop.doctor import Result, _repo
from workshop.engine import Park
from workshop.engine_base import Outlet
from workshop.sources import GitHubSource, JiraSource, PrepareSource, SweepSource, bad_sources, needs_labels
from workshop.store import Run

READS = {name: getattr(GitHubSource, name) for name in ("guard", "labels", "body")}  # before a setUp stubs them


class Held(unittest.TestCase):
    setUp = test_multi_source.Several.setUp
    start_ready = test_multi_source.Several.start_ready

    def unlabelled_first(self):
        self.repo.pop("sources")
        self.repo["source"] = "github"
        self.github["ready"].return_value = ["7", "8"]
        self.github["labels"].side_effect = lambda key: ["size-s"] if key == "7" else ["size-s", "risk-low"]

    def test_the_tick_holds_it_and_starts_the_one_behind(self):
        self.unlabelled_first()
        runs, skipped = self.start_ready()
        self.assertEqual(list(runs), ["8"])
        self.assertIn("no single risk label", skipped["r/7"])
        self.github["claim"].assert_called_once_with("8")

    def test_a_tick_reads_no_issue_of_a_held_work_item(self):
        self.repo = {"path": str(self.root), "sources": [{"provider": "github"}]}
        self.cfg["repos"]["r"] = self.repo
        issue = {"createdAt": "2026-01-01T00:00:00Z", "author": {"__typename": "User", "login": "me"}, "lastEditedAt": None, "editor": None} | {part: {"nodes": []} for part in ("comments", "timelineItems", "blockedBy")}
        issue["labels"] = {"nodes": [{"name": "size-s"}]}
        answers = {"api": {"data": {"repository": {"issue": issue}}}, "issue": {"body": ""}}
        for name, read in READS.items():
            mock.patch.object(GitHubSource, name, read).start()
        with mock.patch("workshop.sources.run_json", side_effect=lambda *argv, **_: answers[argv[1]]) as asked, mock.patch("workshop.etags.read", return_value={"login": "me"}) as read:
            runs, skipped = self.start_ready()
        self.assertEqual([call.args[1:3] for call in asked.call_args_list if call.args[1] == "issue"], [])
        self.assertEqual([call.args[0] for call in read.call_args_list], ["user"])
        self.assertEqual((runs, skipped), ({}, {"r/gh:7": "gh:7 needs one size label and one risk label, and has no single risk label."}))

    def test_a_tick_reads_no_labels_of_a_held_jira_work_item(self):
        self.repo = {"path": str(self.root), "source": "jira", "needs_labels": True}
        self.cfg["repos"]["r"] = self.repo
        self.cfg["jira"] = {"base_url": "https://x", "email": "e", "token": "t"}
        fields = {"creator": {"accountId": "me"}, "created": "2026-01-01T00:00:00.000+0000", "comment": {"comments": []}, "issuelinks": [], "labels": ["size-s"]}

        def call(method, path, body=None):
            if path == "myself":
                return {"accountId": "me"}
            return {"values": []} if "/changelog" in path else {"fields": fields}

        with mock.patch.object(JiraSource, "ready", return_value=["DE-1"]), mock.patch.object(JiraSource, "_call", side_effect=call) as asked:
            runs, skipped = self.start_ready()
        self.assertEqual([c.args[1] for c in asked.call_args_list if c.args[1].endswith("fields=labels")], [])
        self.assertEqual((runs, skipped), ({}, {"r/DE-1": "DE-1 needs one size label and one risk label, and has no single risk label."}))

    def test_override_does_not_skip_it(self):
        self.unlabelled_first()
        with self.assertRaisesRegex(Park, "no single risk label"):
            launch.begin(self.engine, self.cfg, "r", "7", override=True)
        self.github["claim"].assert_not_called()
        self.assertEqual(self.engine.store.all(), [])

    def test_prepare_refuses_it_before_any_label(self):
        self.unlabelled_first()
        with mock.patch.object(GitHubSource, "in_queue", return_value=False, create=True), mock.patch.object(GitHubSource, "tag") as tag, self.assertRaisesRegex(Park, "no single risk label"):
            launch.begin_prepare(self.engine, self.cfg, "r/7")
        tag.assert_not_called()

    def test_the_check_is_on_for_github_and_a_setting_beats_that(self):
        several = {"sources": [{"provider": "github"}, {"provider": "jira"}, {"provider": "markdown"}]}
        for repo, key, on in (
            ({"source": "github"}, "7", True), ({"source": "jira"}, "DE-1", False), ({"source": "markdown"}, "a", False),
            (several, "gh:7", True), (several, "jira:DE-1", False), (several, "md:a", False), (several, "", True),
            ({"sources": [{"provider": "command"}]}, "cmd:1", False),
            ({"source": "github", "needs_labels": False}, "7", False), ({"source": "jira", "needs_labels": True}, "DE-1", True),
            (several | {"needs_labels": True}, "jira:DE-1", True), (several | {"needs_labels": True}, "md:a", False),
        ):  # fmt: skip
            with self.subTest(repo=repo, key=key):
                self.assertIs(needs_labels(repo, key), on)
        self.assertIn("needs_labels must be true or false", bad_sources("r", {"source": "github", "needs_labels": "yes"}))

    def test_jira_switched_on_is_held_with_its_estimate_set(self):
        jira = {"base_url": "https://x", "email": "e", "token": "t", "estimate": "T-Shirt Size"}
        cfg = {"repos": {"r": {"path": str(self.root), "source": "jira", "needs_labels": True}}, "jira": jira}
        with mock.patch.object(JiraSource, "labels", return_value=["ai"]), self.assertRaisesRegex(Park, "no single size or risk label"):
            launch.begin(self.engine, cfg, "r", "DE-1")
        self.assertEqual(self.engine.store.all(), [])


class Filed(unittest.TestCase):
    def test_a_follow_up_has_both_labels_and_not_the_size_of_its_origin(self):
        made = []
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "follow-up.md"
            note.write_text("# Tidy up\nsize: S\nrisk: low\n\nIt is untidy.\n", encoding="utf-8")
            with mock.patch("workshop.launch.make_source", return_value=GitHubSource(Path(folder), "ai")), mock.patch("workshop.sources.run", side_effect=lambda *argv, **_: made.append(argv) or "u/12"), mock.patch("workshop.etags.read", return_value={"labels": [{"name": "size-l"}]}):
                launch.follow_up(mock.Mock(**{"outlet.side_effect": lambda run, source: source}), {"repos": {"r": {"source": "github"}}}, Run("r", "7", folder, "main", {"steps": []}), str(note))
        [create] = [argv for argv in made if argv[1:3] == ("issue", "create")]
        self.assertEqual([create[i + 1] for i, word in enumerate(create) if word == "--label"], ["size-s", "risk-low"])

    def test_labels_passed_for_work_handed_on_survive_the_drop_of_the_origins(self):
        made = []
        source = PrepareSource(GitHubSource(Path("."), "ai"), {})
        with mock.patch("workshop.sources.run", side_effect=lambda *argv, **_: made.append(argv) or "u/12"), mock.patch("workshop.etags.read", return_value={"labels": [{"name": "size-l"}, {"name": "risk-low"}]}):
            source.hand_on_new("prep-7", "", "Grant it", "Grant it.", labels=["size-s", "risk-low"])
        [create] = [argv for argv in made if argv[1:3] == ("issue", "create")]
        self.assertEqual([create[i + 1] for i, word in enumerate(create) if word == "--label"], ["risk-low", "size-s"])

    def test_a_follow_up_from_prepare_is_judged_by_the_source_of_its_work_item(self):
        repo = {"sources": [{"provider": "github"}, {"provider": "jira"}]}
        with tempfile.TemporaryDirectory() as folder, mock.patch("workshop.launch.make_source") as made:
            made.return_value.hand_on_new.return_value = "jira:DE-2"
            note = Path(folder) / "follow-up.md"
            note.write_text("# Tidy up\n\nIt is untidy.\n", encoding="utf-8")
            engine = mock.Mock(**{"outlet.side_effect": lambda run, source: source})
            run = Run("r", "prep-jira:DE-1", folder, "main", {"steps": []}, preparing=True)
            self.assertEqual(launch.follow_up(engine, {"repos": {"r": repo}}, run, str(note)), "jira:DE-2")

    def test_a_sweep_work_item_has_both_labels(self):
        work_items = mock.Mock()
        SweepSource(work_items, "docs", []).create("Title", "Body", "M", "high")
        self.assertEqual(work_items.create.call_args.kwargs["labels"], ["size-m", "risk-high"])

    def test_a_filed_draft_passes_both_labels(self):
        draft = dict.fromkeys(("title", "problem", "where", "fix", "test"), "x") | {"number": 1, "repo": "r", "key": "7", "size": "M", "risk": "high"}
        with mock.patch("workshop.followups.make_source") as made:
            made.return_value.hand_on_new.return_value = "12"
            followups.file_one(mock.Mock(**{"store.load.return_value": mock.Mock(repo="r", key="7"), "outlet.side_effect": lambda run, source: Outlet(source, lambda f: {k: f"clean: {v}" if k in (2, 3) else v for k, v in f.items()})}), {"repos": {"r": {"source": "github"}}}, {}, draft)
        self.assertEqual([text[:7] for text in made.return_value.hand_on_new.call_args.args[2:4]], ["clean: ", "clean: "])
        self.assertEqual(made.return_value.hand_on_new.call_args.kwargs["labels"], ["size-m", "risk-high"])

    def test_a_draft_with_no_risk_files_nothing(self):
        draft = dict.fromkeys(("title", "problem", "where", "fix", "test"), "x") | {"number": 1, "repo": "r", "key": "7", "size": "M"}
        with mock.patch("workshop.followups.make_source") as made:
            said = followups.file_one(mock.Mock(**{"store.load.return_value": mock.Mock(repo="r", key="7"), "outlet.side_effect": lambda run, source: source}), {"repos": {"r": {"source": "github"}}}, {}, draft)
        self.assertIn("no size or no risk", said)
        made.return_value.hand_on_new.assert_not_called()

    def test_two_labels_of_one_kind_hold_a_work_item(self):
        self.assertIn("no single size label", PrepareSource(mock.Mock(), {}).unrated(["size-s", "size-m", "risk-low"]))

    def test_a_follow_up_with_no_risk_files_nothing(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("workshop.launch.make_source") as made:
            note = Path(folder) / "follow-up.md"
            note.write_text("# Tidy up\nsize: S\n\nIt is untidy.\n", encoding="utf-8")
            with self.assertRaisesRegex(KeyError, "no single risk label"):
                launch.follow_up(mock.Mock(**{"outlet.side_effect": lambda run, source: source}), {"repos": {"r": {"source": "github"}}}, Run("r", "7", folder, "main", {"steps": []}), str(note))
        made.return_value.hand_on_new.assert_not_called()

    def test_jira_with_no_estimate_takes_a_bare_size_as_the_label_alone(self):
        jira = JiraSource.__new__(JiraSource)
        jira.label, jira.repo_name, jira.estimate = "ai", "r", ""
        with mock.patch.object(JiraSource, "_call", return_value={"key": "DE-2", "fields": {"labels": [], "issuetype": {"id": "1"}}}) as call:
            self.assertEqual(jira.hand_on_new("DE-1", "", "T", "B", [], size="S"), "DE-2")
        self.assertNotIn("S", call.call_args_list[1].args[2]["fields"].values())

    def test_a_new_idea_with_no_size_or_risk_is_never_filed(self):
        with mock.patch("workshop.launch.make_source") as made, self.assertRaisesRegex(Park, "needs a size and a risk"):
            launch.begin_prepare(mock.Mock(), {"repos": {"r": {"path": "/x", "source": "github"}}}, "Greet a team")
        made.return_value.create.assert_not_called()


class Doctor(unittest.TestCase):
    def test_it_warns_of_a_missing_label(self):
        found = [{"name": name} for name in ("size-s", "size-m", "size-l", "risk-low", "risk-medium")]
        with tempfile.TemporaryDirectory() as folder, mock.patch("workshop.doctor.run_json", return_value=found), mock.patch("workshop.doctor.source_check", return_value=Result("r source", True)):
            (Path(folder) / ".git").mkdir()
            results = _repo("r", {"path": folder, "source": "github"}, {}, [], names={"high_risk": "sev1"})
        self.assertIn("no label sev1.", {result.name: result.note for result in results}["r size and risk labels"])


if __name__ == "__main__":
    unittest.main()
