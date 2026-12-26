import isolation  # noqa: F401
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from math import ceil
from pathlib import Path
from statistics import median
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.events import logged_as
from workshop import causes  # noqa: E402
from workshop import events as event_table  # noqa: E402
from workshop import share  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.engine_base import AFTER_MERGE_STEP, RESTACK_STEP  # noqa: E402
from workshop.share import FIELDS, SPREAD, build, versions  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from cli_patch import cli_patch  # noqa: E402

DOC = Path(__file__).resolve().parents[3] / "docs" / "reference" / "field-stats.md"
NONE = {"n": 0, "median": None, "p90": None, "max": None}


def ev(kind, day, hour=0, repo="alpha", key="1", **fields):
    return {"at": f"2026-12-{day:02d}T{hour:02d}:00:00Z", **logged_as(kind), "repo": repo, "key": key, **fields}


def spent(day, key, step, usd, repo="alpha", hour=0, **fields):
    return ev("spent", day, hour, repo, key, **{"step": step, "turns": 2, "model": "claude-sonnet-5-5", "tokens_in": 10, "tokens_out": 1, "minutes": 1.0, "usd": usd, **fields})


def finding(day, id_, kind, outcome, model):
    """`kind` is the name of `ev`'s own first argument, so it goes in after."""
    return {**ev("finding", day, step="ai-review", id=id_, outcome=outcome, round=1, model=model), "kind": kind}


def spread(*values):
    values = sorted(values)
    return {"n": len(values), "median": median(values), "p90": values[ceil(0.9 * len(values)) - 1], "max": values[-1]}


# Work items 1 and 2 are in M-low and 3 has no cell. Work item 2 began on 30 November and 4 finished on 1 December.
LOG = [
    spent(3, "prep-1", "design", 1.0),
    spent(5, "1", "tasks", 2.0),
    spent(5, "1", "build", 3.0),
    ev("profiled", 5, key="1", cell="M-low"),
    ev("step", 5, key="1", step="build", state="done", peak_context=100),
    ev("finished", 5, key="1", pr="u"),
    {**spent(30, "2", "tasks", 4.0), "at": "2026-11-30T00:00:00Z"},
    spent(5, "2", "build", 4.0),
    ev("profiled", 5, key="2", cell="M-low"),
    ev("step", 5, key="2", step="build", state="done", peak_context=300),
    ev("finished", 6, key="2", pr="u"),
    spent(7, "3", "build", 10.0, repo="beta", model="acct-1234-private"),
    ev("finished", 7, repo="beta", key="3", pr="u"),
    {**spent(1, "4", "build", 99.0), "at": "2026-12-01T00:00:00Z"},
    {**ev("finished", 1, key="4", pr="u"), "at": "2026-12-01T00:00:00Z"},
    spent(8, "ci-9", "build", 1.0),
    ev("finished", 8, key="ci-9", pr="u"),
    spent(8, "x", "build", 1.0, repo="chat"),
    spent(8, "lead", "lead", 1.0, repo="workshop"),
    ev("sent_to", 5, key="1", step="build", sender="qa", verdict="FAILED"),
    ev("sent_to", 6, key="2", step="build", sender="mine", verdict="FAILED"),
    ev("rejected", 6, key="2", note="n"),
    ev("rework", 6, key="2"),
    ev("intervened", 5, what="approve", step="tasks"),
    ev("intervened", 6, what="approve", step="tasks"),
    ev("intervened", 6, what="my own word", step="tasks"),
    ev("stop", 5, reason="CI needs a look"),
    ev("stop", 6, reason="CI needs another look"),
    ev("stop", 6, reason="no rule for this"),
]


