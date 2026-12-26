import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_patch import cli_patch  # noqa: E402
from fakes import Case, FakeSource, FakeWorkItems  # noqa: E402
from workshop import launch as cli  # noqa: E402
from workshop.boardview import doing  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.profiles import analysis  # noqa: E402
from workshop.publishers import publishers, warnings  # noqa: E402
from workshop.tools import agent_settings, launch_profile, with_launch  # noqa: E402
from workshop.sources import CommandSource, GitHubSource, PrepareSource, WorkItem  # noqa: E402

REPORT = "### Summary\n\nThe cache is never read.\n\n## Findings\n\nAll of it.\n\n## Where this goes\n\nOne place is enough.\n\n- slite: Data/Caching, for the team\n\nVERDICT: READY\n"


class Cells(unittest.TestCase):
    def test_each_size_builds_the_analysis_steps_with_nothing_inserted(self):
        for size in ("S", "M", "L", ""):
            name, _, pipeline = analysis(size)
            self.assertEqual([s["id"] for s in pipeline["steps"]], ["tasks", "investigate", "write-up", "report-review", "approve"])
            self.assertEqual(pipeline["name"], "analysis")
        self.assertEqual(name, "analysis-M")

    def test_a_small_work_item_plans_and_writes_on_sonnet(self):
        steps = {s["id"]: s for s in analysis("S")[2]["steps"]}
        self.assertEqual((steps["tasks"]["model"], steps["write-up"]["model"], steps["tasks"]["prompt"]), ("sonnet", "sonnet", "analysis-tasks.md"))


class Label(unittest.TestCase):
    def test_the_label_can_be_renamed_in_backlog(self):
        work_items = FakeWorkItems()
        work_items.labelled = ["deep-dive"]
        work_items.labels = lambda key: ["deep-dive"]
        self.assertTrue(PrepareSource(work_items, {"analysis": "deep-dive"}).analysis("prep-7"))
        self.assertFalse(PrepareSource(work_items, {}).analysis("prep-7"))

    def test_an_analysis_work_item_runs_its_own_cell_and_investigate_gets_the_repos_connectors(self):
        engine = mock.Mock()
        engine.store.sized.return_value = "S"
        with cli_patch("make_source") as work_items, cli_patch("prepare_source") as prepared:
            work_items.return_value.guard.return_value = ""
            prepared.return_value.analysis.return_value = True
            cli.begin(engine, {"repos": {"r": {"path": "/x", "pipeline": "ticket", "stack": True, "analysis_mcp": ["https://api.slite.com/mcp"], "analysis_deny": {"https://api.slite.com/mcp": ["mcp__slite__create-note"], "other": ["mcp__other__x"]}, "analysis_deny_commands": ["Bash(gh pr merge:*)"]}}, "review": {"copilot": True}}, "r", "7")
        steps = {s["id"]: s for s in engine.start.call_args.args[4]["steps"]}
        self.assertEqual(list(steps)[:3], ["tasks", "investigate", "write-up"])
        self.assertEqual(steps["investigate"]["mcp"], ["https://api.slite.com/mcp"])
        self.assertNotIn("mcp", steps["tasks"])
        self.assertEqual(steps["investigate"]["deny"], ["mcp__slite__create-note", "Bash(gh pr merge:*)"])
        launched = launch_profile(steps["investigate"], Path("/x"), skills=False)
        self.assertIn("mcp__slite__create-note", with_launch(agent_settings(Path("/x"), steps["investigate"]["mcp"]), launched)["permissions"]["deny"])
        self.assertEqual(engine.store.event.call_args.kwargs["cell"], "analysis-S")
        work_items.return_value.guard.assert_not_called()  # never stacked on a blocker's PR


class Moves(unittest.TestCase):
    def test_done_closes_a_github_issue(self):
        calls = []
        with mock.patch("workshop.sources.run_json", return_value={"labels": [{"name": "ai-working"}]}), mock.patch("workshop.sources.run", lambda *argv, cwd=None: calls.append(argv) or ""):
            GitHubSource(Path("/r"), "ai").move("3", "done")
        self.assertIn(("gh", "issue", "edit", "3", "--add-label", "ai-done", "--remove-label", "ai-working"), calls)
        self.assertEqual(calls[-1], ("gh", "issue", "close", "3"))

    def test_done_closes_a_command_sources_item(self):
        source = CommandSource("r", "cmd", ["/bin/true"], trusted=True)
        with mock.patch.object(source, "_call") as call:
            source.move("err-1", "done")
        call.assert_called_once_with("close", "err-1")


