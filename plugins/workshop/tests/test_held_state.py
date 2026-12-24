import isolation  # noqa: F401
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.reasons import REASONS  # noqa: E402
from workshop.stats import stats_data  # noqa: E402
from workshop.store import Store, read_jsonl  # noqa: E402

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parents[2] / "scripts" / "held_state.py"
OLD = HERE / "old_state"
# One old stop for each word the script can give, as engine.py wrote it, and the word it becomes.
STOPS = {
    "login: preflight failed, so qa didn't run.": "login",
    "watch: three pushes haven't settled CI.": "watch",
    "build still says FAIL after 3 rounds.": "rounds",
    "Agent a has gone, so build didn't finish.": "gone",
    "Agent a showed nothing new for 20 minutes.": "quiet",
    "build passed its deadline of 60 minutes.": "deadline",
    "CI hasn't finished after 30 minutes.": "ci",
    "Set git user.name and user.email first.": "setup",
    "b is checked out in /r. Switch it.": "checked-out",
    "build is blocked at Claude Code's trust prompt, so it can't start.": "trust",
    "b has commits of its own on main, so it can't move.": "stack",
    "The PR for K-1 below it is closed, so this branch has nothing to sit on.": "stack-gone",
    "Moving onto main hit a conflict again.": "stack-conflict",
    "build left processes running.": "safety",
    "build committed what looks like a secret: .env.": "secret",
    ".claude/settings.json adds or changes hooks, which run outside the deny list.": "hooks",
    "review changed tracked files, and a review only posts from a clean checkout.": "tracked",
    "Couldn't move /w to the PR's head, abc: x": "commit",
    "origin/main isn't merged into this branch, so nothing was pushed.": "unmerged",
    "A conflict needs your call.": "conflict",
    "fix-conflict failed: x": "conflict-tool",
    "The PR's head is abc, not the fix workshop pushed, so someone else has pushed.": "pushed",
    "The PR is closed, so workshop won't push to it.": "push",
    "build gave no valid verdict.": "report",
    "The proof's base run can't be trusted.": "proof",
    "The proof's base run changed files, which would land in the PR: a.py.": "proof-changed",
    "build failed. See r.md.": "failed",
    "qa failed. It changed files, which would land in the PR. See qa.md.": "failed-changed",
    "K-1's fixes failed twice on one premise.": "premise",
    "build failed: gh failed: HTTP 502": "tool",
    "No tests could be written from this plan.": "blocked",
    "Rejected at plan: no": "rejected",
    "The agents changed nothing, so there is no PR to open.": "nothing",
    "Copilot left 3 threads.": "copilot",
    "Copilot hasn't reviewed the draft after 30 minutes.": "copilot-tool",
    "qa process died without an exit code.": "died",
    "qa process died without an exit code and changed files, which would land in the PR.": "died-changed",
    "preflight process died without an exit code, so qa never ran.": "preflight",
    "Agent a is waiting for an answer in its pane: Allow?": "prompt",
    "The ticket needs clarifying before it can be built.": "unclear",
    "The AI review needs your call.": "review-call",
    "build ran past its time limit. Look at agent a.": "time-limit",
    "qa ran past its time limit and changed files, which would land in the PR.": "time-limit-changed",
    "A check after the merge failed.": "other",
    "The branch couldn't move onto the PR below it.": "restack",
}
ASKED = {
    "build asks: Which table?": "asks",
    "build asks: May I?\n\nThe settings refused the agent before it asked.": "refused",
    "It has spent $12.40 of its $10.00 budget.": "budget",
    "plan.md needs your approval.": "gate",
    "It's in prod, and it has release steps to do by hand.": "release",
    "The live check ended as FAILED.": "live",
    "The CI fix is ready. Check it, then push it or say what to change.": "ready",
    "What: merging the PRs K-1 listed.": "merge",
}


