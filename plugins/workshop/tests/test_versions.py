import isolation  # noqa: F401
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cli_patch import cli_patch  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop import events  # noqa: E402
from workshop.engine import Engine, Park  # noqa: E402
from workshop.features import otel, versions  # noqa: E402
from workshop.pipeline import expand, load, validate  # noqa: E402
from workshop.store import Store  # noqa: E402


def pipeline(*steps, **tables):
    return validate(expand({"steps": list(steps or ("tasks", "implement")), "step": tables}, "x"))


class Folders(unittest.TestCase):
    """A repo folder with its own prompt and workflow.md, beside settings of yours that are empty."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(self.root / "yours/config.toml"), "XDG_STATE_HOME": folder.name, **{f"WORKSHOP_{name}": str(self.root / "yours" / name.lower()) for name in ("PROMPTS", "PIPELINES", "REPOS")}})
        patch.start()
        self.addCleanup(patch.stop)
        self.repo = self.checkout("here")

    def checkout(self, name):
        path = self.root / name
        self.write(path, ".workshop/prompts/tasks.md", "Plan it.")
        self.write(path, ".workshop/workflow.md", "Be brief.")
        return path

    def write(self, root, name, text):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


class Hash(Folders):
    def digest(self, found=None, cell="", settings=None, path=None):
        return versions.digest(found or pipeline(), cell, settings or {}, path or self.repo, "r")

    def test_it_is_twelve_hex_characters_and_the_same_from_two_folders(self):
        self.assertRegex(self.digest(), r"\A[0-9a-f]{12}\Z")
        self.assertEqual(self.digest(), self.digest(path=self.checkout("elsewhere/deeper")))

    def test_a_setting_the_order_or_the_cell_changes_it(self):
        cell = {"max_usd": 5, "independent_review": False}
        base = self.digest(cell="S-low", settings=cell)
        for name, found in {
            "a step setting": self.digest(pipeline(implement={"effort": "low"}), "S-low", cell),
            "the order": self.digest(pipeline("implement", "tasks"), "S-low", cell),
            "the cell's name": self.digest(cell="M-low", settings=cell),
            "max_usd": self.digest(cell="S-low", settings=cell | {"max_usd": 6}),
            "independent_review": self.digest(cell="S-low", settings=cell | {"independent_review": True}),
        }.items():
            with self.subTest(name):
                self.assertNotEqual(found, base)

    def test_an_edit_to_what_the_run_reads_changes_it(self):
        base = self.digest()
        for name in (".workshop/workflow.md", ".workshop/prompts/tasks.md"):
            with self.subTest(name):
                self.write(self.repo, name, f"Changed {name}.")
                self.assertNotEqual(self.digest(), base)
                base = self.digest()

    def test_a_prompt_no_step_uses_leaves_it_alone(self):
        base = self.digest()
        self.write(self.repo, ".workshop/prompts/security.md", "Look hard.")
        self.assertEqual(self.digest(), base)

    def test_a_file_workshop_adds_counts_where_the_pipeline_has_such_a_step(self):
        real = versions.contract_text
        edited = lambda added: lambda name, repo="": real(name, repo) + ("More." if name == added else "")
        rubric = pipeline(implement={"rubric": "high-risk"})
        for name, found, counts in (("rubric.md", rubric, True), ("rubric.md", pipeline(), False), ("asking.md", pipeline(), True), ("contract.md", pipeline(), True), ("reports.md", pipeline(), True)):
            with self.subTest(name, counts=counts):
                before = self.digest(found)
                with mock.patch.object(versions, "contract_text", edited(name)):
                    self.assertEqual(self.digest(found) != before, counts)


class Claimed(Folders):
    def setUp(self):
        super().setUp()
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)

    def start(self, key, **how):
        self.engine.start("r", key, self.repo, "main", pipeline(), self.source, **how)

    def logged(self):
        return [e for e in self.engine.store.history() if e["type"] == "claimed"]

    def test_two_starts_share_a_version_until_a_prompt_changes(self):
        self.start("1")
        self.start("2")
        self.write(self.repo, ".workshop/prompts/tasks.md", "Plan it twice.")
        self.start("3")
        first, second, third = (e["version"] for e in self.logged())
        self.assertEqual(first, second)
        self.assertNotEqual(third, first)

    def test_the_cells_settings_reach_the_hash(self):
        self.start("1", cell="S-low", settings={"max_usd": 5})
        self.start("2", cell="S-low", settings={"max_usd": 6})
        first, second = (e["version"] for e in self.logged())
        self.assertNotEqual(first, second)

    def test_a_missing_prompt_still_stops_before_the_claim(self):
        found = pipeline()
        found["steps"][0]["prompt"] = "gone.md"
        self.source.claim = mock.Mock()
        with self.assertRaises(Park):
            self.engine.start("r", "1", self.repo, "main", found, self.source)
        self.source.claim.assert_not_called()

    def test_a_gate_you_approve_leaves_the_pass_rate_alone(self):
        run = self.engine.start("r", "1", self.repo, "main", load("gated"), self.source)
        (self.engine.store.files(run) / "tasks.md").write_text("## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\nVERDICT: READY\n", encoding="utf-8")
        self.tools.statuses[run.agent] = "idle"
        self.engine.approve(self.engine.advance(run))
        history = self.engine.store.history()
        self.assertIn("APPROVED", [e.get("verdict") for e in history])
        row = versions.rows(history)[0]
        self.assertEqual((row["verdicts"], row["passed"]), (1, 1))

    def test_the_otel_record_holds_it(self):
        self.start("1")
        line = self.logged()[0]
        sent = otel.record(line, events.table(), 0)["attributes"]
        self.assertIn({"key": "version", "value": {"stringValue": line["version"]}}, sent)


class Begin(unittest.TestCase):
    def test_a_start_hands_the_engine_its_cells_settings(self):
        engine = mock.Mock()
        engine.store.sized.return_value, engine.store.rated.return_value = "M", "low"
        cell = {"max_usd": 7, "independent_review": True}
        with cli_patch("make_source") as tickets, cli_patch("choose", return_value=("M-low", cell, {"name": "ticket", "steps": []}, False)):
            tickets.return_value.body.return_value = ""
            cli.begin(engine, {"repos": {"r": {"path": "/x"}}}, "r", "DE-1", floor="")
        self.assertEqual(engine.start.call_args.kwargs["settings"], cell)


def ev(kind, day, key, **fields):
    return {"at": f"2026-12-{day:02d}T00:00:00Z", "type": kind, "repo": "r", "key": key, **fields}


def run(day, key, version, verdicts, usd, cell="M-low", minutes=2.0):
    """One start: a round for each verdict, each at the price."""
    found = [ev("claimed", day, key, version=version), ev("profiled", day, key, cell=cell)]
    for verdict in verdicts:
        found += [ev("step", day, key, step="qa", state="running"), ev("spent", day, key, step="qa", usd=usd, minutes=minutes, tokens_in=1, tokens_out=1), ev("step", day, key, step="qa", state="done", verdict=verdict)]
    return found


OLDER = [ev("claimed", 1, "0"), ev("step", 1, "0", step="qa", state="done", verdict="PASS")]
LOG = [*OLDER, *run(2, "1", "aaaaaaaaaaaa", ["PASS", "FAILED"], 1.0), *run(3, "2", "aaaaaaaaaaaa", ["PASS"], 3.0), *run(4, "3", "bbbbbbbbbbbb", ["PASS"], 0.5)]


class Rows(unittest.TestCase):
    def test_each_version_has_its_cell_first_day_and_figures(self):
        first, second = versions.rows(LOG)
        self.assertEqual(first, {"version": "aaaaaaaaaaaa", "cell": "M-low", "first_day": "2026-12-02", "runs": 2, "verdicts": 3, "passed": 2, "judged": 0, "matched": 0, "false_approvals": 0, "missed_savings": 0, "pass_rate": 0.6667, "rounds": 3, "usd": 5.0, "minutes": 6.0, "unpriced": False})
        self.assertEqual((second["version"], second["runs"], second["pass_rate"], second["usd"]), ("bbbbbbbbbbbb", 1, 1.0, 0.5))

    def test_an_overturned_verdict_is_a_false_approval_of_its_own_runs_version(self):
        shadow = ev("shadow", 2, "1", step="handover", verdict="passes", source="ticket", head="h")
        log = [*run(2, "1", "aaaaaaaaaaaa", [], 0), shadow, ev("merged", 3, "1", head="changed"), *run(4, "3", "bbbbbbbbbbbb", [], 0)]
        found = [(row["judged"], row["matched"], row["false_approvals"], row["missed_savings"]) for row in versions.rows(log)]
        self.assertEqual(found, [(1, 0, 1, 0), (0, 0, 0, 0)])

    def test_a_restarted_run_counts_under_each_start(self):
        found = versions.rows([*run(2, "1", "aaaaaaaaaaaa", ["FAILED"], 1.0), *run(3, "1", "bbbbbbbbbbbb", ["PASS"], 2.0)])
        self.assertEqual([(row["version"], row["runs"], row["passed"], row["usd"]) for row in found], [("aaaaaaaaaaaa", 1, 0, 1.0), ("bbbbbbbbbbbb", 1, 1, 2.0)])

    def test_only_the_verdict_of_an_agents_round_counts(self):
        done = lambda step, verdict: ev("step", 2, "1", step=step, state="done", verdict=verdict)
        check = ev("spent", 2, "1", step="lint", check=True, usd=0.0, minutes=0.0, tokens_in=1, tokens_out=1)
        log = [*run(2, "1", "aaaaaaaaaaaa", ["PASS"], 1.0), done("handover", "APPROVED"), done("copilot", "COMMENTS"), done("copilot", "ANSWERED"), done("qa", "PASS"), check, done("lint", "FAILED")]
        row = versions.rows(log)[0]
        self.assertEqual((row["verdicts"], row["passed"], row["rounds"]), (1, 1, 1))

    def test_a_skipped_review_is_no_round(self):
        log = [*run(2, "1", "aaaaaaaaaaaa", [], 0), ev("review_skipped", 2, "1", step="security", head="h"), ev("step", 2, "1", step="security", state="done", verdict="PASS")]
        self.assertEqual(versions.rows(log)[0]["verdicts"], 0)


class Command(unittest.TestCase):
    def printed(self, log, *args):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "config.toml").write_text("[repos]\n", encoding="utf-8")
            engine = mock.Mock()
            engine.store.history.return_value = log
            with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": f"{tmp}/config.toml", "XDG_STATE_HOME": tmp}), cli_patch("Engine", return_value=engine), contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["stats", "--by-version", *args]), 0)
        return out.getvalue().strip()

    def test_each_version_is_a_line(self):
        self.assertEqual(self.printed(LOG).splitlines(), [
            "aaaaaaaaaaaa (M-low, first seen 2026-12-02): 2 runs, pass rate 67% of 3, 3 rounds, $2.50 and 3.0 min a run, shadow verdicts: 0 judged, 0 matched, 0 false approvals, 0 missed savings",
            "bbbbbbbbbbbb (M-low, first seen 2026-12-04): 1 runs, pass rate 100% of 1, 1 rounds, $0.50 and 2.0 min a run, shadow verdicts: 0 judged, 0 matched, 0 false approvals, 0 missed savings"])

    def test_json_is_one_object_with_the_rows(self):
        self.assertEqual(json.loads(self.printed(LOG, "--json")), {"versions": versions.rows(LOG)})

    def test_a_log_of_older_lines_says_so_in_one_line(self):
        self.assertEqual(self.printed(OLDER), versions.NO_VERSION)


if __name__ == "__main__":
    unittest.main()
