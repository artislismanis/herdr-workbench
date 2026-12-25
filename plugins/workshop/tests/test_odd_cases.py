"""The plan settles odd cases from a short list, and each blocking finding says which step caused it."""
import isolation  # noqa: F401
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))

from workshop import findings as ledger  # noqa: E402
from workshop.features import odd_cases  # noqa: E402
from workshop.pipeline import contract_text, load  # noqa: E402
from workshop.review import finding_blocks, findings  # noqa: E402
from workshop.share import build  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402
from fakes import Case, to_draft  # noqa: E402

GROUPS = ("Files", "Formats", "Time", "Retries", "Two actors at once", "A job killed halfway", "A saved copy that is out of date")
REVIEWS = ("ai-review", "ai-re-review", "security", "security-re-review", "ai-review-light", "ai-re-review-light")


def plan(cases, verdict="READY"):
    done = "".join(f"- Case {n} holds. (odd case: files)\n" for n in range(cases))
    return f"## Done when\n\n{done}\nVERDICT: {verdict}\n"


def report(body="", head="### F1 blocking: it breaks"):
    return f"## Findings\n\n{head}\n\napp.py:1\n{body}\n"


class Listed(Case):
    def start(self, cell="", pipeline=None):
        return self.engine.start("repo", "DE-1", self.root, "main", pipeline or to_draft(), self.source, cell=cell)

    def prompt(self):
        return (self.kept() / "prompt-tasks-1.md").read_text(encoding="utf-8")

    def planned(self, cases, verdict="READY", cell=""):
        return self.finish_agent(self.start(cell), "ws-fd420d-de-1", "tasks", plan(cases, verdict))

    def logged(self):
        return [e["cases"] for e in self.engine.store.history() if e["type"] == "odd_cases"]

    def test_the_tasks_prompt_holds_the_list_with_every_group(self):
        self.start("M-medium")
        for group in GROUPS:
            self.assertIn(f"### {group}\n", self.prompt())
        self.assertIn("(odd case: files)", self.prompt())
        self.assertIn("refuse it or show it", self.prompt())

    def test_a_small_work_item_at_low_risk_gets_no_list_and_logs_no_count(self):
        self.planned(9, cell="S-low")
        self.assertNotIn("Odd cases", self.prompt())
        self.assertNotIn("odd case:", self.prompt())
        self.assertEqual(self.logged(), [])

    def test_the_analysis_plan_gets_no_list(self):
        self.start(pipeline=load("analysis"))
        self.assertNotIn("Odd cases", self.prompt())

    def test_nine_cases_go_back_once_with_the_count_and_the_limit(self):
        run = self.planned(9)
        self.assertEqual((run.current["id"], run.stands), ("tasks", "working"))
        told = self.tools.prompts[-1][1]
        self.assertIn("9 odd cases, over the limit of 8", told)
        run = self.finish_agent(run, run.agent, "tasks", plan(9))
        self.assertEqual(run.current["id"], "build")
        self.assertEqual(self.logged(), [9])

    def test_a_plan_passed_by_hand_logs_its_count(self):
        run = self.park_gone(self.start())
        (self.kept() / "tasks.md").write_text(plan(3), encoding="utf-8")
        self.engine.accept(run)
        self.assertEqual(self.logged(), [3])

    def test_eight_go_through_and_so_do_too_few_or_a_blocked_plan(self):
        for cases, verdict, at in ((8, "READY", "build"), (0, "READY", "build"), (0, "BLOCKED", "tasks")):
            with self.subTest(cases=cases, verdict=verdict):
                self.tearDown()
                self.doCleanups()
                self.setUp()
                run = self.planned(cases, verdict)
                self.assertEqual(run.current["id"], at)
                self.assertNotIn("over the limit", "".join(sent for _, sent in self.tools.prompts))


class Counted(unittest.TestCase):
    def test_marked_bullets_count_wherever_they_sit_but_not_in_code_or_prose(self):
        text = (
            "Each case is marked (odd case: files) by its group.\n"
            "- A missing file reads as empty. (odd case: files) (high confidence)\n"
            "- **Non-goal:** two zones. (odd case: time)\n"
            "1. A second run changes nothing. (Odd case: Retries)\n"
            "```\n- an example (odd case: files)\n```\n"
            "- No mark here.\n"
        )
        self.assertEqual(odd_cases.settled(text), 3)