class Script(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        self.root = self.home / "state" / "workshop"
        shutil.copytree(OLD, self.root)
        (self.home / "config").mkdir()

    def run_script(self, *flags):
        env = os.environ | {"XDG_STATE_HOME": str(self.home / "state"), "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / "config")}
        done = subprocess.run([sys.executable, str(SCRIPT), *flags], env=env, capture_output=True, text=True, check=True)
        return done.stdout

    def files(self):
        return {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

    def test_with_no_flag_it_prints_each_change_and_writes_nothing(self):
        before = self.files()
        said = self.run_script()
        self.assertEqual(before, self.files())
        self.assertIn("runs/shop--K-1.json: status parked becomes state held, reason failed", said)
        self.assertIn("events.jsonl:", said)
        self.assertIn("--apply", said)

    def test_apply_backs_up_each_file_then_gives_runs_and_events_the_new_fields(self):
        before = self.files()
        self.run_script("--apply")
        backup = next(self.root.glob("held-backup-*"))
        for name in ("runs/shop--K-1.json", "events.jsonl", "snoozed.json", "runs/shop--K-1/where.md"):
            self.assertEqual(before[self.root / name], (backup / name).read_bytes(), name)
        for path in (self.root / "runs").glob("*.json"):
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue({"state", "reason", "detail"} <= saved.keys(), path)
            self.assertFalse({"status", "your_turn", "held"} & saved.keys(), path)
        events = read_jsonl(self.root / "events.jsonl")
        self.assertEqual(len(read_jsonl(OLD / "events.jsonl")), len(events))
        self.assertFalse({"parked", "waiting", "unparked"} & {e["type"] for e in events})
        for e in events:
            if e["type"] == "held":
                self.assertIn(e["reason"], REASONS)
                self.assertIn("detail", e)
        self.assertIn("holds the run", (self.root / "runs/shop--K-1/where.md").read_text(encoding="utf-8"))

    def test_apply_keeps_the_mode_of_each_file(self):
        for path in self.files():
            path.chmod(0o600)
        (self.root / "events.jsonl").chmod(0o640)
        before = {path: path.stat().st_mode for path in self.files()}
        self.run_script("--apply")
        self.assertEqual(before, {path: path.stat().st_mode for path in before})

    def test_each_run_takes_the_state_its_old_fields_meant(self):
        self.run_script("--apply")
        runs = {run.key: run for run in Store(self.root).all()}
        self.assertEqual(("held", "failed", "build failed. See /s/report.md."), (runs["K-1"].state, runs["K-1"].reason, runs["K-1"].detail))
        self.assertEqual(("held", "asks"), (runs["K-2"].state, runs["K-2"].reason))
        self.assertEqual(("held", "queued"), (runs["K-3"].state, runs["K-3"].reason))
        self.assertEqual(("held", "talk"), (runs["K-4"].state, runs["K-4"].reason))
        self.assertEqual(("working", "limit"), (runs["K-5"].state, runs["K-5"].reason))
        self.assertIn("usage limit", runs["K-5"].detail)
        self.assertEqual(("working", "later"), (runs["K-6"].state, runs["K-6"].reason))
        self.assertEqual(("working", "limit"), (runs["K-10"].state, runs["K-10"].reason))
        self.assertEqual(("working", ""), (runs["K-7"].state, runs["K-7"].reason))
        self.assertEqual(("done", "", "no longer needed"), (runs["K-8"].state, runs["K-8"].reason, runs["K-8"].detail))
        self.assertEqual("other", runs["K-9"].pipeline["steps"][3]["then"]["FAILED"]["reason"])

    def test_a_limit_line_keeps_an_empty_detail_where_the_limit_lifted(self):
        self.run_script("--apply")
        limits = [e for e in read_jsonl(self.root / "events.jsonl") if e["type"] == "held" and e["reason"] == "limit"]
        self.assertEqual(["The usage limits are holding new steps: 5h at 95%.", "", "The usage limit cut build off, so it goes on after the reset, from 14:00.", ""], [e["detail"] for e in limits])

    def test_a_snooze_until_it_changes_takes_state_step_reason_and_detail(self):
        self.run_script("--apply")
        snoozed = json.loads((self.root / "snoozed.json").read_text(encoding="utf-8"))
        self.assertEqual("held|build|failed|build failed. See /s/report.md.", snoozed["shop/K-1"]["change"])
        self.assertEqual("held|design|talk|Your turn on design.", snoozed["shop/K-4"]["change"])
        self.assertEqual("OPEN|abc123|held|qa|other|qa broke. See /s/report.md.", snoozed["https://github.com/o/shop/pull/1"]["change"])
        self.assertEqual({"until": 1767300000.0, "change": ""}, snoozed["shop/K-7"])

    def test_each_old_stop_becomes_its_word_and_its_text_the_detail(self):
        lines = [{"at": "2026-12-01T10:00:00Z", "type": "parked", "repo": "a", "key": "K", "reason": text, "yours": False} for text in STOPS]
        lines += [{"at": "2026-12-01T10:00:00Z", "type": "waiting", "repo": "a", "key": "K", "reason": text} for text in ASKED]
        lines.append({"at": "2026-12-01T10:00:00Z", "type": "parked", "repo": "a", "key": "K", "reason": "Something nobody wrote down.", "yours": False})
        lines.append({"at": "2026-12-01T10:00:00Z", "type": "waiting", "repo": "a", "key": "K", "reason": "Something nobody asked like this."})
        (self.root / "events.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        self.run_script("--apply")
        found = read_jsonl(self.root / "events.jsonl")
        self.assertEqual([*STOPS.values(), *ASKED.values(), "other", "gate"], [e["reason"] for e in found])
        self.assertEqual([*STOPS, *ASKED, "Something nobody wrote down.", "Something nobody asked like this."], [e["detail"] for e in found])
        self.assertEqual({"held"}, {e["type"] for e in found})
        self.assertEqual([False] * len(STOPS), [e["yours"] for e in found[: len(STOPS)]])

    def test_it_names_other_files_that_hold_an_old_key(self):
        (self.root / "notes.json").write_text(json.dumps({"runs": [{"your_turn": True}]}), encoding="utf-8")
        said = self.run_script()
        self.assertIn("Look at notes.json", said)
        self.assertIn("Look at lead.json", said)

    def test_a_second_apply_changes_nothing(self):
        self.run_script("--apply")
        after = self.files()
        said = self.run_script("--apply")
        self.assertEqual(after, self.files())
        self.assertIn("Nothing to rewrite.", said)

    def test_it_says_the_config_needs_nothing_and_never_writes_there(self):
        said = self.run_script("--apply")
        self.assertIn("Config: nothing to change", said)
        self.assertEqual([], list((self.home / "config").rglob("*")))
        self.assertEqual({"state", "config"}, {path.name for path in self.home.iterdir()})

    def test_stats_give_the_same_figures_after_the_script(self):
        self.run_script("--apply")
        figures = json.loads(json.dumps(stats_data(read_jsonl(self.root / "events.jsonl")), sort_keys=True))
        self.assertEqual(json.loads((HERE / "old_state_stats.json").read_text(encoding="utf-8")), figures)


if __name__ == "__main__":
    unittest.main()