class Aggregates(unittest.TestCase):
    def build(self, log=LOG, since="", **versions):
        return build(log, since, "2026-12-20", versions.get("workshop"), versions.get("claude"))

    def test_work_items_by_cell_with_the_cost_rounds_and_minutes_of_each(self):
        found = self.build(since="2026-12-02")
        self.assertEqual((found["tickets"]["finished"], found["tickets"]["other_runs_finished"]), (3, 1))
        self.assertEqual(found["tickets"]["cost_usd"], {"n": 3, "median": 8.0, "p90": 10.0, "max": 10.0})  # work item 2 keeps the spend from before the window
        self.assertEqual(found["tickets"]["rounds"], spread(2, 1, 2))
        self.assertEqual(found["tickets"]["minutes"], spread(3.0, 2.0, 1.0))
        self.assertEqual([(c["cell"], c["tickets"], c["cost_usd"]) for c in found["cells"]], [("M-low", 2, spread(6.0, 8.0)), ("none", 1, spread(10.0))])
        self.assertEqual([(r["repo"], r["tickets"]) for r in found["repos"]], [("repo-1", 2), ("repo-2", 1)])
        self.assertEqual(found["models"], [{"model": "claude-sonnet-5-5", "rounds": 6}, {"model": "other", "rounds": 1}])

    def test_an_old_step_in_an_old_log_keeps_its_name(self):
        old = ["requirements", "design", "grill-plan", "draft-plan"]
        found = self.build([spent(1, "prep-1", step, 1.0) for step in old])
        self.assertEqual(sorted(step["step"] for step in found["steps"]), sorted(old))

    def test_the_window_starts_on_its_day_and_leaves_out_what_finished_before(self):
        self.assertEqual(self.build(since="2026-12-01")["tickets"]["finished"], 4)
        self.assertEqual(self.build(since="2026-12-02")["tickets"]["finished"], 3)
        found = self.build(since="2026-12-06")
        self.assertEqual((found["tickets"]["finished"], found["first_day"], found["since"]), (2, "2026-12-06", "2026-12-06"))
        self.assertEqual(found["tickets"]["cost_usd"], spread(8.0, 10.0))

    def test_stops_sends_back_and_interventions_count_by_their_own_day(self):
        found = self.build(since="2026-12-06")
        self.assertEqual(found["stops"], [{"kind": "CI", "count": 1}, {"kind": "other", "count": 1}])
        self.assertEqual(found["send_backs"], [{"by": "you", "count": 2}, {"by": "other", "count": 1}])
        self.assertEqual((found["your_review_reworks"], found["interventions"]), (1, [{"what": "approve", "count": 1}, {"what": "other", "count": 1}]))
        whole = self.build()
        self.assertEqual(whole["stops"], [{"kind": "CI", "count": 2}, {"kind": "other", "count": 1}])
        self.assertEqual(whole["send_backs"], [{"by": "you", "count": 2}, {"by": "other", "count": 1}, {"by": "qa", "count": 1}])

    def test_the_spend_on_looks_at_stops_keeps_its_name(self):
        self.assertEqual(share.word("operator", share.STEPS), "operator")

    def test_the_spend_of_the_lead_tab_keeps_its_name(self):
        self.assertEqual(share.word("principal", share.STEPS), "principal")

    def test_each_steps_cost_turns_and_peak_context(self):
        steps = {s["step"]: s for s in self.build(since="2026-12-02")["steps"]}
        self.assertEqual((steps["build"]["rounds"], steps["build"]["cost_usd"]), (4, spread(1.0, 3.0, 4.0, 10.0)))
        self.assertEqual((steps["build"]["peak_context"], steps["tasks"]["rounds"], steps["design"]["rounds"]), (spread(100, 300), 1, 1))
        self.assertEqual(steps["build"]["turns"], spread(2, 2, 2, 2))
        self.assertEqual(steps["tasks"]["cost_usd"], spread(2.0))  # the round of 30 November is outside the window
        self.assertEqual(steps["lead"]["rounds"], 1)
        self.assertNotIn("chat", {s["step"] for s in self.build()["steps"]})

    def test_the_figures_are_null_not_0_where_the_log_has_none(self):
        found = self.build([])
        self.assertEqual((found["first_day"], found["last_day"], found["models"], found["steps"], found["cells"]), (None, None, [], [], []))
        self.assertEqual((found["tickets"]["cost_usd"], found["splits"]["spend_usd"], found["acceptance_tests"]["cost_usd"]), (NONE, NONE, NONE))
        self.assertEqual([(p["size"], p["style"], p["cost_usd"], p["minutes"]) for p in found["prepare"]][:2], [("S", "drafted", NONE, NONE), ("S", "talked", NONE, NONE)])

    def test_a_split_costs_its_parts_and_takes_from_the_first_start_to_the_last_finish(self):
        log = [
            ev("spent", 4, 0, key="5", step="tasks", turns=1, tokens_in=1, tokens_out=1, minutes=1.0, usd=2.0),
            ev("spent", 4, 0, key="prep-5", step="design", turns=1, tokens_in=1, tokens_out=1, minutes=1.0, usd=1.0),
            ev("spent", 4, 2, key="6", step="tasks", turns=1, tokens_in=1, tokens_out=1, minutes=1.0, usd=3.0),
            ev("split", 4, 1, key="prep-5", parts=["6"]),
            ev("finished", 4, 1, key="5", pr="u"),
            ev("finished", 4, 3, key="6", pr="u"),
            ev("split", 5, key="prep-7", parts=["8", "9"]),
        ]
        found = self.build(log)["splits"]
        self.assertEqual((found["count"], found["parts"], found["spend_usd"], found["wall_minutes"]), (2, spread(2, 3), spread(6.0), spread(180.0)))
        self.assertEqual(found["files_outside_plan"], {"n": 0, "median": None, "p90": None, "max": None})  # no part has a count
        log += [ev("files_outside_plan", 4, 1, key="5", outside=1), ev("files_outside_plan", 4, 1, key="6", outside=2), ev("files_outside_plan", 5, key="7", outside=9)]
        self.assertEqual(self.build(log)["splits"]["files_outside_plan"], spread(3))  # PR 8 has none, so its split is left out
        self.assertEqual(self.build(log, since="2026-12-05")["splits"]["files_outside_plan"], {"n": 0, "median": None, "p90": None, "max": None})

    def test_shadow_verdicts_against_what_you_did(self):
        def run(key, verdict, *then, source="ticket"):
            return [ev("claimed", 5, key=key, override=False, restart=False), ev("shadow", 5, key=key, step="handover", verdict=verdict, source=source, head="h1"), *(ev(kind, 6, key=key, **more) for kind, more in then)]

        merged, changed = ("merged", {"head": "h1"}), ("rework", {})
        log = [*run("a", "passes", merged), *run("b", "passes", changed), *run("c", "asks", changed), *run("d", "asks", merged), *run("e", "passes", merged, source="deps"), *run("f", "passes", merged, source="my sweep"), *run("g", "passes", ("restacked", {}), ("merged", {"head": "h2"}))]
        found = {s["source"]: s for s in self.build(log)["shadow"]}
        self.assertEqual({k: v for k, v in found["ticket"].items() if k != "source"}, {"judged": 4, "matched": 2, "false_approvals": 1, "missed_savings": 1, "restacked": 1, "agreement": 0.5})
        self.assertEqual((found["deps"]["judged"], found["other"]["judged"]), (1, 1))
        self.assertEqual(self.build(log, since="2026-12-06")["shadow"], [])  # the verdicts are of the fifth

    def test_preparing_costs_apart_for_drafted_and_talked_at_each_size(self):
        def prepared(key, size, usd, hours, drafted=False):
            return [
                ev("sized", 3, 10, key=f"prep-{key}", size=size, by="you", suggested=""),
                *([ev("step", 3, 10, key=f"prep-{key}", step="draft-plan", state="done")] if drafted else []),
                ev("spent", 3, 10, key=f"prep-{key}", step="design", turns=1, tokens_in=1, tokens_out=1, minutes=1.0, usd=usd),
                ev("signed_off", 3, 10 + hours, key=f"prep-{key}", step="design", section="Design"),
            ]

        log = [*prepared("1", "M", 2.0, 1, drafted=True), *prepared("2", "M", 4.0, 2), *prepared("3", "M", 6.0, 4), ev("sized", 3, key="prep-4", size="L", by="you", suggested="")]
        found = {(p["size"], p["style"]): p for p in self.build(log)["prepare"]}
        self.assertEqual((found["M", "drafted"]["cost_usd"], found["M", "drafted"]["minutes"]), (spread(2.0), spread(60.0)))
        self.assertEqual((found["M", "talked"]["cost_usd"], found["M", "talked"]["minutes"]), (spread(4.0, 6.0), spread(120.0, 240.0)))
        self.assertEqual(found["L", "talked"]["minutes"], NONE)  # never signed off

    def test_the_steps_that_prepare_a_work_item_are_named_and_split_drafted_from_talked(self):
        ways = (("draft-plan", "drafted"), ("write-work-item", "drafted"), ("write-work-item-design", "drafted"), ("grill-plan", "talked"), ("interview-work-item", "talked"), ("interview-work-item-requirements", "talked"))
        log = []
        for key, (step, _) in enumerate(ways):
            log += [ev("sized", 3, 10, key=f"prep-{key}", size="M", by="you", suggested=""), spent(3, f"prep-{key}", step, 1.0 + key), ev("signed_off", 3, 12, key=f"prep-{key}", step=step, section="Design")]
        report = self.build(log)
        self.assertEqual({s["step"] for s in report["steps"]}, {step for step, _ in ways})
        found = {p["style"]: p["cost_usd"] for p in report["prepare"] if p["size"] == "M"}
        self.assertEqual((found["drafted"], found["talked"]), (spread(1.0, 2.0, 3.0), spread(4.0, 5.0, 6.0)))

    def test_staged_work_items_are_costed_apart_from_talked_ones(self):
        def prepared(key, steps, usd):
            return [
                ev("sized", 3, 10, key=f"prep-{key}", size="L", by="you", suggested=""),
                *(ev("spent", 3, 10, key=f"prep-{key}", step=step, turns=1, tokens_in=1, tokens_out=1, minutes=1.0, usd=usd) for step in steps),
                ev("signed_off", 3, 11, key=f"prep-{key}", step=steps[-1], section="Design"),
            ]

        found = {(p["size"], p["style"]): p for p in self.build([*prepared("1", ["requirements", "design"], 4.0), *prepared("2", ["outline", "light-1", "join"], 1.0)])["prepare"]}
        self.assertEqual((found["L", "staged"]["cost_usd"], found["L", "talked"]["cost_usd"], found["L", "drafted"]["cost_usd"]), (spread(3.0), spread(8.0), NONE))

    def test_the_acceptance_tests_step_and_the_proof_send_backs_a_hidden_test_caused(self):
        def proved(key, **fields):
            return [ev("proof", 5, key=key, bug=False, unverified=0, skipped=False, base="", head="", **fields), ev("sent_to", 5, key=key, step="build", sender="proof", verdict="FAILED")]

        log = [spent(5, "1", "acceptance-tests", 1.0), spent(5, "1", "acceptance-tests", 3.0), *proved("a", hidden_failed=2), *proved("b", hidden_failed=0), *proved("c")]
        found = self.build(log)["acceptance_tests"]
        self.assertEqual((found["rounds"], found["cost_usd"]), (2, spread(1.0, 3.0)))
        self.assertEqual((found["proof_hidden_test_failed"], found["proof_other"], found["proof_not_recorded"]), (1, 1, 1))

    def test_first_pass_counts_the_work_items_in_the_window_by_the_rules_of_stats(self):
        log = [spent(5, "1", "build", 1.0), spent(5, "1", "ai-review", 1.0), ev("sent_to", 5, key="1", step="build", sender="ai-review", verdict="FAILED"), spent(5, "1", "build", 1.0), ev("finished", 5, key="1", pr="u")]
        self.assertEqual(self.build(log)["first_pass"], {"tickets": 1, "first_pass": 0, "first_pass_machine": 0})
        clean = [spent(6, "2", "build", 1.0), ev("finished", 6, key="2", pr="u")]
        self.assertEqual(self.build(log + clean, since="2026-12-06")["first_pass"], {"tickets": 1, "first_pass": 1, "first_pass_machine": 1})

    def test_findings_by_kind_and_model_with_a_name_workshop_doesnt_ship_as_other(self):
        log = [finding(5, "F1", "blocking", "fixed", "claude-sonnet-5-5"),
               finding(5, "F2", "zq-kind", "disputed", "zq-model"),
               finding(5, "F3", "note", "dropped", "")]
        found = self.build(log)["findings"]
        self.assertEqual([(r["kind"], r["total"], r["fixed_share"]) for r in found["by_kind"]], [("blocking", 1, 1.0), ("note", 1, 0.0), ("other", 1, 0.0)])
        self.assertEqual([(r["model"], r["noise_share"]) for r in found["by_model"]], [("claude-sonnet-5-5", 0.0), ("not recorded", 1.0), ("other", 1.0)])

    def test_a_scorer_is_numbered_and_its_name_never_goes_out(self):
        log = [spent(5, "1", "build", 1.0), ev("finished", 5, key="1", pr="u"),
               ev("scored", 6, key="1", scorer="secret-name", target="run", label="good", score=1.0, passed=True, step_model="claude-sonnet-5-5", week="2026-W50"),
               ev("scored", 6, key="2", scorer="secret-name", target="run", label="poor", score=0.0, passed=False, step_model="zq-model", week="zq-week")]
        found = self.build(log)["scores"]
        self.assertNotIn("secret", json.dumps(found))
        self.assertEqual([s["scorer"] for s in found], ["scorer-1"])
        self.assertEqual(found[0]["by_repo"], [{"repo": "repo-1", "scored": 2, "passed": 1, "pass_share": 0.5, "mean_score": 0.5}])
        self.assertEqual([r["week"] for r in found[0]["by_week"]], ["2026-W50", "other"])
        self.assertEqual([r["model"] for r in found[0]["by_model"]], ["claude-sonnet-5-5", "other"])

    def test_the_dates_and_both_versions(self):
        found = self.build(workshop="a" * 40, claude="2.1.5")
        self.assertEqual((found["exported"], found["first_day"], found["last_day"], found["workshop_version"], found["claude_code_version"]), ("2026-12-20", "2026-11-30", "2026-12-08", "a" * 40, "2.1.5"))
        self.assertEqual((self.build()["workshop_version"], self.build()["claude_code_version"]), (None, None))

    def test_a_version_is_read_from_the_command_or_is_null(self):
        def said(answers):
            def run(*argv):
                if isinstance(answers[argv[0]], Exception):
                    raise answers[argv[0]]
                return answers[argv[0]]

            return mock.patch.object(share, "run", run)

        with said({"git": f"{'b' * 40}\n", "claude": "2.1.5 (Claude Code)\n"}):
            self.assertEqual(versions(), ("b" * 40, "2.1.5"))
        with said({"git": ToolError("not a checkout"), "claude": FileNotFoundError("claude")}):
            self.assertEqual(versions(), (None, None))
        with said({"git": "hello\n", "claude": "no number here\n"}):
            self.assertEqual(versions(), (None, None))


