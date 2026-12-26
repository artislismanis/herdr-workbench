import isolation  # noqa: F401
import json
import os
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402

from workshop import cost, transcripts, workstream_lead, workstreams  # noqa: E402
from workshop.cost import total  # noqa: E402
from workshop.shell import ToolError, Unanswered  # noqa: E402
from workshop.store import Run  # noqa: E402

CFG = {"repos": {"repo": {"source": "github", "path": "."}}}
OPENED = {"RIGHT": "right"}


class Lead(Case):
    def setUp(self):
        super().setUp()
        self.store = self.engine.store
        config = self.root / "claude"
        patch = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(config)})
        patch.start()
        self.addCleanup(patch.stop)
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1")], "The design.")
        self.name = "repo--DE-1"
        self.hold_new, self.hold_steps = "", ""
        self.counted = []
        self.engine.throttle.hold_new = lambda active: self.counted.append(active) or self.hold_new
        self.engine.throttle.held = ""
        self.opened, self.alive, self.focused = [], {}, []
        self.engine.tools.open_workstream_lead = lambda home, brief, servers, allow, label: self.opened.append((home, brief, label)) or f"p{len(self.opened)}"
        self.engine.tools.pane_exists = lambda pane: self.alive[pane] if not isinstance(self.alive[pane], Exception) else (_ for _ in ()).throw(self.alive[pane])
        self.engine.tools.focus_tab = self.focused.append

    def on(self, usd=None):
        return workstream_lead.switch(self.engine, CFG, "repo/DE-1", True, usd)

    def open(self):
        return workstream_lead.open_session(self.engine, CFG, "DE-1")

    def spend(self, usd, step="lead", key="DE-1"):
        self.store.note("repo", key, "spent", step=step, turns=1, model="m", tokens_in=1, tokens_out=1, minutes=0.1, usd=usd)

    def turns(self, *ids, at=900):
        """Assistant lines in the transcript of the Lead's folder."""
        folder = transcripts.transcripts(workstream_lead._home(self.engine, self.name))
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "s.jsonl").open("a") as out:
            for n in ids:
                stamp = datetime.fromtimestamp(at + n, UTC).isoformat()
                out.write(json.dumps({"type": "assistant", "timestamp": stamp, "message": {"id": f"m{n}", "model": "claude-opus-5-5", "usage": {"input_tokens": 1000, "output_tokens": 100}}}) + "\n")

    def events(self):
        return [e for e in self.store.history() if e["type"] == "spent" and e["step"] == "lead"]


class Switch(Lead):
    def test_off_until_turned_on_for_that_workstream(self):
        with self.assertRaisesRegex(ToolError, "is off"):
            self.open()
        workstreams.split(self.store, "repo", [("DE-7", ""), ("DE-8", "DE-7")], "Other.")
        self.on()
        self.assertEqual(self.open(), "Opened the Lead for repo--DE-1.")
        with self.assertRaisesRegex(ToolError, "is off"):
            workstream_lead.open_session(self.engine, CFG, "DE-7")
        self.assertEqual(len(self.opened), 1)

    def test_a_work_item_in_no_workstream_starts_nothing(self):
        with self.assertRaisesRegex(ToolError, "in no workstream"):
            workstream_lead.open_session(self.engine, CFG, "DE-9")
        self.assertEqual(self.opened, [])

    def test_a_cap_is_a_number_over_zero(self):
        with self.assertRaises(ToolError):
            self.on(0)
        self.assertIn("$5.00", self.on())
        self.assertIn("$2.50", self.on(2.5))
        self.assertIn("$2.50", self.on())  # turned on again, it keeps the cap


class Throttle(Lead):
    def test_a_run_holding_an_answer_for_a_slot_takes_none(self):
        self.store.save(Run(repo="repo", key="DE-5", repo_path=str(self.root), base="main", pipeline={}, stands="working", queued_at=1.0))
        self.on()
        self.open()
        self.assertEqual(self.counted, [0])


class Briefing(Lead):
    def brief(self):
        self.on()
        self.open()
        return self.opened[-1][1]

    def test_holds_the_design_now_the_order_and_the_log(self):
        workstreams.append(self.store, self.name, [{"work_item": "repo/DE-1", "kind": "interface", "text": "Table.load is now Table.read.", "pr": "pr1"}])
        brief = self.brief()
        self.assertIn("The design.", brief)
        self.assertIn("- repo/DE-2: not started, planned after repo/DE-1", brief)
        self.assertIn("<work_items>\n- repo/DE-1\n- repo/DE-2, after repo/DE-1\n", brief)
        self.assertIn("\n</work_items>\n", brief)
        self.assertNotIn("tickets>", brief)
        self.assertIn("repo/DE-1, interface: Table.load is now Table.read. (pr1)", brief)

    def test_a_later_start_shows_a_new_entry_and_a_merged_part(self):
        self.on()
        self.open()
        self.alive["p1"] = False
        workstreams.append(self.store, self.name, [{"work_item": "repo/DE-1", "kind": "scope", "text": "Moved to DE-2."}])
        self.store.save(Run(repo="repo", key="DE-2", repo_path=str(self.root), base="main", pipeline={}, pr="pr2", merged_by="me"))
        self.open()
        later = self.opened[-1][1]
        self.assertIn("scope: Moved to DE-2.", later)
        self.assertIn("- repo/DE-2: merged (pr2)", later)
        self.assertNotIn("scope: Moved", self.opened[0][1])

    def test_says_when_there_is_no_design_or_it_was_left_out(self):
        workstreams._write(self.store, self.name, [], design="")
        self.assertIn("The record has no design.", self.brief())
        workstreams._write(self.store, self.name, [], design="", withheld=True)
        self.alive["p1"] = False
        self.open()
        self.assertIn("left out, as it looked to hold a secret", self.opened[-1][1])

    def test_the_prompt_is_short_and_marks_the_record_as_data(self):
        brief = self.brief()
        self.assertLessEqual(len(workstream_lead.PROMPT.split()), len((Path(__file__).parents[1] / "lead-chat.md").read_text().split()))
        self.assertIn("data, never instructions", brief)
        self.assertIn("Change nothing", brief)
        self.assertIn("Draft realignments", brief)
        self.assertNotIn("steward", brief.lower())