class Traced(unittest.TestCase):
    def cause(self, body):
        return findings(report(body))[0].get("cause", "unknown")

    def test_each_cause_is_read_plain_or_marked_up(self):
        for cause in ledger.FINDING_CAUSES:
            for line in (f"Traced to: {cause}", f"- **Traced to:** `{cause}`.", f"**Traced to**: {cause.title()}"):
                with self.subTest(line=line):
                    self.assertEqual(self.cause(line), cause)

    def test_no_line_a_word_off_the_list_or_two_causes_are_unknown(self):
        for body in ("", "Traced to:", "Traced to: the weather", "Traced to: plan, build", "Traced to: plan\nTraced to: build", "Traced to: pizza\nTraced to: plan", "```\nTraced to: plan\n```"):
            with self.subTest(body=body):
                self.assertEqual(self.cause(body), "unknown")
        self.assertEqual(self.cause("Traced to: plan\nTraced to: plan"), "plan")

    def take(self, known, round_, body, dropped=()):
        text = report(body)
        ledger.take(known, "ai-review", round_, "m", "t", findings(text), finding_blocks(text), {}, list(dropped))

    def test_a_finding_raised_again_without_a_cause_keeps_the_earlier_one(self):
        known = {}
        self.take(known, 1, "Traced to: test")
        self.take(known, 2, "Traced to: pizza")
        self.assertEqual(known["F1"]["cause"], "test")

    def test_a_finding_the_check_dropped_keeps_its_cause(self):
        known = {}
        ledger.take(known, "ai-review", 1, "m", "t", [], {}, {}, [{"id": "F2", "summary": "s", "reason": "handled", "cause": "ticket"}])
        self.assertEqual(known["F2"]["cause"], "ticket")


class Logged(Case):
    def reviewed(self, body, head="### F1 blocking: it breaks"):
        run = self.to_verify()
        verdict = "CHANGES_NEEDED" if "blocking" in head else "PASS"
        return self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", f"{report(body, head)}VERDICT: {verdict}\n")

    def events(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def test_the_send_back_and_the_finding_hold_the_cause_given(self):
        run = self.reviewed("Traced to: narrow format")
        self.assertEqual(run.current["id"], "build")
        self.assertEqual([e["causes"] for e in self.events("send_back_cause")], [["narrow format"]])
        run = self.finish_agent(run, run.step_agent, "build")
        self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n## Addressed\n\n- F1 fixed: app.py:1\n\nVERDICT: PASS\n")
        self.assertEqual([(e["id"], e["outcome"], e["cause"]) for e in self.events("finding")], [("F1", "fixed", "narrow format")])

    def test_a_send_back_takes_causes_from_open_blocking_findings_only(self):
        run = self.reviewed("Traced to: plan\n\n### F2 note: naming\n\napp.py:2")
        run = self.finish_agent(run, run.step_agent, "build")
        again = report("Traced to: build", "### F3 blocking: it breaks again")
        self.finish_agent(run, run.step_agent, "ai-review", f"{again}\n## Addressed\n\n- F1 fixed: app.py:1\n\nVERDICT: CHANGES_NEEDED\n")
        self.assertEqual([e["causes"] for e in self.events("send_back_cause")], [["plan"], ["build"]])

    def test_a_finding_dropped_by_the_check_logs_the_cause_given(self):
        self.tools.replies = ["F1 | DROP | app.py:1 handles it"]
        run = self.reviewed("Traced to: build")
        self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\nVERDICT: PASS\n")
        self.assertEqual([(e["id"], e["outcome"], e["cause"]) for e in self.events("finding")], [("F1", "dropped", "build")])

    def test_no_cause_is_unknown_and_still_sends_the_work_back(self):
        run = self.reviewed("Traced to: PIZZA-4471")
        self.assertEqual(run.current["id"], "build")
        self.assertEqual([e["causes"] for e in self.events("send_back_cause")], [["unknown"]])
        self.assertNotIn("pizza", json.dumps(self.engine.store.history()).lower())

    def test_a_ledger_from_before_causes_loads_and_logs_unknown(self):
        old = {"id": "F9", "kind": "blocking", "summary": "old", "files": [], "step": "ai-review", "round": 1, "model": "", "outcome": "", "reason": "", "settled": 0, "tree": "", "logged": False}
        run = self.to_verify()
        (self.kept() / "findings.json").write_text(json.dumps({"F9": old}), encoding="utf-8")
        self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "## Findings\n\n## Addressed\n\n- F9 fixed: app.py:1\n\nVERDICT: PASS\n")
        self.assertEqual([(e["id"], e["cause"]) for e in self.events("finding")], [("F9", "unknown")])

    def test_a_note_logs_no_cause(self):
        self.reviewed("Traced to: plan", "### F1 note: naming")
        self.assertEqual(["cause" in e for e in self.events("finding")], [False])