def paths(value, prefix=""):
    """The dotted path of each field, a spread being one field."""
    if isinstance(value, dict) and set(value) == set(SPREAD):
        yield prefix
    elif isinstance(value, dict):
        for name, inner in value.items():
            yield from paths(inner, f"{prefix}.{name}" if prefix else name)
    elif isinstance(value, list):
        for item in value:
            yield from paths(item, f"{prefix}[]")
    else:
        yield prefix


def texts(value):
    if isinstance(value, dict):
        for inner in value.values():
            yield from texts(inner)
    elif isinstance(value, list):
        for item in value:
            yield from texts(item)
    elif isinstance(value, str):
        yield value


# The fields the figures are worked out from. Every other field of every event gets a text of its own.
NUMBERS = {
    "spent": {"turns": 2, "tokens_in": 10, "tokens_out": 1, "minutes": 1.0, "usd": 1.0},
    "step": {"peak_context": 5},
    "split": {"parts": ["zq-part"]},
    "files_outside_plan": {"outside": 3},
    "proof": {"hidden_failed": 1},
    "scored": {"score": 1.0, "passed": True},
}


def every_event():
    found = []
    for kind, one in event_table.table().items():
        names = {*one.required, *one.optional, *one.retired}
        found.append({"at": "2026-12-05T10:00:00Z", **logged_as(kind), "repo": f"zq-repo-{kind}", "key": f"zq-key-{kind}", **{name: f"zq-{kind}-{name}" for name in names}, **NUMBERS.get(kind, {})})
    return found


