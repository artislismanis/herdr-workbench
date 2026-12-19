import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_patch import cli_patch  # noqa: E402
from fakes import Case, FakeSource, FakeTickets  # noqa: E402
from workshop import launch as cli  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.profiles import analysis  # noqa: E402
from workshop.sources import CommandSource, GitHubSource, PrepareSource  # noqa: E402

REPORT = "### Summary\n\nThe cache is never read.\n\n## Findings\n\nAll of it.\n\nVERDICT: READY\n"


class Cells(unittest.TestCase):
    def test_each_size_builds_the_analysis_steps_with_nothing_inserted(self):
        for size in ("S", "M", "L", ""):
            name, _, pipeline = analysis(size)
            self.assertEqual([s["id"] for s in pipeline["steps"]], ["tasks", "investigate", "write-up"])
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
        self.assertEqual(list(steps), ["tasks", "investigate", "write-up"])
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


class Run(Case):
    def start(self):
        return self.engine.start("repo", "DE-1", self.root, "main", load("analysis"), self.source)

    def through(self, run, report=REPORT):
        files = self.engine.store.files(run)
        for step, text in (("tasks", "## Done when\n\n- one\n\nVERDICT: READY\n"), ("investigate", "Notes.\n\nVERDICT: DONE\n"), ("write-up", report)):
            (files / ("report.md" if step == "write-up" else f"{step}.md")).write_text(text, encoding="utf-8")
            self.tools.statuses[run.step_agent or run.agent] = "idle"
            run = self.engine.advance(run)
        return run

    def test_it_posts_the_report_moves_the_ticket_to_done_and_lands_with_no_pr(self):
        run = self.through(self.start())
        self.assertEqual((run.status, run.landed, run.pr, self.tools.created), ("done", "done", "", 0))
        self.assertIn("The cache is never read.", self.source.reports[-1])
        self.assertIn("<details>", self.source.reports[-1])
        self.assertNotIn("VERDICT", self.source.reports[-1])
        self.assertEqual(self.source.moves[-1], "done")
        self.assertEqual(self.source.finished, ["DE-1"])
        finished = [e for e in self.engine.store.events(run) if e["type"] == "finished"]
        self.assertEqual((finished[0]["pr"], finished[0]["pipeline"]), ("", "analysis"))
        self.assertEqual(run.worktree, "")  # tidied, as a sweep's is

    def test_jira_gets_the_summary_as_a_comment_and_the_report_attached(self):
        self.source = FakeJira()
        run = self.through(self.start())
        self.assertEqual(self.source.attached, [("DE-1", "report.md", REPORT.replace("\n\nVERDICT: READY", ""))])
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


if __name__ == "__main__":
    unittest.main()