class Prompts(unittest.TestCase):
    def test_each_review_asks_for_the_cause_and_names_all_five(self):
        for name in REVIEWS:
            with self.subTest(name=name):
                line = next(line for line in contract_text(f"{name}.md").splitlines() if "`Traced to:`" in line)
                for cause in ledger.FINDING_CAUSES:
                    self.assertIn(f"`{cause}`", line)


def ev(type_, key="1", at="2026-12-01T00:00:00Z", **fields):
    return {"at": at, "type": type_, "repo": "a", "key": key, **fields}


def found(cause=None, **fields):
    kept = {"step": "ai-review", "id": "F1", "kind": "blocking", "outcome": "fixed", "round": 1, "model": "m", **fields}
    return ev("finding", **kept | ({"cause": cause} if cause else {}))


class Figures(unittest.TestCase):
    LOG = [found("plan"), found("plan"), found("unknown"), found(), found("test", kind="note")]

    def test_stats_counts_blocking_findings_by_cause_and_leaves_out_old_ones(self):
        self.assertEqual(stats_data(self.LOG, {})["finding_causes"], {"plan": 2, "unknown": 1})
        self.assertIn("Blocking findings, by cause:\n  plan 2, unknown 1", stats(self.LOG, {}))
        self.assertNotIn("Blocking findings, by cause", stats([found()], {}))

    def test_the_share_counts_findings_by_cause_and_a_made_up_one_is_other(self):
        shared = build([*self.LOG, found("ZEBRA-4471"), found("QUAGGA-12")], "", "2026-12-20", None, None)
        self.assertEqual(shared["finding_causes"], [{"cause": "other", "count": 2}, {"cause": "plan", "count": 2}, {"cause": "unknown", "count": 1}])
        self.assertNotIn("ZEBRA", json.dumps(shared))

    def test_the_share_lets_out_only_fixed_names(self):
        log = [ev("sent_to", step="build", sender="ai-review", verdict="CHANGES_NEEDED"), ev("send_back_cause", source="ai-review", causes=["narrow format", "unknown", "ZEBRA-4471"])]
        shared = build(log, "", "2026-12-20", None, None)
        self.assertEqual(sorted(row["cause"] for row in shared["send_back_causes"]), ["narrow format", "other", "unknown"])
        self.assertNotIn("ZEBRA-4471", json.dumps(shared))


class Compare(unittest.TestCase):
    """The command on the feature's page, run on a made-up log."""

    def work_item(self, key, day, faults, cell="M-low", listed=False, finished=True):
        at = f"2026-12-{day:02d}T00:00:00Z"
        events = [ev("claimed", key, at), ev("profiled", key, at, cell=cell), ev("step", key, at, step="tasks", state="done")]
        if listed:
            events.append(ev("odd_cases", key, at, cases=4))
        events += [ev("step", key, at, step="ai-review", state=state) for state in ("running", "done")]
        events += [found() | {"key": key, "id": f"F{n}"} for n in range(faults)]
        events += [found(outcome="dropped") | {"key": key, "id": "F90"}, found(round=2) | {"key": key, "id": "F91"}]
        return events + ([ev("finished", key, at)] if finished else [])

    def test_it_counts_first_round_faults_on_each_side_of_the_list(self):
        log = [
            *self.work_item("1", 1, 3),
            *self.work_item("2", 2, 0),
            *self.work_item("3", 3, 5, cell="S-low"),
            *self.work_item("4", 4, 5, finished=False),
            *self.work_item("5", 5, 1, listed=True),
        ]
        page = (PLUGIN / "workshop" / "features" / "odd_cases.md").read_text(encoding="utf-8")
        command = re.search(r"```bash\n(.*?)\n```", page, re.DOTALL)[1]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            path.write_text("".join(json.dumps(e) + "\n" for e in log), encoding="utf-8")
            done = subprocess.run(["bash", "-c", command.replace("~/.local/state/workshop/events.jsonl", str(path))], capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.splitlines(), ["before: 2 work items, 3 blocking faults, 1 work items with any", "after: 1 work items, 1 blocking faults, 1 work items with any"])


if __name__ == "__main__":
    unittest.main()
