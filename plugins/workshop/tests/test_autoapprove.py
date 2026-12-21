import isolation  # noqa: F401
import contextlib
import io
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import autoapprove  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.launch import auto_approve_for  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from workshop.shadow import Policy  # noqa: E402
from workshop.stats import stats  # noqa: E402
from workshop.store import Run, Store  # noqa: E402

START = datetime(2026, 10, 1, tzinfo=UTC)
CFG = {"repos": {"r": {"auto_approve": ["ticket"]}}}


def event(kind, key="1", day=0, repo="r", **fields):
    return {"at": f"{START + timedelta(days=day):%Y-%m-%dT%H:%M:%SZ}", "type": kind, "repo": repo, "key": key, **fields}


def run(key, verdict="passes", merged="a", source="ticket", repo="r"):
    """A delivery handed over at head `a`, then merged at `merged`."""
    return [event("shadow", key, repo=repo, step="handover", verdict=verdict, source=source, head="a"), event("merged", key, repo=repo, head=merged)]


def runs(count, prefix="", **how):
    return [e for n in range(count) for e in run(f"{prefix}{n}", **how)]


def why(events, days=1):
    return autoapprove.eligibility(events, "r", "ticket", (START + timedelta(days=days)).timestamp())[2]


class Eligibility(unittest.TestCase):
    def test_enough_matched_runs_make_a_source_eligible(self):
        self.assertEqual(why(runs(20)), [])
        self.assertEqual(why(runs(19) + run("x", merged="b")), [])  # 95% exactly

    def test_too_few_runs_and_the_sixty_day_route(self):
        self.assertIn("19 judged", why(runs(19))[0])
        self.assertEqual(why(runs(10), days=60), [])
        self.assertIn("9 judged", why(runs(9), days=60)[0])
        self.assertIn("10 judged", why(runs(10), days=59)[0])

    def test_a_missed_saving_never_blocks_and_a_false_approval_does(self):
        self.assertEqual(why(runs(18) + runs(2, "x", verdict="asks")), [])
        self.assertEqual(why(runs(18) + runs(2, "x", merged="b")), ["under 95% free of false approvals"])

    def test_stats_counts_the_missed_savings_apart(self):
        said = autoapprove.lines(runs(17) + runs(3, "x", verdict="asks"), CFG, (START + timedelta(days=1)).timestamp())
        self.assertIn("r/ticket: 17 matched of 20 judged, eligible, 3 missed savings", said[1])

    def test_a_no_at_a_gate_or_a_revert_rules_it_out(self):
        self.assertEqual(why(runs(20) + [event("intervened", what="reject", step="approve")]), ["you said no at a gate: 1"])
        self.assertEqual(why(runs(20) + [event("reverted", pr="u", commit="c")]), ["reverted: 1"])

    def test_a_reset_restarts_the_record(self):
        reverted = [*runs(20), event("reverted", pr="u", commit="c")]
        reset = [*reverted, event("auto_reset", "auto_approve", day=1, source="ticket")]
        self.assertIn("0 judged", why(reset)[0])
        self.assertEqual(why(reset + runs(20, "new")), [])
        self.assertIn("10 judged", why(reset + runs(10, "new"), days=60)[0])  # the 60 days start again too

    def test_another_repo_or_source_doesnt_count(self):
        others = runs(20, "a", source="deps") + runs(20, "b", repo="other")
        others += [event("reverted", "a1", pr="u", commit="c"), event("reverted", "b1", repo="other", pr="u", commit="c")]
        self.assertIn("19 judged", why(runs(19) + others)[0])
        self.assertEqual(why(runs(20) + others), [])

    def test_the_counts_are_the_ones_stats_shows(self):
        events = runs(3) + runs(2, "m", verdict="asks") + run("f", merged="b") + run("open")[:1]
        events += [event("restacked", "s", onto="x")] + run("s")[:1] + [event("restacked", "s", onto="x")] + run("s")[1:]
        events += run("0")  # a second look at the same claim isn't counted again
        matched, judged, _ = autoapprove.eligibility(events, "r", "ticket", 0)
        spent = event("spent", step="implement", model="m", tokens_in=1, tokens_out=1, minutes=1, usd=1, turns=1)
        self.assertEqual((matched, judged), (3, 6))
        self.assertIn(f"ticket: {judged} judged, {matched} matched", stats([*events, spent]))


