import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_patch import cli_patch  # noqa: E402
from fakes import Case, FakeSource, FakeTickets  # noqa: E402
from workshop import launch as cli  # noqa: E402
from workshop.boardview import doing  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.profiles import analysis  # noqa: E402
from workshop.sources import CommandSource, GitHubSource, PrepareSource  # noqa: E402

REPORT = "### Summary\n\nThe cache is never read.\n\n## Findings\n\nAll of it.\n\n## Where this goes\n\nOne place is enough.\n\n- slite: Data/Caching, for the team\n\nVERDICT: READY\n"


class Cells(unittest.TestCase):
    def test_each_size_builds_the_analysis_steps_with_nothing_inserted(self):
        for size in ("S", "M", "L", ""):
            name, _, pipeline = analysis(size)
            self.assertEqual([s["id"] for s in pipeline["steps"]], ["tasks", "investigate", "write-up", "report-review", "approve"])
            self.assertEqual(pipeline["name"], "analysis")
        self.assertEqual(name, "analysis-M")

    def test_a_small_ticket_plans_and_writes_on_sonnet(self):
        steps = {s["id"]: s for s in analysis("S")[2]["steps"]}
        self.assertEqual((steps["tasks"]["model"], steps["write-up"]["model"], steps["tasks"]["prompt"]), ("sonnet", "sonnet", "analysis-tasks.md"))


class Label(unittest.TestCase):
    def test_the_label_can_be_renamed_in_backlog(self):
        tickets = FakeTickets()
        tickets.labelled = ["deep-dive"]
        tickets.labels = lambda key: ["deep-dive"]
        self.assertTrue(PrepareSource(tickets, {"analysis": "deep-dive"}).analysis("prep-7"))
        self.assertFalse(PrepareSource(tickets, {}).analysis("prep-7"))

    def test_an_analysis_ticket_runs_its_own_cell_and_investigate_gets_the_repos_connectors(self):
        engine = mock.Mock()
        engine.store.sized.return_value = "S"
        with cli_patch("make_source") as tickets, cli_patch("prepare_source") as prepared:
            tickets.return_value.guard.return_value = ""
            prepared.return_value.analysis.return_value = True
            cli.begin(engine, {"repos": {"r": {"path": "/x", "pipeline": "ticket", "stack": True, "analysis_mcp": ["https://api.slite.com/mcp"]}}, "review": {"copilot": True}}, "r", "7")
        steps = {s["id"]: s for s in engine.start.call_args.args[4]["steps"]}
        self.assertEqual(list(steps)[:3], ["tasks", "investigate", "write-up"])
        self.assertEqual(steps["investigate"]["mcp"], ["https://api.slite.com/mcp"])
        self.assertNotIn("mcp", steps["tasks"])
        self.assertEqual(engine.store.event.call_args.kwargs["cell"], "analysis-S")
        tickets.return_value.guard.assert_not_called()  # never stacked on a blocker's PR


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
        return self.engine.approve(run, places) if run.status == "waiting" else run


class Run(Analysing):
    def test_it_posts_the_report_moves_the_ticket_to_done_and_lands_with_no_pr(self):
        run = self.through(self.start())
        self.assertEqual((run.status, run.landed, run.pr, self.tools.created), ("done", "done", "", 0))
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
        self.assertEqual(run.status, "parked")
        self.assertIn("Attaching report.md", run.reason)
        self.assertNotIn("done", self.source.moves)

    def test_a_long_report_is_cut_short_in_the_comment(self):
        run = self.through(self.start(), "### Summary\n\nShort.\n\n## Detail\n\n" + "x" * 70000 + "\n\nVERDICT: READY\n")
        self.assertLess(len(self.source.reports[-1]), 65536)
        self.assertIn("Cut short here", self.source.reports[-1])
        self.assertEqual(run.landed, "done")



class Gate(Analysing):
    def test_the_gate_shows_the_summary_and_places_and_tells_the_ticket_only_that_it_waits(self):
        run = self.to_gate(self.start())
        self.assertEqual((run.status, run.current["id"]), ("waiting", "approve"))
        self.assertIn("The cache is never read.", run.reason)
        self.assertIn("- slite: Data/Caching, for the team", run.reason)
        self.assertIn("report.md", run.reason)
        self.assertNotIn("The cache is never read.", self.source.reports[-1])
        self.assertEqual(doing(run), "review")
        self.assertNotIn("One place is enough.", run.reason.partition("Where it goes:")[2])
        self.assertIn("`places:`", self.engine.choices(run)[1])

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
        self.engine.reject(other, "Places: confluence: ENG/Cache; slite: Data")  # typed on the board
        self.assertEqual((self.engine.store.files(other) / "places.md").read_text(), "confluence: ENG/Cache\nslite: Data\n")
        placed = [e for e in self.engine.store.events(other) if e["type"] == "placed"]
        self.assertEqual((placed[0]["places"], placed[0]["changed"]), (["confluence: ENG/Cache", "slite: Data"], True))

    def test_a_no_sends_the_report_back_to_write_up(self):
        run = self.engine.reject(self.to_gate(self.start()), "Say what it costs")
        self.assertEqual((run.status, run.current["id"]), ("running", "write-up"))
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

if __name__ == "__main__":
    unittest.main()