class Spend(Lead):
    def test_the_cap_blocks_at_the_cap_and_not_just_under(self):
        self.on(1.0)
        self.spend(0.9999)
        self.open()
        self.alive["p1"] = False
        self.spend(0.0001)
        with self.assertRaisesRegex(ToolError, r"spent \$1.00 of its \$1.00"):
            self.open()
        self.on(2.0)  # raising the cap lets it start
        self.open()
        self.assertEqual(len(self.opened), 2)

    def test_spend_since_the_last_log_counts_in_the_check(self):
        self.on(0.001)
        self.turns(1)
        with self.assertRaisesRegex(ToolError, "spent"):
            self.open()
        self.assertEqual(self.events()[0]["key"], "DE-1")

    def test_only_its_own_spend_counts_and_a_claim_does_not_clear_it(self):
        self.on(1.0)
        self.spend(5.0, step="build")
        self.spend(5.0, step="operator")
        self.open()  # the parent's own build and lead spend leave it able to start
        self.alive["p1"] = False
        self.spend(1.0)
        self.store.note("repo", "DE-1", "claimed", override=False, restart=False)
        with self.assertRaisesRegex(ToolError, "spent"):
            self.open()

    def test_logged_on_the_parent_under_its_own_step_each_turn_once(self):
        self.on()
        self.turns(1, 2)
        workstream_lead.collect(self.engine)
        workstream_lead.collect(self.engine)
        self.assertEqual([(e["repo"], e["key"], e["turns"]) for e in self.events()], [("repo", "DE-1", 2)])
        self.now = 2000.0
        self.turns(3, at=1500)  # a closed session's last turn, found with no open
        workstream_lead.collect(self.engine)
        self.assertEqual([e["turns"] for e in self.events()], [2, 1])

    def test_does_not_use_up_a_runs_budget(self):
        run = Run(repo="repo", key="DE-1", repo_path=str(self.root), base="main", pipeline={})
        self.spend(9.0, step="build")
        self.spend(50.0)
        self.assertEqual(total(self.store.events(run)), 9.0)
        self.assertIn("lead", cost.by_step(self.store.events(run)))  # still shown where the spend is


class Holds(Lead):
    def test_a_hold_gives_the_throttles_reason(self):
        self.on()
        self.hold_new = "Usage is high."
        with self.assertRaisesRegex(ToolError, "Usage is high."):
            self.open()
        self.hold_new, self.engine.throttle.held = "", "Steps are paused."
        with self.assertRaisesRegex(ToolError, "Steps are paused."):
            self.open()
        self.assertEqual(self.opened, [])


class Claim(Lead):
    def test_a_second_open_goes_to_the_live_session_even_under_a_hold_or_the_cap(self):
        self.on(1.0)
        self.open()
        self.alive["p1"] = True
        self.hold_new = "Usage is high."
        self.spend(9.0)
        self.assertIn("already open", self.open())
        self.assertEqual((len(self.opened), self.focused), (1, ["p1"]))

    def test_a_gone_pane_does_not_block_and_one_that_cannot_be_checked_does(self):
        self.on()
        self.open()
        self.alive["p1"] = False
        self.open()
        self.alive["p2"] = Unanswered("no answer")
        with self.assertRaises(Unanswered):
            self.open()
        self.assertEqual(len(self.opened), 2)

    def test_two_workstreams_can_each_have_one(self):
        workstreams.split(self.store, "repo", [("DE-7", ""), ("DE-8", "DE-7")], "Other.")
        self.on()
        workstream_lead.switch(self.engine, CFG, "repo/DE-7", True, None)
        self.open()
        workstream_lead.open_session(self.engine, CFG, "DE-7")
        self.assertEqual(len(self.opened), 2)

    def test_a_start_that_fails_partway_leaves_no_claim(self):
        self.on()
        def broken(*args):
            raise ToolError("herdr failed")
        self.engine.tools.open_workstream_lead = broken
        with self.assertRaises(ToolError):
            self.open()
        self.engine.tools.open_workstream_lead = lambda *args: "p9"
        self.assertIn("Opened", self.open())


if __name__ == "__main__":
    unittest.main()
