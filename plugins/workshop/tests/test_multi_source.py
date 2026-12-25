import isolation  # noqa: F401
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import __main__ as cli  # noqa: E402
from workshop.backlog import poll  # noqa: E402
from workshop.doctor import source_checks  # noqa: E402
from workshop.engine import Engine, Park  # noqa: E402
from workshop.launch import queue_held  # noqa: E402
from workshop import sources  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import GitHubSource, Item, JiraSource, MultiSource, PrepareSource, SweepSource, WorkItem, bad_sources, make_source  # noqa: E402
from workshop.store import Store  # noqa: E402
from fakes import FakeTools  # noqa: E402
from cli_patch import cli_patch  # noqa: E402


class Several(unittest.TestCase):
    """A repo with a GitHub source and a folder of intent files. GitHub's calls are stubbed, and the folder is real."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.intents = self.root / "intents"
        self.intents.mkdir()
        (self.intents / "dark-mode.md").write_text("# Dark mode\n\nAdd it.\n")
        self.repo = {"path": str(self.root), "sources": [{"provider": "github"}, {"provider": "markdown", "intents": str(self.intents)}]}
        self.cfg = {"repos": {"r": self.repo}, "max_active": 9}
        returns = {"ready": ["7"], "ready_now": ["7"], "held": [], "guard": "", "labels": ["size-m", "risk-low"], "body": "Fine.", "claim": None, "report": None, "move": None, "queued_at": None, "backlog": [Item("7", "Seven", ["ai"], True)]}
        self.github = {name: mock.patch.object(GitHubSource, name, return_value=value, create=True).start() for name, value in returns.items()}
        self.github["get"] = mock.patch.object(GitHubSource, "get", side_effect=lambda key: WorkItem(key, "Seven", "Body")).start()
        self.addCleanup(mock.patch.stopall)
        tools = FakeTools(self.root)
        self.engine = Engine(tools, Store(self.root / "state"), lambda run: make_source(run.repo, self.repo, {}), mock.Mock(**{"hold_new.return_value": "", "hold_steps.return_value": "", "snapshot.return_value": {}}), clock=lambda: 1000.0)

    def start_ready(self):
        skipped = {}
        with cli_patch("save_skipped", side_effect=skipped.update), cli_patch("running", return_value=[]), contextlib.redirect_stdout(io.StringIO()):
            cli.start_ready(self.engine, self.cfg)
        return {run.key: run for run in self.engine.store.all()}, skipped

    def test_one_tick_starts_work_from_both_each_claimed_in_its_own_source(self):
        runs, skipped = self.start_ready()
        self.assertEqual((sorted(runs), skipped), (["gh:7", "md:dark-mode"], {}))
        self.assertEqual({run.branch for run in runs.values()}, {"workshop/gh-7", "workshop/md-dark-mode"})
        self.github["claim"].assert_called_once_with("7")
        self.github["get"].assert_called_with("7")
        self.assertTrue((self.intents / "claimed" / "dark-mode.md").exists())
        source = make_source("r", self.repo, {})
        source.finish("md:dark-mode")
        source.move("gh:7", "merged")
        self.assertTrue((self.intents / "done" / "dark-mode.md").exists())
        self.github["move"].assert_called_with("7", "merged")

    def test_a_note_goes_to_the_source_the_key_names(self):
        with mock.patch.object(GitHubSource, "note", create=True) as note:
            make_source("r", self.repo, {}).note("gh:7", "r/DE-1", "Text.")
        note.assert_called_once_with("7", "r/DE-1", "Text.")
        with self.assertRaises(ToolError):
            make_source("r", self.repo, {}).note("md:dark-mode", "r/DE-1", "Text.")

    def test_a_single_source_keeps_its_bare_keys(self):
        self.cfg["repos"]["r"] = self.repo = {"path": str(self.root), "source": "github"}
        runs, _ = self.start_ready()
        self.assertEqual([(run.key, run.branch) for run in runs.values()], [("7", "workshop/7")])

    def test_a_source_that_names_a_pipeline_runs_it_and_the_other_keeps_the_default(self):
        self.repo["sources"][1]["pipeline"] = "gated"
        runs, _ = self.start_ready()
        self.assertEqual(runs["md:dark-mode"].pipeline["name"], "gated")
        self.assertEqual(runs["gh:7"].pipeline["name"], "ticket")

    def test_a_source_that_fails_leaves_the_other_starting_and_says_why(self):
        self.github["ready"].side_effect = ToolError("no network")
        runs, skipped = self.start_ready()
        self.assertEqual((list(runs), skipped), (["md:dark-mode"], {"r/gh": "no network"}))

    def test_a_missing_folder_leaves_the_other_starting_and_says_why(self):
        self.repo["sources"][1]["intents"] = str(self.root / "gone")
        runs, skipped = self.start_ready()
        self.assertEqual(list(runs), ["gh:7"])
        self.assertIn("no folder at", skipped["r/md"])

    def test_a_source_that_fails_at_the_guard_holds_only_its_own_work_item(self):
        self.github["guard"].side_effect = ToolError("no network")
        runs, skipped = self.start_ready()
        self.assertEqual((list(runs), skipped), (["md:dark-mode"], {"r/gh:7": "no network"}))

    def test_the_board_keeps_a_failed_sources_last_list(self):
        store = self.engine.store
        with mock.patch("workshop.backlog.fetch", return_value=[]), mock.patch("workshop.backlog.github_repo", return_value=""):
            poll(self.cfg, store)
            self.github["backlog"].side_effect = ToolError("no network")
            (self.intents / "second.md").write_text("# Second\n")
            found = poll(self.cfg, store)["repos"]["r"]
        self.assertEqual(sorted(item["key"] for item in found["items"]), ["gh:7", "md:dark-mode", "md:second"])
        self.assertEqual(found["error"], "gh: no network")

    def test_doctor_checks_each_source_on_its_own(self):
        self.github["ready"].side_effect = ToolError("no network")
        results = source_checks("r", self.repo, {})
        self.assertEqual([(r.name, r.ok) for r in results], [("r source gh", False), ("r source md", True)])
        self.repo["sources"][1]["intents"] = str(self.root / "gone")
        self.assertFalse(source_checks("r", self.repo, {})[1].ok)

    def test_a_list_that_cant_be_used_says_why(self):
        both = self.repo | {"source": "github"}
        twice = self.repo | {"sources": [{"provider": "github"}, {"provider": "markdown", "prefix": "gh", "intents": "/x"}]}
        for repo, why in ((both, "not both"), (twice, "twice"), ({"sources": []}, "list of tables"), ({"sources": [{"provider": "sentry"}]}, "provider"), ({"sources": [{"provider": ["github"]}]}, "provider"), ({"sources": [{"provider": {}}]}, "provider"), ({"sources": [{"provider": "github", "prefix": "a-b"}]}, "prefix"), ({"sources": [{"provider": "markdown"}]}, "intents")):
            with self.subTest(why):
                self.assertIn(why, bad_sources("r", repo))
                self.assertIn(why, source_checks("r", repo, {})[0].detail)
        self.assertEqual(bad_sources("r", self.repo), "")

    def test_an_intents_that_is_not_a_string_is_refused_naming_it(self):
        for bad in (["a"], 5, {"a": "b"}, True):
            single = {"source": "markdown", "intents": bad}
            repo_wide = {"intents": bad, "sources": [{"provider": "markdown"}]}
            entry = {"sources": [{"provider": "github"}, {"provider": "markdown", "intents": bad}]}
            for repo, where in ((single, "repos.r.intents"), (repo_wide, "repos.r.intents"), (entry, "md's intents")):
                with self.subTest(repr(bad), where=where):
                    self.assertIn(where, bad_sources("r", repo))
        self.assertEqual(bad_sources("r", {"source": "markdown", "intents": "/x"}), "")

    def test_a_typed_key_is_found_in_its_source_and_words_go_to_the_first(self):
        with mock.patch.object(GitHubSource, "create", return_value="8") as create:
            for typed, key in (("gh:7", "gh:7"), ("md:dark-mode", "md:dark-mode"), ("dark-mode", "md:dark-mode"), ("Fix: the menu.", "gh:8")):
                with self.subTest(typed):
                    self.assertEqual(cli.find_work_item(self.engine, self.cfg, typed), ("r", key))
        create.assert_called_once()
        for typed, why in (("7", "gh:7"), ("md:nothing", "no intent file")):
            with self.subTest(typed), self.assertRaisesRegex(KeyError, why):
                cli.find_work_item(self.engine, self.cfg, typed)

    def test_a_blocked_work_item_stacks_on_its_blocker_in_the_same_source(self):
        self.repo["stack"] = True
        self.start_ready()
        below = self.engine.store.load("r", "gh:7")
        below.pr = "https://github.com/o/r/pull/1"
        self.engine.store.save(below)
        self.assertEqual(cli.stack_on(self.engine, self.repo, "r", "blocked by #7.", "gh:9").key, "gh:7")
        make_source("r", self.repo, {}).guard("gh:9", "gh:7")
        self.github["guard"].assert_called_with("9", "7")

    def test_preparing_asks_the_source_that_holds_the_work_item(self):
        prepare = PrepareSource(make_source("r", self.repo, {}), {})
        with mock.patch.object(GitHubSource, "tag") as tag:
            prepare.enqueue("prep-gh:7")
            prepare.enqueue("prep-md:dark-mode")  # a folder has no label to add
        tag.assert_called_once_with("7", "ai")
        self.assertEqual(prepare.queued(), ["gh:7", "md:dark-mode"])
        self.assertEqual(prepare.estimate_choices("prep-gh:7"), [])

    def test_quarantine_labels_the_work_item_in_its_own_source_and_a_folder_gets_none(self):
        runs, _ = self.start_ready()
        self.engine.quarantine_after = lambda _: 1
        with mock.patch.object(GitHubSource, "tag") as tag:
            for run in runs.values():
                self.engine.store.event(run, "stop", step="tasks", reason="It broke.")
                self.engine._maybe_quarantine(run)
        tag.assert_called_once_with("7", "ai-quarantined")
        self.assertEqual(sorted(e["key"] for e in self.engine.store.history() if e["type"] == "quarantined"), ["gh:7", "md:dark-mode"])

    def test_the_queue_isnt_read_while_a_source_cant_be(self):
        self.github["ready_now"].side_effect = ToolError("no network")
        with self.assertRaisesRegex(ToolError, "gh: no network"):
            PrepareSource(make_source("r", self.repo, {}), {}).queued()

    def test_a_handoff_takes_a_prefixed_key_only_where_a_repo_lists_sources(self):
        runs, _ = self.start_ready()
        source = PrepareSource(make_source("r", self.repo, {}), {})
        with mock.patch.object(GitHubSource, "hand_on", create=True) as hand_on:
            self.engine._hand_on(runs["gh:7"], source, ["gh:9 | Do the rest."])
        hand_on.assert_called_once_with("7", "9", "Do the rest.")
        with self.assertRaisesRegex(Park, "neither a work item key nor new"):
            self.engine._hand_on(runs["gh:7"], PrepareSource(mock.Mock(), {}), ["abc:12 | Do it."])

    def test_a_handoff_from_a_folder_names_a_file_there(self):
        runs, _ = self.start_ready()
        (self.intents / "other.md").write_text("# Other\n")
        source = PrepareSource(make_source("r", self.repo, {}), {})
        self.engine._hand_on(runs["md:dark-mode"], source, ["md:other | Do the rest."])
        self.assertIn("Do the rest.", (self.intents / "other.md").read_text())
        with self.assertRaisesRegex(Park, "neither a work item key nor new"):
            self.engine._hand_on(runs["md:dark-mode"], source, ["md:absent | Do it."])

    def test_list_shows_what_it_can_read_and_says_which_source_failed(self):
        self.github["ready"].side_effect = ToolError("no network")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli.show_list(self.cfg, False)
        self.assertEqual((out.getvalue(), err.getvalue()), ("r md:dark-mode\n", "r/gh: no network\n"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.show_list(self.cfg, True)
        self.assertEqual(json.loads(out.getvalue())["repos"]["r"], {"ready": ["md:dark-mode"], "error": "gh: no network"})

    def test_a_source_whose_held_work_items_cant_be_read_is_reported(self):
        self.github["held"].side_effect = ToolError("no network")
        self.assertEqual(queue_held(self.cfg), {"r/gh": "no network"})

    def test_releasing_a_quarantine_reads_the_label_of_the_work_items_own_source(self):
        runs, _ = self.start_ready()
        self.github["labels"].return_value = ["ai-quarantined"]
        with mock.patch.object(GitHubSource, "untag") as untag:
            for run in runs.values():
                self.engine._release_quarantine(run, "success")
        untag.assert_called_once_with("7", "ai-quarantined")
        self.assertEqual(sorted(e["key"] for e in self.engine.store.history() if e["type"] == "released"), ["gh:7", "md:dark-mode"])

    def jira_and_github(self):
        jira = {"base_url": "https://j.test", "email": "a@j.test", "token": "t"}
        return MultiSource("r", {"path": str(self.root), "sources": [{"provider": "github"}, {"provider": "jira"}]}, jira)

    def test_a_jira_work_items_estimate_and_follow_up_reach_jira_by_its_own_key(self):
        source = self.jira_and_github()
        with mock.patch.object(JiraSource, "estimate_choices", return_value=["S"]) as choices, mock.patch.object(JiraSource, "hand_on_new", return_value="AB-2") as new:
            self.assertEqual(PrepareSource(source, {}).estimate_choices("prep-jira:AB-1"), ["S"])
            self.assertEqual(source.hand_on_new("jira:AB-1", "", "t", "w", []), "jira:AB-2")
        choices.assert_called_once_with("AB-1")
        self.assertEqual(new.call_args.args[0], "AB-1")

    def test_a_jira_work_items_blockers_and_parts_come_back_with_its_prefix(self):
        source = self.jira_and_github()
        with mock.patch.object(JiraSource, "upstream", return_value=[("AB-2", "Do first")]) as upstream, mock.patch.object(JiraSource, "add_part", return_value="AB-3") as add_part:
            self.assertEqual(source.upstream("jira:AB-1"), [("jira:AB-2", "Do first")])
            self.assertEqual(source.add_part("jira:AB-1", "jira:AB-2", "t", "b"), "jira:AB-3")
        upstream.assert_called_once_with("AB-1")
        add_part.assert_called_once_with("AB-1", "AB-2", "t", "b")

    def test_a_jira_part_is_told_of_and_linked_by_its_own_key(self):
        source, told = self.jira_and_github(), []
        with mock.patch.object(JiraSource, "add_part", side_effect=lambda *args: sources.FILED("AB-3") or "AB-3"), mock.patch.object(JiraSource, "link_part") as link, sources.filing(told.append):
            source.add_part("jira:AB-1", "jira:AB-2", "t", "b")
            PrepareSource(source, {}).link_part("prep-jira:AB-1", "jira:AB-2", "jira:AB-3")
        self.assertEqual(told, ["jira:AB-3"])
        link.assert_called_once_with("AB-1", "AB-2", "AB-3")

    def test_status_and_title_calls_reach_the_work_items_source_by_its_own_key(self):
        source = self.jira_and_github()
        returns = {"at": True, "retitle": None, "take": None, "forward": None}
        jira = {name: mock.patch.object(JiraSource, name, return_value=value).start() for name, value in returns.items()}
        self.assertTrue(source.at("jira:AB-1", "queued"))
        with mock.patch.object(GitHubSource, "timeline", return_value=[{"to": "Done"}]) as timeline:  # only GitHub has one
            self.assertEqual(source.timeline("gh:7"), [{"to": "Done"}])
        timeline.assert_called_once_with("7")
        source.retitle("jira:AB-1", "New")
        source.take("jira:AB-1")
        source.forward("jira:AB-1", "merged")
        jira["at"].assert_called_once_with("AB-1", "queued")
        jira["retitle"].assert_called_once_with("AB-1", "New")
        jira["take"].assert_called_once_with("AB-1")
        jira["forward"].assert_called_once_with("AB-1", "merged")

    def test_a_sweep_that_cant_see_every_source_stops(self):
        sweep = SweepSource(make_source("r", self.repo, {}), "docs", [])
        self.github["backlog"].side_effect = ToolError("no network")
        with self.assertRaisesRegex(ToolError, "gh: no network"):
            sweep.get("sweep-docs-1")

    def test_a_sweep_sees_an_intent_file_closed_in_its_folder(self):
        sweep = SweepSource(make_source("r", self.repo, {}), "docs", [])
        sweep.close_work_item("md:dark-mode", "Done already.")
        self.assertTrue(sweep.filed_closed("md:dark-mode"))

    def test_a_sweep_files_into_the_source_the_repo_names_and_not_the_first(self):
        self.github["create"] = mock.patch.object(GitHubSource, "create", return_value="9", create=True).start()
        into = SweepSource(make_source("r", self.repo, {}), "docs", [], "md")
        self.assertEqual(into.create("Add search", "Why."), "md:add-search")
        self.assertIn("Proposed by workshop's docs sweep.", (self.intents / "held" / "add-search.md").read_text())
        self.github["create"].assert_not_called()
        self.assertEqual(SweepSource(make_source("r", self.repo, {}), "docs", []).create("Other", "Why."), "gh:9")

    def test_the_repos_sweep_into_setting_decides_where_a_sweep_files(self):
        from workshop.launch import source_for
        self.github["create"] = mock.patch.object(GitHubSource, "create", return_value="9", create=True).start()
        run = mock.Mock(repo="r", sweeping="docs", preparing=False)
        into = source_for({"repos": {"r": self.repo | {"sweep_into": "md"}}})(run)
        self.assertEqual(into.create("Add search", "Why."), "md:add-search")
        self.github["create"].assert_not_called()
        self.assertEqual(source_for(self.cfg)(run).create("Other", "Why."), "gh:9")

    def test_a_sweep_proposal_in_the_inbox_waits_until_moved(self):
        sweep = SweepSource(make_source("r", self.repo, {}), "docs", [], "md")
        self.assertEqual(sweep.create("Add search", "Why."), "md:add-search")
        self.assertTrue((self.intents / "held" / "add-search.md").exists())
        self.assertFalse((self.intents / "add-search.md").exists())
        runs, _ = self.start_ready()
        self.assertEqual(sorted(runs), ["gh:7", "md:dark-mode"])  # a tick leaves it alone
        self.assertIn("- md:add-search: Add search\n", sweep.get("sweep-docs-1").body)  # and it isn't proposed again
        sweep.create("Add search", "Again.")
        self.assertTrue((self.intents / "held" / "add-search-2.md").exists())  # nor overwritten
        (self.intents / "held" / "add-search.md").rename(self.intents / "add-search.md")
        runs, _ = self.start_ready()
        self.assertIn("md:add-search", runs)

    def test_a_held_proposal_moved_to_closed_reads_as_closed(self):
        sweep = SweepSource(make_source("r", self.repo, {}), "docs", [], "md")
        key = sweep.create("Add search", "Why.")
        sweep.close_work_item(key, "No.")
        self.assertTrue(sweep.filed_closed(key))

    def test_a_sweep_in_a_repo_with_one_markdown_source_holds_its_proposal(self):
        single = {"path": str(self.root), "source": "markdown", "intents": str(self.intents)}
        sweep = SweepSource(make_source("r", single, {}), "docs", [])
        key = sweep.create("Add search", "Why.")
        self.assertEqual(key, "add-search")
        self.assertTrue((self.intents / "held" / "add-search.md").exists())
        self.assertEqual(make_source("r", single, {}).ready(), ["dark-mode"])
        (self.intents / "held" / "add-search.md").rename(self.intents / "add-search.md")
        self.assertEqual(make_source("r", single, {}).ready(), ["add-search", "dark-mode"])

    def test_a_comment_on_a_held_proposal_is_left_alone_and_doesnt_stop_the_sweep(self):
        sweep = SweepSource(make_source("r", self.repo, {}), "docs", [], "md")
        key = sweep.create("Add search", "Why.")
        self.assertFalse((self.intents / "claimed").exists())
        self.assertEqual(sweep.out_of_reach(key), "it's held for you to triage")

    def test_queueing_a_held_proposal_by_its_key_releases_it_to_be_built(self):
        from workshop.sources import PrepareSource
        source = make_source("r", self.repo, {})
        key = SweepSource(source, "docs", [], "md").create("Add search", "Why.")
        PrepareSource(source, {}).enqueue(key)
        self.assertTrue((self.intents / "add-search.md").exists())
        self.assertIn("md:add-search", source.ready())

    def test_starting_a_held_proposal_by_its_key_builds_it(self):
        source = make_source("r", self.repo, {})
        key = SweepSource(source, "docs", [], "md").create("Add search", "Why.")
        source.claim(key)
        self.assertTrue((self.intents / "claimed" / "add-search.md").exists())
        self.assertFalse((self.intents / "held" / "add-search.md").exists())

    def test_a_tick_claims_your_intent_and_keeps_a_held_proposal_of_the_same_name(self):
        (self.intents / "held").mkdir()
        (self.intents / "held" / "add-search.md").write_text("SWEEP text.")
        (self.intents / "add-search.md").write_text("MINE, edited.")
        self.start_ready()
        self.assertEqual((self.intents / "claimed" / "add-search.md").read_text(), "MINE, edited.")
        self.assertEqual((self.intents / "held" / "add-search.md").read_text(), "SWEEP text.")

    def test_restarting_a_claimed_intent_keeps_it_and_a_held_proposal_of_the_same_name(self):
        (self.intents / "held").mkdir()
        (self.intents / "held" / "add-search.md").write_text("SWEEP text.")
        (self.intents / "add-search.md").write_text("MINE, edited.")
        self.start_ready()
        make_source("r", self.repo, {}).claim("md:add-search")  # what start --restart does
        self.assertEqual((self.intents / "claimed" / "add-search.md").read_text(), "MINE, edited.")
        self.assertEqual((self.intents / "held" / "add-search.md").read_text(), "SWEEP text.")
        self.assertFalse((self.intents / "add-search.md").exists())

    def test_queueing_a_key_with_a_held_proposal_beside_your_intent_refuses_and_changes_nothing(self):
        from workshop.sources import PrepareSource
        (self.intents / "held").mkdir()
        (self.intents / "held" / "add-search.md").write_text("SWEEP text.")
        (self.intents / "add-search.md").write_text("MINE, edited.")
        with self.assertRaises(ToolError) as caught:
            PrepareSource(make_source("r", self.repo, {}), {}).enqueue("md:add-search")
        self.assertIn(str(self.intents / "held" / "add-search.md"), str(caught.exception))
        self.assertIn(str(self.intents / "add-search.md"), str(caught.exception))
        self.assertEqual((self.intents / "held" / "add-search.md").read_text(), "SWEEP text.")
        self.assertEqual((self.intents / "add-search.md").read_text(), "MINE, edited.")

    def test_prepare_still_files_ready_work_into_the_inbox(self):
        make_source("r", self.repo, {}).create("Add search", "Why.", into="md")
        self.assertTrue((self.intents / "add-search.md").exists())

    def test_a_sweeps_brief_lists_both_sources_with_queued_items_marked(self):
        self.github["backlog"].return_value = [Item("7", "Seven", ["ai"], True), Item("8", "Eight", [], False)]
        brief = SweepSource(make_source("r", self.repo, {}), "docs", [], "md").get("sweep-docs-1").body
        self.assertIn("- gh:7: Seven (queued)\n- gh:8: Eight\n- md:dark-mode: Dark mode (queued)", brief)

    def test_a_queued_item_in_the_brief_is_still_out_of_reach(self):
        self.assertEqual(SweepSource(make_source("r", self.repo, {}), "docs", []).out_of_reach("md:dark-mode"), "it's queued")

    def test_a_title_that_matches_an_intent_doesnt_overwrite_it(self):
        source = make_source("r", self.repo, {})
        source.create = lambda title, body, create=source.create: create(title, body, into="md")
        (self.intents / "claimed").mkdir()
        (self.intents / "claimed" / "old.md").write_text("# Old\n")
        made = [source.create("Dark mode", "New."), source.create("Dark mode", "Again."), source.create("Old", "x")]
        self.assertEqual(made, ["md:dark-mode-2", "md:dark-mode-3", "md:old-2"])
        self.assertEqual((self.intents / "dark-mode.md").read_text(), "# Dark mode\n\nAdd it.\n")

    def test_sweep_into_must_name_a_source_of_a_repo_with_several(self):
        for repo, why in ((self.repo | {"sweep_into": "nope"}, "sweep_into must be one of"), ({"path": "/x", "source": "github", "sweep_into": "gh"}, "sweep_into needs sources")):
            with self.subTest(why):
                self.assertIn(why, bad_sources("r", repo))
                self.assertIn(why, source_checks("r", repo, {})[0].detail)
        self.assertEqual(bad_sources("r", self.repo | {"sweep_into": "md"}), "")


if __name__ == "__main__":
    unittest.main()