class Switch(unittest.TestCase):
    def test_it_is_off_unless_named_and_a_wrong_value_names_none(self):
        self.assertEqual(autoapprove.on("r", {}), [])
        self.assertEqual(autoapprove.on("r", {"auto_approve": ["ticket", "deps", "own"], "sweeps": {"own": "7d"}}), ["ticket", "deps", "own"])
        for value in ("ticket", ["made-up"], True):
            self.assertTrue(autoapprove.bad("r", {"auto_approve": value}), value)
            self.assertEqual(autoapprove.on("r", {"auto_approve": value}), [])

    def test_the_engine_reads_the_switch_from_your_config(self):
        found = auto_approve_for({"repos": {**CFG["repos"], "bad": {"auto_approve": "ticket"}}})
        self.assertEqual([found(Run(repo, "1", "/r", "main", {"steps": []})) for repo in ("r", "bad", "gone")], [["ticket"], [], []])

    def test_the_command_line_hands_the_switch_to_the_engine(self):
        home = Path(tempfile.mkdtemp())
        (home / "config.toml").write_text('[repos.r]\npath = "/nowhere"\nauto_approve = ["ticket"]\n')
        with mock.patch.dict("os.environ", {"WORKSHOP_CONFIG": str(home / "config.toml"), "XDG_STATE_HOME": str(home)}), cli_patch("Engine") as engine, contextlib.redirect_stdout(io.StringIO()):
            main(["stats"])
        self.assertEqual(engine.call_args.kwargs["auto_approve_for"](Run("r", "1", "/r", "main", {"steps": []})), ["ticket"])

    def test_stats_names_each_source_switched_on_and_why_not(self):
        said = autoapprove.lines(run("1"), CFG, START.timestamp())
        self.assertIn("r/ticket: 1 matched of 1 judged, not eligible (1 judged", said[1])
        self.assertEqual(autoapprove.lines(run("1"), {"repos": {"r": {}}}, START.timestamp()), [])

    def test_the_reset_is_logged_and_refuses_an_unknown_source(self):
        store = Store(Path(tempfile.mkdtemp()))
        autoapprove.reset(store, CFG, "r", "deps")
        [logged] = store.history()
        self.assertEqual((logged["type"], logged["repo"], logged["source"]), ("auto_reset", "r", "deps"))
        for name, source in (("r", "made-up"), ("nope", "ticket")):
            with self.assertRaises(KeyError):
                autoapprove.reset(store, CFG, name, source)

    def test_the_commands_reach_stats_and_the_reset(self):
        home = Path(tempfile.mkdtemp())
        (home / "config.toml").write_text('[repos.r]\npath = "/nowhere"\nauto_approve = ["ticket"]\n')
        out = io.StringIO()
        with mock.patch.dict("os.environ", {"WORKSHOP_CONFIG": str(home / "config.toml"), "XDG_STATE_HOME": str(home)}), contextlib.redirect_stdout(out):
            self.assertEqual((main(["reset-auto", "r", "ticket"]), main(["stats"])), (0, 0))
        self.assertIn("r/ticket: 0 matched of 0 judged, not eligible", out.getvalue())
        self.assertEqual([e["type"] for e in Store(home / "workshop").history()], ["auto_reset"])


class NeverAuto(unittest.TestCase):
    def test_security_names_always_ask(self):
        for path in ("security.py", "jwt.py", "app/oauth/x.py", "Secrets.yml", "a/crypto/b.go", "tokens.ts", "password_reset.py", "credentials.py"):
            self.assertTrue(Policy().never_auto(path), path)
        self.assertEqual(Policy().never_auto("utils.py"), [])


if __name__ == "__main__":
    unittest.main()