class Arms(unittest.TestCase):
    def test_each_step_arm_and_model_has_counts_and_a_step_of_your_own_reads_other(self):
        log = []
        for key, step, model in (("1", "ai-review", "sonnet"), ("2", "ai-review", "sonnet[1m]"), ("3", "my-step", "acct-1234-private")):
            drawn = {"step": step, "arm": "trial", "model": model, "share": 30}
            log += [ev("claimed", 5, key=key), ev("step", 5, key=key, state="running", **drawn), spent(5, key, step, 0.5), ev("step", 5, key=key, state="done", verdict="PASS", **drawn)]
        found = build(log, "", "2026-12-22", None, None)["arms"]
        self.assertEqual([(row["step"], row["model"], row["runs"], row["passed"], row["cost_usd"]) for row in found], [("ai-review", "sonnet", 2, 2, 1.0), ("other", "other", 1, 1, 0.5)])
        self.assertEqual(build(log, "2026-12-06", "2026-12-22", None, None)["arms"], [])

    def test_an_arm_has_its_effort_beside_the_fields_it_had(self):
        log = []
        for key, effort in (("1", "low"), ("2", "my secret")):
            drawn = {"step": "build", "arm": "trial", "model": "opus", "effort": effort, "share": 30}
            log += [ev("claimed", 5, key=key), ev("step", 5, key=key, state="running", **drawn), spent(5, key, "build", 0.5), ev("step", 5, key=key, state="done", verdict="PASS", **drawn)]
        first, second = build(log, "", "2026-12-22", None, None)["arms"]
        self.assertEqual((first["effort"], second["effort"]), ("low", "other"))
        self.assertEqual(set(first), {"step", "arm", "model", "effort", "runs", "rounds", "verdicts", "passed", "pass_rate", "stops", "failed_starts", "second_checks", "second_check_bugs", "ci_failures", "follow_up_fixes", "cost_usd", "minutes", "unpriced"})


