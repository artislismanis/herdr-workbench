import isolation  # noqa: F401
import json
import unittest
from pathlib import Path

from fakes import Case
from workshop.__main__ import advance_all, warm_tickets
from workshop.shell import ToolError

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "held_state.py"


class OldRunFile(Case):
    def age(self, run, status):
        """Writes the run back as the code before `state` did."""
        path = self.engine.store.path(run.repo, run.key)
        saved = json.loads(path.read_text(encoding="utf-8"))
        del saved["state"], saved["detail"]
        path.write_text(json.dumps(saved | {"status": status, "reason": run.detail}), encoding="utf-8")
        return path

    def did(self):
        return len(self.tools.started), len(self.tools.prompts), list(self.source.moves), list(self.source.reports), list(self.tools.notes)

    def test_a_tick_refuses_an_old_run_file_and_does_nothing(self):
        run = self.park_gone(self.start())
        for status in ("parked", "waiting", "done"):
            with self.subTest(status=status):
                path = self.age(run, status)
                before, did = path.read_bytes(), self.did()
                log = (self.engine.store.root / "events.jsonl").read_bytes()
                for work in (advance_all, warm_tickets):
                    with self.assertRaisesRegex(ToolError, "repo/DE-1 .*held_state.py"):
                        work(self.fresh_engine())
                self.assertEqual((before, did), (path.read_bytes(), self.did()))
                self.assertEqual(log, (self.engine.store.root / "events.jsonl").read_bytes())
                self.engine.store.save(run)

    def test_each_way_to_load_a_run_refuses_it(self):
        run = self.start()
        self.age(run, "parked")
        for load in (self.engine.store.all, lambda: self.engine.store.load(run.repo, run.key), lambda: self.engine.store.find(run.key)):
            with self.assertRaisesRegex(ToolError, "no `state`"):
                load()

    def test_a_run_with_a_state_still_moves_on(self):
        run = self.start()
        self.tools.statuses[run.agent] = "idle"
        (self.kept() / "tasks.md").write_text("VERDICT: READY\n", encoding="utf-8")
        advance_all(self.fresh_engine())
        self.assertNotEqual(run.step, self.engine.store.load(run.repo, run.key).step)

    def test_the_script_it_names_is_there(self):
        self.assertTrue(SCRIPT.is_file())
        with self.assertRaisesRegex(ToolError, str(SCRIPT)):
            self.age(self.start(), "parked")
            self.engine.store.all()


if __name__ == "__main__":
    unittest.main()