class FakeJira(FakeSource):
    """A source that takes attachments, as Jira's does."""

    def __init__(self, fails=False):
        FakeSource.__init__(self)
        self.attached, self.fails = [], fails

    def attach(self, key, name, text):
        if self.fails:
            raise OSError("down")
        self.attached.append((key, name, text))


class Analysing(Case):
    def setUp(self):
        super().setUp()
        script = self.root / "post"
        script.write_text('#!/bin/sh\nread path\necho "posting $path"\necho "https://wiki.test/$WORKSHOP_PLACE"\n', encoding="utf-8")
        script.chmod(0o755)
        self.engine.publishers = {name: {"name": name, "command": [str(script)]} for name in ("wiki", "confluence")}
        self.engine.publishers["slite"] = {"name": "slite", "agent": "Post it as a doc.", "tools": ["mcp__slite__create-note"]}

        def agent(prompt, model, tools, **how):
            self.tools.asked.append({"tools": tools, "prompt": prompt, **how})
            return {"result": "Posted it.\nhttps://slite.test/doc/1", "model": model, "models": [model], "turns": 3, "tokens_in": 10, "tokens_out": 2, "minutes": 0.5, "usd": 0.2}

        self.tools.claude = agent

    def start(self):
        return self.start_as("DE-1")

    def start_as(self, key):
        return self.engine.start("repo", key, self.root, "main", load("analysis"), self.source)

    def step(self, run, name, text):
        (self.engine.store.files(run) / ("report.md" if name == "write-up" else f"{name}.md")).write_text(text, encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def to_gate(self, run, report=REPORT):
        for name, text in (("tasks", "## Done when\n\n- one\n\nVERDICT: READY\n"), ("investigate", "Notes.\n\nVERDICT: DONE\n"), ("write-up", report), ("report-review", "## Findings\n\nNone.\n\nVERDICT: PASS\n")):
            run = self.step(run, name, text)
        return run

    def through(self, run, report=REPORT, places=""):
        run = self.to_gate(run, report)
        return self.engine.approve(run, places) if run.stands == "wait" else run


class Run(Analysing):
    def test_it_posts_the_report_moves_the_work_item_to_done_and_lands_with_no_pr(self):
        run = self.through(self.start())
        self.assertEqual((run.stands, run.landed, run.pr, self.tools.created), ("finished", "done", "", 0))
        self.assertIn("The cache is never read.", self.source.reports[-1])
        self.assertIn("<details>", self.source.reports[-1])
        self.assertNotIn("VERDICT", self.source.reports[-1])
        self.assertNotIn("Where this goes", self.source.reports[-1])
        self.assertEqual(self.source.moves[-1], "done")
        self.assertEqual(self.source.finished, ["DE-1"])
        finished = [e for e in self.engine.store.events(run) if e["type"] == "finished"]
        self.assertEqual((finished[0]["pr"], finished[0]["pipeline"]), ("", "analysis"))
        self.assertEqual(run.worktree, "")  # tidied, as a sweep's is

    def test_jira_gets_the_summary_as_a_comment_and_the_report_attached(self):
        self.source = FakeJira()
        run = self.through(self.start())
        self.assertEqual(self.source.attached, [("DE-1", "report.md", "### Summary\n\nThe cache is never read.\n\n## Findings\n\nAll of it.\n")])
        self.assertIn("The cache is never read.", self.source.reports[-1])
        self.assertIn("attachment report.md", self.source.reports[-1])
        self.assertNotIn("## Findings", self.source.reports[-1])
        self.assertEqual(run.landed, "done")

    def test_a_failed_attachment_stops_the_run_before_anything_is_posted(self):
        self.source = FakeJira(fails=True)
        run = self.through(self.start())
        self.assertEqual(run.stands, "stop")
        self.assertIn("Attaching report.md", run.reason)
        self.assertNotIn("done", self.source.moves)

    def test_a_long_report_is_cut_short_in_the_comment(self):
        run = self.through(self.start(), "### Summary\n\nShort.\n\n## Detail\n\n" + "x" * 70000 + "\n\nVERDICT: READY\n")
        self.assertLess(len(self.source.reports[-1]), 65536)
        self.assertIn("Cut short here", self.source.reports[-1])
        self.assertEqual(run.landed, "done")



class Gate(Analysing):
    def test_the_gate_shows_the_summary_and_places_and_tells_the_work_item_only_that_it_waits(self):
        run = self.to_gate(self.start())
        self.assertEqual((run.stands, run.current["id"]), ("wait", "approve"))
        self.assertIn("The cache is never read.", run.reason)
        self.assertIn("- slite: Data/Caching, for the team", run.reason)
        self.assertIn("report.md", run.reason)
        self.assertNotIn("The cache is never read.", self.source.reports[-1])
        self.assertEqual(doing(run), "review")
        self.assertNotIn("One place is enough.", run.reason.partition("Where it goes:")[2])
        self.assertIn("`places:`", self.engine.choices(run)[1])

    def test_the_gate_names_the_work_item_of_the_report(self):
        self.source.get = lambda key: WorkItem(key, "Title", "Body", url="https://tracker.test/DE-1")
        run = self.to_gate(self.start())
        self.assertIn("\nWork item: https://tracker.test/DE-1\n", run.reason)

    def test_the_board_card_names_the_report_and_lists_its_summary_and_places(self):
        from workshop.board import Board
        run = self.to_gate(self.start())
        board = Board(self.engine, {"repos": {}}, lambda: 500.0)
        [card] = board.cards(run)
        self.assertIn("report.md", card.question)
        self.assertIn("`places:`", card.typed)
        name, shown = board.stop_report(run)  # drawn above the card
        self.assertEqual(name, "report.md")
        self.assertIn("The cache is never read.", shown)
        self.assertIn("- slite: Data/Caching, for the team", shown)

    def test_a_go_keeps_the_proposed_places_and_another_answer_replaces_them(self):
        run = self.through(self.start())
        self.assertEqual((self.engine.store.files(run) / "places.md").read_text(), "slite: Data/Caching, for the team\n")
        self.assertEqual(run.landed, "done")
        other = self.to_gate(self.start_as("DE-2"))
        self.engine.approve(other, "Places: confluence: ENG/Cache; slite: Data")  # typed on the board
        self.assertEqual((self.engine.store.files(other) / "places.md").read_text(), "confluence: ENG/Cache\nslite: Data\n")
        placed = [e for e in self.engine.store.events(other) if e["type"] == "placed"]
        self.assertEqual((placed[0]["places"], placed[0]["changed"]), (["confluence: ENG/Cache", "slite: Data"], True))

    def test_a_no_sends_the_report_back_to_write_up(self):
        run = self.engine.reject(self.to_gate(self.start()), "Say what it costs")
        self.assertEqual((run.stands, run.current["id"]), ("working", "write-up"))
        self.assertIn("The report goes back to you", self.tools.prompts[-1][1])
        self.assertIn("feedback.md", self.tools.prompts[-1][1])
        self.assertIn("Say what it costs", (self.engine.store.files(run) / "feedback.md").read_text())

    def test_a_review_that_wants_changes_sends_it_back_and_reads_the_new_report(self):
        run = self.start()
        for name, text in (("tasks", "VERDICT: READY\n"), ("investigate", "VERDICT: DONE\n"), ("write-up", REPORT), ("report-review", "### F1: no source\n\nVERDICT: CHANGES_NEEDED\n")):
            run = self.step(run, name, text)
        self.assertEqual(run.current["id"], "write-up")
        run = self.step(run, "write-up", REPORT.replace("never read", "read once"))
        self.assertEqual((run.current["id"], run.phase), ("report-review", "prompted"))


class Config(unittest.TestCase):
    def test_a_publisher_is_a_command_or_an_agent_with_tools(self):
        found, bad = publishers({"publishers": [
            {"name": "wiki", "command": ["~/bin/post-wiki"]},
            {"name": "slite", "agent": "Post it as a doc.", "tools": ["mcp__slite__create-note"]},
            {"name": "both", "command": ["/bin/x"], "agent": "Post it."},
            {"name": "bare", "agent": "Post it."},
            {"name": "near", "command": ["bin/x"]},
            {"name": "wiki", "command": ["/bin/y"]},
        ]})
        self.assertEqual(list(found), ["wiki", "slite"])
        self.assertEqual(set(bad), {"both", "bare", "near", "wiki"})

    def test_doctor_warns_of_an_analysis_connector_with_no_writes_blocked(self):
        from workshop.doctor import analysis_connectors
        found = analysis_connectors("r", {"analysis_mcp": ["slite", "jira", "powerbi"], "analysis_deny": {"slite": ["mcp__slite__create-note"], "powerbi": []}})
        self.assertEqual([(r.ok, r.note.startswith("warning:")) for r in found], [(True, False), (True, True), (True, False)])

    def test_doctor_warns_of_tools_that_can_delete_and_a_command_that_isnt_there(self):
        self.assertIn("can delete: mcp__slite__delete-note", warnings({"name": "s", "agent": "x", "tools": ["mcp__slite__create-note", "mcp__slite__delete-note"]}))
        self.assertIn("isn't there", warnings({"name": "w", "command": ["/no/such/post"]}))


class Publish(Analysing):
    def test_each_place_logs_a_link_and_the_work_item_comment_lists_them_all(self):
        run = self.through(self.start(), places="wiki: Eng\nslite: Data")
        links = json.loads((self.engine.store.files(run) / "links.json").read_text())
        self.assertEqual([(found["publisher"], found["link"]) for found in links], [("wiki", "https://wiki.test/Eng"), ("slite", "https://slite.test/doc/1")])
        comment = self.source.reports[-1]
        self.assertIn("- wiki: Eng: https://wiki.test/Eng", comment)
        self.assertIn("- slite: Data: https://slite.test/doc/1", comment)
        events = self.engine.store.events(run)
        self.assertEqual(len([e for e in events if e["type"] == "published"]), 2)
        self.assertEqual([e["usd"] for e in events if e["type"] == "spent" and e["step"] == "publish"], [0.2])
        self.assertEqual(self.tools.asked[-1]["tools"], ["mcp__slite__create-note"])
        self.assertEqual(self.tools.asked[-1]["tags"], {"repo": run.repo, "ticket": run.key, "step": "publish"})
        self.assertIn("The cache is never read.", self.tools.asked[-1]["prompt"])
        self.assertNotIn("VERDICT", self.tools.asked[-1]["prompt"])
        self.assertEqual(run.landed, "done")

    def test_a_plain_go_posts_to_the_places_the_report_proposed(self):
        run = self.through(self.start(), REPORT.replace("slite: Data/Caching, for the team", "wiki: Data/Caching"))
        self.assertIn("- wiki: Data/Caching: https://wiki.test/Data/Caching", self.source.reports[-1])
        self.assertEqual(run.landed, "done")

    def test_a_place_with_no_publisher_is_refused_at_the_gate(self):
        run = self.to_gate(self.start())
        with self.assertRaisesRegex(KeyError, "No publisher is set up for nowhere: x"):
            self.engine.approve(run, "nowhere: x")
        self.assertEqual(self.engine.approve(run, "none").landed, "done")
        self.assertNotIn("Posted to", self.source.reports[-1])

    def test_a_place_changed_at_the_gate_changes_where_it_posts(self):
        run = self.through(self.start(), places="wiki: Other")
        self.assertIn("https://wiki.test/Other", self.source.reports[-1])

    def test_a_failed_publisher_stops_the_run_and_a_retry_posts_only_the_rest(self):
        good = self.engine.publishers["wiki"]
        self.engine.publishers["wiki"] = {"name": "wiki", "command": ["/no/such/post"]}
        run = self.through(self.start(), places="slite: Data\nwiki: Eng")
        self.assertEqual(run.stands, "stop")
        self.assertIn("Publishing to wiki: Eng failed", run.reason)
        self.engine.publishers["wiki"] = good
        run = self.engine.retry(run)
        published = [e["place"] for e in self.engine.store.events(run) if e["type"] == "published"]
        self.assertEqual(published, ["slite: Data", "wiki: Eng"])
        self.assertEqual(run.landed, "done")

if __name__ == "__main__":
    unittest.main()
