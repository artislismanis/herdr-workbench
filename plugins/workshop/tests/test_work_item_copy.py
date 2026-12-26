"""A run keeps its work item in ticket.json, and its steps read that instead of the source."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from fakes import Case
from workshop import launch, sources
from workshop.shell import ToolError
from workshop.sources import WorkItem


class WorkItemCopy(Case):
    def setUp(self):
        super().setUp()
        self.source.__class__ = type("Tracker", (type(self.source),), {"upstream": lambda source, key: [("DE-0", "Rows are sorted.")]})
        self.says("The first words.")

    def says(self, body):
        self.source.get = mock.Mock(side_effect=lambda key: WorkItem(key, "Sum it", body))

    def refuses(self):
        self.source.get = mock.Mock(side_effect=ToolError("no answer"))

    def both(self):
        return [(self.kept() / name).read_text(encoding="utf-8") for name in ("work-item.md", "ticket.json")]

    def test_a_run_goes_from_tasks_to_its_draft_pr_with_every_later_read_refused(self):
        run = self.start()
        for text in self.both():
            self.assertIn("Rows are sorted.", text)
        self.refuses()
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertTrue(run.pr, run.reason)
        self.assertEqual(self.tools.created_with[0], "DE-1: Sum it")
        self.source.get.assert_not_called()

    def test_a_missing_or_damaged_copy_is_read_once_and_saved(self):
        run = self.start()
        for damage in (None, "{", "[]", '{"ticket": {"key": "DE-1"}, "decided": []}', '{"ticket": {"key": "DE-1", "title": "T", "body": null}, "decided": []}'):
            with self.subTest(damage):
                (self.kept() / "ticket.json").unlink()
                if damage is not None:
                    (self.kept() / "ticket.json").write_text(damage, encoding="utf-8")
                self.source.get.reset_mock()
                self.engine._write_work_item(run)
                self.engine._report_gate(run)
                self.source.get.assert_called_once_with("DE-1")

    def test_a_restart_a_rethink_and_a_send_back_read_it_again_or_change_nothing(self):
        run = self.start()
        for name, act in (
            ("restart", lambda run: self.engine.start("repo", "DE-1", self.root, "main", run.pipeline, self.source, restart=True)),
            ("rethink", self.engine.rethink),
            ("send-back", lambda run: self.engine.retry(run, "Plan it again", to="tasks")),
        ):
            with self.subTest(name):
                run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
                run.stands = "stop"
                self.engine.save(run)
                before = self.both()
                self.refuses()
                self.assertRaises(ToolError, act, run)
                self.assertEqual(self.both(), before)
                self.says(f"Edited before the {name}.")
                run = act(self.engine.store.load("repo", "DE-1"))
                for text in self.both():
                    self.assertIn(f"Edited before the {name}.", text)

    def test_a_new_run_never_takes_the_copy_of_one_that_is_gone(self):
        (self.kept() / "ticket.json").write_text('{"ticket": {"key": "DE-1", "title": "Old", "body": "Old."}, "decided": []}', encoding="utf-8")
        self.start()
        self.assertIn("The first words.", self.both()[0])

    def test_release_steps_come_from_the_live_work_item(self):
        run = self.start()
        self.says("## Release steps\n\n- Refresh the data\n")
        self.assertEqual(self.engine._release_steps(run, {})[0], ["- Refresh the data"])
        self.assertNotIn("Refresh", self.both()[1])

    def test_a_second_ai_review_and_a_second_check_read_the_copy_of_their_delivery(self):
        cfg, delivery = {"repos": {"repo": {"path": str(self.root)}}}, self.start()
        delivery.pr = "https://github.com/o/r/pull/9"
        self.engine.save(delivery)
        self.engine.source_for = launch.source_for(cfg)
        self.refuses()
        with (
            mock.patch.multiple(launch, state_root=lambda: self.engine.store.root, make_source=lambda *args: self.source, repo_of=lambda *args: ("repo", "9")),
            mock.patch.multiple(sources.PullRequestSource, details=lambda *args: {"baseRefName": "main"}, guard=lambda *args: "", claim=lambda *args: None),
        ):
            for begin, extra in ((launch.begin_independent, ()), (launch.begin_check, ("abc",))):
                run = begin(self.engine, cfg, delivery, *extra)
                self.assertIn("# DE-1: Sum it\n\nThe first words.", (self.engine.store.files(run) / "work-item.md").read_text(encoding="utf-8"))
                self.source.get.assert_not_called()
            (self.kept() / "ticket.json").unlink()  # with none, a check saves one for the delivery
            self.says("The first words.")
            launch.begin_check(self.engine, cfg, self.engine.store.load("repo", "DE-1"), "def")
        self.source.get.assert_called_once_with("DE-1")
        self.assertIn("The first words.", self.both()[1])


if __name__ == "__main__":
    unittest.main()