class Versions(unittest.TestCase):
    def test_rows_keep_to_since_and_a_malformed_hash_or_unknown_cell_reads_other(self):
        log = []
        for day, key, version, cell in ((3, "1", "aaaaaaaaaaaa", "M-low"), (6, "2", "aaaaaaaaaaaa", "M-low"), (6, "3", "my secret", "acct-1234-private"), (6, "4", 7, "")):
            log += [ev("claimed", day, key=key, version=version), ev("profiled", day, key=key, cell=cell), spent(day, key, "build", 0.5), ev("step", day, key=key, step="build", state="done", verdict="PASS")]
        found = build(log, "2026-12-05", "2026-12-20", None, None)["versions"]
        self.assertEqual([(row["version"], row["cell"], row["first_day"], row["runs"], row["passed"], row["cost_usd"]) for row in found],
                         [("aaaaaaaaaaaa", "M-low", "2026-12-06", 1, 1, 0.5), ("other", "none", "2026-12-06", 1, 1, 0.5), ("other", "other", "2026-12-06", 1, 1, 0.5)])


class Output(unittest.TestCase):
    def share(self, log, *args, config="[repos]\n"):
        """The command line's run: its exit code, what it printed, and the files it wrote."""
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "config.toml").write_text(config, encoding="utf-8")
            engine = mock.Mock()
            engine.store.history.return_value = log
            with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": f"{tmp}/config.toml", "XDG_STATE_HOME": tmp}), cli_patch("Engine", return_value=engine), mock.patch.object(share, "versions", return_value=("c" * 40, "2.1.5")), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(["stats", *args])
            written = sorted(Path(tmp).rglob("stats-share-*.json"))
            return code, out.getvalue(), err.getvalue(), [f.read_text(encoding="utf-8") for f in written], [str(f.resolve()) for f in written]

    def test_it_writes_one_file_prints_its_path_and_an_empty_log_gives_a_valid_one(self):
        for log, work_items in ((LOG, 4), ([], 0)):
            with self.subTest(work_items=work_items):
                code, out, _, files, where = self.share(log, "--share")
                self.assertEqual((code, len(files), out.strip()), (0, 1, where[0]))
                found = json.loads(files[0])
                self.assertEqual((found["tickets"]["finished"], found["schema"], found["workshop_version"], found["claude_code_version"]), (work_items, 2, "c" * 40, "2.1.5"))
                self.assertRegex(out.strip(), r"/shares/stats-share-\d{4}-\d{2}-\d{2}\.json$")

    def test_since_takes_a_day_before_or_after_the_flag(self):
        for args in (["--share", "--since", "2026-12-06"], ["--since", "2026-12-06", "--share"]):
            _, _, _, files, _ = self.share(LOG, *args)
            self.assertEqual((json.loads(files[0])["since"], json.loads(files[0])["tickets"]["finished"]), ("2026-12-06", 2))

    def test_since_takes_the_equals_form_too(self):
        _, _, _, files, _ = self.share(LOG, "--share", "--since=2026-12-06")
        self.assertEqual((json.loads(files[0])["since"], json.loads(files[0])["tickets"]["finished"]), ("2026-12-06", 2))

    def test_a_since_that_is_wrong_is_refused_and_nothing_is_written(self):
        for args in (["--share", "--since"], ["--share", "--since", "soon"], ["--share", "--since", "20261206"], ["--share", "--since", "2026-13-01"], ["--share", "--since=garbage"], ["--since=2026-12-06"], ["--share", "--since=2026-12-06", "stray"], ["--share", "--since", "2026-12-06", "--sinc"], ["--since", "2026-12-06"], ["--share", "--json"]):
            with self.subTest(args=args):
                code, out, err, files, _ = self.share(LOG, *args)
                self.assertEqual((code != 0, out, files), (True, "", []))
                self.assertIn("workshop:", err)

    def test_the_usage_lists_both_flags(self):
        from workshop.features.stats import COMMANDS

        self.assertIn("stats [--json | --share [--since <date>]]", COMMANDS["stats"].usage)

    def test_no_private_string_reaches_the_file(self):
        real = [{**e, "repo": {"alpha": "zq-acme-app", "beta": "zq-widgets"}.get(e["repo"], e["repo"]), "key": e["key"].replace("1", "ZQ-1").replace("2", "ZQ-2"), **({"pr": "https://zq.example/pull/9"} if "pr" in e else {})} for e in LOG]
        log = [*every_event(), *real]
        self.assertEqual({e["type"] for e in log}, set(event_table.table()) | {"spent", "step", "finished"})
        config = '[repos.zq-acme-app]\npath = "/zq/private/path"\nsource = "jira"\nlogin = "zq-person"\n'
        code, _, _, files, _ = self.share(log, "--share", config=config)
        self.assertEqual((code, len(files)), (0, 1))
        self.assertNotRegex(files[0].lower(), r"zq|acme|widgets|private|/")
        self.assertEqual([part for part in re.findall(r'"repo": "([^"]*)"', files[0]) if not re.fullmatch(r"repo-\d+", part)], [])

    def test_names_a_person_can_choose_come_out_as_other_with_their_counts(self):
        log = [spent(5, "1", "mine", 1.0), spent(5, "1", "tasks", 1.0, model="claude-opus-9"), spent(5, "1", "score", 0.5, scorer="zq-scorer", check=True), spent(5, "sweep-docs-1", "docs", 1.0), ev("shadow", 5, step="handover", verdict="asks", source="zq-sweep"), ev("finished", 5, key="1", pr="u")]
        found = build(log, "", "2026-12-20", None, None)
        steps = {s["step"]: s["rounds"] for s in found["steps"]}
        self.assertEqual((steps["other"], steps["score"], steps["tasks"]), (2, 1, 1))
        self.assertEqual(found["models"], [{"model": "claude-sonnet-5-5", "rounds": 2}, {"model": "other", "rounds": 1}])
        self.assertEqual(found["tickets"]["cost_usd"], spread(2.5))

    def test_a_scorers_grade_shows_as_the_score_step_but_is_no_round_of_its_model(self):
        log = [spent(5, "1", "build", 1.0), spent(5, "1", "score", 0.5, check=True, scorer="zq"), spent(5, "1", "ai-review", 0.5, check=True), spent(5, "1", "chat", 0.5, repo="chat"), spent(5, "2", "build", 1.0, model="claude-opus-5-5", check=True), ev("finished", 5, pr="u")]
        found = build(log, "", "2026-12-20", None, None)
        self.assertEqual({s["step"]: s["rounds"] for s in found["steps"]}, {"build": 1, "score": 1})
        self.assertEqual(found["models"], [{"model": "claude-sonnet-5-5", "rounds": 1}, {"model": "claude-opus-5-5", "rounds": 0}])

    def test_steps_workshop_defines_in_code_are_named_not_other(self):
        ids = [AFTER_MERGE_STEP["id"], RESTACK_STEP["id"], "size", "risk"]
        found = build([spent(5, "1", step, 1.0) for step in ids], "", "2026-12-20", None, None)
        self.assertEqual(sorted(s["step"] for s in found["steps"]), sorted(ids))

    def test_only_the_keys_workshop_gives_runs_on_a_pr_or_a_sweep_are_left_out_of_the_work_items(self):
        keys = ["ci-cache", "pr-template", "reply-all", "sweep-up", "conflict-map", "CI-12", "ci-9", "pr-3", "reply-4", "conflict-5", "sweep-docs-20261205"]
        log = [e for key in keys for e in (spent(5, key, "build", 1.0), ev("finished", 5, key=key, pr="u"))]
        found = build(log, "", "2026-12-20", None, None)
        self.assertEqual((found["tickets"]["finished"], found["tickets"]["other_runs_finished"]), (6, 5))

    def test_an_analysis_run_is_counted_apart_from_the_work_items(self):
        log = [spent(5, "1", "build", 2.0), ev("finished", 5, key="1", pr="u", pipeline="ticket"), spent(5, "2", "write-up", 1.0), spent(4, "prep-2", "grill-plan", 0.5), ev("finished", 5, key="2", pr="", pipeline="analysis")]
        found = build(log, "", "2026-12-20", None, None)
        self.assertEqual((found["tickets"]["finished"], found["tickets"]["other_runs_finished"], found["tickets"]["cost_usd"]), (1, 0, spread(2.0)))
        self.assertEqual(found["analysis"], {"finished": 1, "cost_usd": spread(1.5)})

    def test_a_work_item_with_no_priced_round_is_left_out_of_the_spread_and_counted_as_unpriced(self):
        log = [spent(5, "1", "build", 2.0), ev("finished", 5, key="1", pr="u"), spent(5, "2", "build", None), ev("finished", 5, key="2", pr="u"), spent(5, "3", "build", 1.0), spent(5, "3", "tasks", None), ev("finished", 5, key="3", pr="u")]
        found = build(log, "", "2026-12-20", None, None)
        self.assertEqual((found["tickets"]["cost_usd"], found["tickets"]["unpriced"]), (spread(2.0, 1.0), 2))
        none = build([e for e in log if e["key"] == "2"], "", "2026-12-20", None, None)
        self.assertEqual((none["tickets"]["cost_usd"], none["tickets"]["unpriced"], none["repos"][0]["cost_usd"]), (NONE, 1, NONE))

    def test_a_split_and_a_preparation_with_no_priced_round_are_left_out_of_their_spreads(self):
        log = [ev("split", 5, key="1", parts=["2"]), spent(5, "1", "build", None), spent(5, "2", "build", None), ev("finished", 5, key="1", pr="u"), ev("finished", 6, key="2", pr="u"),
               ev("sized", 3, key="prep-9", size="M", by="you", suggested=""), spent(3, "prep-9", "design", None), ev("signed_off", 3, 1, key="prep-9", step="design", section="Design")]
        found = build(log, "", "2026-12-20", None, None)
        self.assertEqual((found["splits"]["count"], found["splits"]["spend_usd"]), (1, NONE))
        self.assertEqual([p["cost_usd"] for p in found["prepare"] if p["size"] == "M"], [NONE, NONE, NONE])

    def test_repos_are_numbered_from_the_first_appearance_in_the_whole_log_and_pseudo_repos_get_none(self):
        log = [spent(5, "x", "tasks", 1.0, repo="chat"), spent(5, "lead", "lead", 1.0, repo="workshop"), spent(5, "1", "tasks", 1.0, repo="zeta", hour=1), spent(5, "1", "tasks", 1.0, repo="alpha", hour=2), spent(5, "3", "tasks", 1.0, repo="alpha", hour=3)]
        log += [ev("finished", 5, repo=repo, key=key, pr="u") for repo, key in (("alpha", "1"), ("alpha", "3"), ("zeta", "1"))]
        self.assertEqual([(r["repo"], r["tickets"]) for r in build(log, "", "2026-12-20", None, None)["repos"]], [("repo-1", 1), ("repo-2", 2)])
        self.assertEqual([(r["repo"], r["tickets"]) for r in build(log, "2026-12-06", "2026-12-20", None, None)["repos"]], [("repo-1", 0), ("repo-2", 0)])

    def test_the_output_keys_are_the_allowlist_and_the_doc_lists_the_same(self):
        log = [*LOG, ev("claimed", 5, key="a", override=False, restart=False), ev("shadow", 5, key="a", step="handover", verdict="passes", source="ticket", head="h"), ev("merged", 6, key="a", head="h"), ev("sized", 3, key="prep-9", size="M", by="you", suggested=""), ev("signed_off", 3, 1, key="prep-9", step="design", section="Design"),
               finding(5, "F1", "note", "fixed", ""), finding(5, "F2", "blocking", "fixed", "") | {"cause": "plan"}, ev("scored", 6, key="1", scorer="s", target="run", label="good", score=1.0, passed=True, step_model="", week="2026-W50"),
               ev("step", 6, key="a", step="qa", state="running", arm="main", model="", share=30),
               ev("claimed", 6, key="v", override=False, restart=False, version="0123456789ab"), ev("step", 6, key="v", step="qa", state="done", verdict="PASS")]
        found = build(log, "", "2026-12-20", "c" * 40, "2.1.5")
        keys = set(paths(found))
        self.assertEqual(keys - FIELDS, set())
        self.assertEqual(FIELDS - keys, set(), "a field that no figure in this log reaches")
        listed = set(re.findall(r"^\| `([^`]+)` \|", DOC.read_text(encoding="utf-8").split("## Fields")[1], re.MULTILINE))
        self.assertEqual((listed - FIELDS, FIELDS - listed), (set(), set()))

    def test_every_text_value_is_from_a_fixed_list_or_a_number_day_or_version(self):
        found = build([*every_event(), *LOG], "", "2026-12-20", "d" * 40, "2.1.5")
        fixed = share.STEPS | share.WHAT | share.SOURCES | share.CELLS | share.MODELS | share.STOP_KINDS | share.KINDS | {*causes.CAUSES, *causes.CAUSE_SOURCES, *causes.FINDING_CAUSES, causes.UNKNOWN} | {"main", "trial", "other", "unset", "you", "drafted", "talked", "staged", "not recorded", "S", "M", "L"}
        for text in texts(found):
            self.assertTrue(text in fixed or re.fullmatch(r"(?:repo|scorer)-\d+|\d{4}-W\d{2}|\d{4}-\d{2}-\d{2}|[0-9a-f]{12}|[0-9a-f]{40}|\d+\.\d+\.\d+", text), text)


if __name__ == "__main__":
    unittest.main()
