import isolation  # noqa: F401
import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_own_folders import refused  # noqa: E402
from test_workstream_lead import Lead  # noqa: E402

from workshop import transcripts, workstream_lead  # noqa: E402
from workshop.pipeline import config_path, state_root  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import BUILD_DRIVES, DENY, ISSUE_WRITES, WORKSHOP_WRAPS, Tools, acting_rules, agent_settings  # noqa: E402

SPACES = {"result": {"workspaces": [{"workspace_id": "w2", "label": "workshop"}]}}
MADE = {"result": {"root_pane": {"pane_id": "w2:p5"}}}

ACTS = (
    "gh pr merge 5", "workshop merge https://example.invalid/pr/1", "uv run workshop approve DE-1", "workshop reconcile apply 1", "workshop follow-up DE-1 f.md", "herdr pane run p1 ls",
    "gh pr create --fill", "gh pr ready", "gh pr edit 5", "gh workflow run ci.yml", "git push", "git -C /w push origin x", "/usr/bin/git push", "bash -c 'git push'",
    "gh pr lock 5", "gh issue unlock 5", "gh label create x", "gh variable set X -b y", "gh secret remove X", "gh release delete-asset v1 a",
    "env gh pr view 5", "sh -c 'gh pr diff 5'", "workshop suite -- gh pr view 5",
    "workshop send-to DE-1 tasks","workshop answer DE-1 yes", "workshop retry DE-1", "workshop drop DE-1", "workshop decisions go 1",
    "pkill x", "herdr pane send-text p1 ls", "herdr agent send-keys a Enter", "herdr terminal session control p1",
)
SENDS = ("workshop start repo DE-1", "herdr agent start a --kind claude --pane p1", 'herdr agent prompt a "task"')
READS = ("workshop status", "workshop explain DE-1", "workshop list", "gh pr view 5", "gh pr diff 5", "gh issue view 5", "gh api repos/o/r/pulls", "git log", "git -C /w log", "gh label list", "gh variable list")


class Settings(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name) / "lead"
        with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, MADE]), mock.patch("workshop.tools.run"):
            Tools().open_workstream_lead(home, "Brief.", [], ["gh pr merge"], "Lead x")
        self.denies = [json.loads((home / ".claude" / name).read_text())["permissions"]["deny"] for name in ("settings.local.json", "settings.flag.json")]

    def test_both_files_refuse_what_acts_though_allow_names_it(self):
        for deny in self.denies:
            self.assertEqual([c for c in ACTS if not refused(deny, "Bash", c)], [])

    def test_both_files_hold_every_rule_that_acts_or_writes(self):
        for deny in self.denies:
            self.assertEqual({*acting_rules(("start", "wait"), BUILD_DRIVES), *DENY, *ISSUE_WRITES} - set(deny), set())
            wrapped = [f"{wrap.replace('*', 'x')}workshop {name}" for wrap in WORKSHOP_WRAPS for name in ("follow-up DE-1 f.md", "prepare DE-1", "reset-auto repo ci")]
            self.assertEqual([c for c in wrapped if not refused(deny, "Bash", c)], [])

    def test_it_may_send_a_change_on(self):
        for deny in self.denies:
            self.assertEqual([c for c in SENDS if refused(deny, "Bash", c)], [])

    def test_both_files_refuse_writes_to_state_and_config(self):
        paths = [config_path(), *(state_root() / name for name in ("digest.json", "lock", "runs/r.json", "runs/r/answers.md"))]
        for deny in self.denies:
            self.assertEqual([p for p in paths if not refused(deny, "Bash", f"echo x > {p}")], [])
            self.assertEqual([p for p in paths if not refused(deny, "Edit", str(p))], [])

    def test_a_run_agent_keeps_its_list(self):
        deny = agent_settings()["permissions"]["deny"]
        kept = ("gh stack submit --auto", "gh pr create --fill", "workshop tick", "herdr agent start x", "git push")
        self.assertEqual([c for c in kept if refused(deny, "Bash", c)], [])

    def test_the_reads_still_run(self):
        for deny in self.denies:
            self.assertEqual([c for c in (*READS, f"cat {state_root()}/runs/r.json", f"cat {config_path()}") if refused(deny, "Bash", c)], [])


class Spend(Lead):
    def line(self, session, ident, at, model="claude-opus-5-5"):
        folder = transcripts.transcripts(workstream_lead._home(self.engine, self.name))
        (folder / session).parent.mkdir(parents=True, exist_ok=True)
        message = {"id": ident, "model": model, "usage": {"input_tokens": 1_000_000}}
        with (folder / f"{session}.jsonl").open("a") as out:
            out.write(json.dumps({"type": "assistant", "timestamp": datetime.fromtimestamp(at, UTC).isoformat(), "message": message}) + "\n")

    def test_subagent_time_beside_its_session_counts_once(self):
        self.on(100)
        self.engine.clock = lambda: 1_750_000_000.0
        for session, ident, at in (("a", "a1", 100), ("a", "a2", 400), ("a/subagents/agent-1", "s1", 160), ("a/subagents/agent-2", "s2", 220)):
            self.line(session, ident, at)
        workstream_lead.collect(self.engine)
        self.assertEqual([e["minutes"] for e in self.events()], [5.0])

    def test_minutes_count_time_in_sessions(self):
        self.on(100)
        self.engine.clock = lambda: 1_750_000_000.0
        for session, ident, at in (("a", "a1", 100), ("a", "a2", 220), ("b", "b1", 900), ("b", "b2", 960)):
            self.line(session, ident, at)
        workstream_lead.collect(self.engine)
        self.line("a", "a3", 5000)
        self.line("a", "a4", 5030)
        workstream_lead.collect(self.engine)
        self.assertEqual([e["minutes"] for e in self.events()], [3.0, 0.5])

    def test_an_unpriced_turn_counts_at_the_dearest_rate(self):
        self.on(1.0)
        self.line("a", "a1", 900)
        self.line("a", "a2", 901, model="claude-unknown")
        with self.assertRaisesRegex(ToolError, r"spent \$14.00"):
            self.open()
        self.assertIsNone(self.events()[0]["usd"])

    def test_unpriced_turns_alone_reach_the_cap(self):
        self.on(1.0)
        self.line("a", "a1", 900, model="claude-unknown")
        with self.assertRaisesRegex(ToolError, r"spent \$10.00"):
            self.open()

    def test_minutes_are_the_same_whenever_the_passes_run(self):
        self.on(1000)
        self.engine.clock = lambda: 1_750_000_000.0
        totals = []
        for every in (30, 5, 1):
            session, before = f"every{every}", len(self.events())
            for n in range(30):
                self.line(session, f"{session}-{n}", 100 + 60 * n)
                if (n + 1) % every == 0:
                    workstream_lead.collect(self.engine)
            totals.append(round(sum(e["minutes"] for e in self.events()[before:]), 1))
        self.assertEqual(totals, [29.0, 29.0, 29.0])

    def test_an_idle_gap_is_left_out(self):
        self.on(100)
        self.engine.clock = lambda: 1_750_000_000.0
        for session, ident, at in (("a", "a1", 100), ("a", "a2", 1000), ("b", "b1", 2000), ("b", "b2", 2901)):
            self.line(session, ident, at)
        workstream_lead.collect(self.engine)
        self.assertEqual([e["minutes"] for e in self.events()], [15.0])


if __name__ == "__main__":
    unittest.main()
