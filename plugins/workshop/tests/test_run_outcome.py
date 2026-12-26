import isolation  # noqa: F401
import ast
import contextlib
import io
import json
import os
import random
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from board_fakes import event  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools, to_draft  # noqa: E402
from workshop import __main__ as cli  # noqa: E402
from workshop.boardview import WORK, doing, run_style, stage_state  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_landing import PROD_CHECK  # noqa: E402
from workshop.events import ended_as, render  # noqa: E402
from workshop.features import shipped, week_figures  # noqa: E402
from workshop.features.hide_tokens import HIDDEN  # noqa: E402
from workshop.learn import ledger  # noqa: E402
from workshop.outcomes import merged_prs  # noqa: E402
from workshop.stats import _outcomes, _shadow, shadow_verdicts, stats, stats_data  # noqa: E402
from workshop.store import FORMAT, Run, Store, run_fields, run_from, write_json  # noqa: E402
from workshop.tools import ToolError  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
URL = "https://example.test/o/r/pull/9"
BLOCKING = "## Findings\n\n### F1 blocking: a fault\n\nIn `a.py:1`.\n\nVERDICT: CHANGES_NEEDED\n"
SAFE = "## Findings\n\n## Not tested\n\nThe browser.\n\nVERDICT: SAFE\n"
ANALYSIS = {"name": "analysis", "steps": [{"id": "report", "kind": "agent", "prompt": "tasks.md"}]}
NEW = ("outcome", "outcome_text")
# Each old ending: its fields, the outcome, then its label, word, colour and stage mark on the board as they were before `outcome`.
SHAPES = [
    ({"landed": "merged", "deployed": "prod", "merged_by": "me", "pr": URL}, "released", "in prod", "done", "dim", "●"),
    ({"landed": "merged", "merged_by": "me", "pr": URL}, "merged", "merged", "merged", "dim", "●"),
    ({"landed": "merged", "pr": URL, "fixing": True}, "merged", "merged", "merged", "dim", "●"),
    ({"landed": "merged", "pr": URL, "reviewing": True, "reviewed": "b", "posted": "a"}, "merged", "merged", "merged", "dim", "●"),
    ({"landed": "closed", "pr": URL}, "dropped", "closed", "closed", "dim", "●"),
    ({"landed": "dropped", "reason": "Not needed."}, "dropped", "dropped", "dropped", "dim", "◐"),
    ({"landed": "dropped", "preparing": True}, "dropped", "dropped", "dropped", "dim", "◐"),
    ({"landed": "reviewed", "pr": URL, "reviewing": True, "independent": True}, "reviewed", "reviewed", "done", "dim", "●"),
    ({"reviewing": True, "pr": URL, "reviewed": "a", "posted": "a"}, "reviewed", "posted", "done", "on-others", "●"),
    ({"reviewing": True, "pr": URL, "reviewed": "a", "posted": "a", "landed": "merged"}, "reviewed", "merged", "merged", "dim", "●"),
    ({"replying": True, "pr": URL, "replied": True}, "reviewed", "replied", "done", "on-others", "●"),
    ({"replying": True, "pr": URL, "replied": True, "landed": "closed"}, "reviewed", "closed", "closed", "dim", "●"),
    ({"landed": "swept", "sweeping": "learn"}, "swept", "swept", "done", "dim", "●"),
    ({"landed": "done", "pipeline": ANALYSIS}, "analysed", "done", "done", "dim", "●"),
    *(({"landed": word, "preparing": True}, "analysed", word, "done", "dim", "●") for word in ("queued", "designed", "planned", "prepared", "scoped")),
    # None of these has ended.
    ({"pr": URL, "opened": True}, "", "in review", "waiting", "on-others", "●"),
    ({"pr": URL, "opened": True, "deployed": "preprod", "merged_by": "me"}, "", "preprod", "preprod", "on-others", "●"),
    ({"state": "working", "pr": URL, "merged_by": "me", "deployed": "prod"}, "", "prod", "working", "on-green", "◐"),
    ({"landed": "green", "pr": URL, "fixing": True}, "", "green", "done", "dim", "●"),
    ({"replying": True, "pr": URL}, "", "drafted", "check", "on-others", "●"),
    ({"state": "held", "held_as": "stop", "reviewing": True, "pr": URL, "reviewed": "a", "posted": "a"}, "", "held", "held", "on-red", "◐"),
]


def made(fields, key="7"):
    return Run(**{"repo": "r", "key": key, "repo_path": "/", "base": "main", "pipeline": to_draft(), "state": "finished"} | fields)


def before(run):
    """The run as a version with no `outcome` saved it."""
    saved = json.loads(json.dumps({name: value for name, value in vars(run).items() if name not in NEW} | {"format": FORMAT}))
    return run_from(json.dumps(saved), Path("r--7.json"))


class Ends(unittest.TestCase):
    """Each ending through the engine. Every save is checked against the older fields it writes, so the two never part on disk."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.now = Path(tmp.name), 1000.0
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.tools.work.mkdir(exist_ok=True)
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: self.now)
        self.store, save = self.engine.store, self.engine.store.save

        def checked(run):
            save(run)
            self.assertEqual(json.loads(self.store.path(run.repo, run.key).read_text())["outcome"], before(run).outcome, vars(run))

        self.store.save = checked

    def run_of(self, **fields):
        run = made({"repo_path": str(self.root), "pr": URL, "step": 5, "worktree": str(self.tools.work)} | fields)
        self.store.save(run)
        return run

    def merges(self, base="main", state="MERGED", body=""):
        self.tools.pr = {"state": state, "isDraft": False, "reviewDecision": "", "headRefOid": "one", "baseRefName": base, "body": body, "mergeCommit": {"oid": "abc"}}

    def check(self, run, outcome, kind, text):
        """It ended so on disk, in the one event that ended it and in JSON."""
        saved = self.store.load(run.repo, run.key)
        self.assertEqual((saved.stands, saved.outcome, saved.outcome_text), ("finished", outcome, text))
        carried = [(e["type"], e["outcome"]) for e in self.store.events(run) if e["type"] != "finding" and "outcome" in e]
        self.assertEqual(carried, [(kind, outcome)])
        self.assertEqual({name: run_fields(saved)[name] for name in NEW}, {"outcome": outcome, "outcome_text": text})

    def open(self, run):
        saved = self.store.load(run.repo, run.key)
        self.assertEqual((saved.outcome, saved.outcome_text), ("", ""))
        self.assertFalse([e for e in self.store.events(run) if "outcome" in e])

    def test_released_once_it_reaches_prod(self):
        self.merges("dev")
        run = self.engine.land(self.run_of(opened=True))
        self.open(run)
        self.tools.reaches, self.now = True, self.now + PROD_CHECK
        self.check(self.engine.land(run), "released", "landed", "Its PR merged and reached prod.")

    def test_merged_to_a_branch_that_is_no_environment(self):
        self.merges("release-1")
        self.check(self.engine.land(self.run_of(opened=True)), "merged", "landed", "Its PR merged.")

    def test_a_closed_pr_is_dropped(self):
        self.merges(state="CLOSED")
        run = self.engine.land(self.run_of(opened=True))
        self.assertEqual(run.landed, "closed")
        self.check(run, "dropped", "landed", "Its PR closed without a merge.")

    def test_dropped_says_why_as_the_log_does_with_no_token_in_it(self):
        token = "ghp_" + "a1B2" * 9
        for reason, text in (("Not needed.", "Not needed."), ("", "No reason was given."), (f"It held {token}", f"It held {HIDDEN}")):
            with self.subTest(reason):
                self.setUp()
                self.check(self.engine.drop(self.run_of(stands="stop", pr=""), reason), "dropped", "dropped", text)

    def test_a_drop_after_the_merge_ends_nothing_until_it_lands(self):
        self.merges(body="## After merge\n\n- x")
        run = self.engine.land(self.run_of(opened=True))
        run.stands = "stop"
        run = self.engine.drop(run, "Enough.")
        self.assertIn("dropped", [e["type"] for e in self.store.events(run)])
        self.open(run)
        self.check(self.engine.land(run), "released", "landed", "Its PR merged and reached prod.")

    def test_a_posted_review_and_a_sent_reply_stay_reviewed_once_the_pr_lands(self):
        for fields, end, kind, text in (
            ({"reviewing": True, "reviewed": "abc"}, self.posted, "posted", "Its review went out."),
            ({"replying": True}, self.replied, "replied", "Its replies went out."),
        ):
            for state in ("MERGED", "CLOSED"):
                with self.subTest(kind, state=state):
                    self.setUp()
                    run = self.run_of(**fields)
                    self.open(run)
                    end(run)
                    self.check(run, "reviewed", kind, text)
                    self.merges(state=state)
                    self.assertEqual(self.engine.land(run).landed, state.lower())
                    self.check(run, "reviewed", kind, text)

    def posted(self, run):
        self.engine.posted(run)

    def replied(self, run):
        self.engine.send_replies(run)

    def test_a_review_that_sent_nothing_ends_with_its_pr(self):
        self.merges()
        self.check(self.engine.land(self.run_of(reviewing=True, reviewed="abc")), "merged", "landed", "Its PR merged.")

    def test_a_review_posted_mid_round_has_not_ended_when_its_commit_cannot_be_read(self):
        run = self.run_of(stands="working", reviewing=True, reviewed="one", posted="one")
        with mock.patch.object(self.tools, "head", side_effect=ToolError("git failed")):
            self.engine._finish(run)
        self.open(run)
        self.assertTrue(self.store.load(run.repo, run.key).with_you)
        self.assertIn("reviewed commit: git failed", [e.get("reason") for e in self.store.events(run)])

    def test_a_sweep_and_an_analysis(self):
        self.check(self.finish(sweeping="learn", pr=""), "swept", "swept", "The sweep ended.")
        run = self.run_of(key="8", pipeline=ANALYSIS, step=1, pr="")
        (self.store.files(run) / "report.md").write_text("## Summary\n\nFine.\n")
        self.engine._finish(run)
        self.check(run, "analysed", "finished", "Its report is on the work item.")

    def finish(self, **fields):
        run = self.run_of(stands="working", **fields)
        self.engine._finish(run)
        return run

    def test_a_talk_is_analysed_and_says_where_it_left_the_work_item(self):
        for word in ("queued", "designed", "prepared"):
            with self.subTest(word):
                self.setUp()
                run = self.finish(preparing=True, key="prep-7", pr="", landed_as="" if word == "prepared" else word)
                self.assertEqual(run.landed, word)
                self.check(run, "analysed", "prepared", f"The talk ended, with its work item {word}.")

    def test_a_green_fix_ends_with_its_pr(self):
        for state, outcome, text in (("MERGED", "merged", "Its PR merged."), ("CLOSED", "dropped", "Its PR closed without a merge.")):
            with self.subTest(state):
                self.setUp()
                run = self.finish(fixing=True)
                self.assertEqual(run.landed, "green")
                self.open(run)
                self.merges(state=state)
                self.check(self.engine.follow_green(run), outcome, "landed", text)

    def test_a_fix_still_at_work_ends_with_its_pr(self):
        run = self.run_of(key="ci-9", stands="working", fixing=True)
        self.engine._end_fixes(URL, "merged")
        self.check(run, "merged", "landed", "Its PR merged.")

    def judged(self, text, **fields):
        run = self.run_of(key="rev-9", stands="working", step=1, pipeline={"name": "x", "steps": [{"id": "read", "kind": "agent", "prompt": "tasks.md", "report": "read"}]}, reviewing=True, independent=True, read_head="one", start="one", **fields)
        report = self.engine._report(run, run.pipeline["steps"][-1])
        report.write_text(text)
        run.judged_at = report.lstat().st_ctime_ns
        return run

    def test_a_second_ai_review_and_a_second_check(self):
        run = self.judged(BLOCKING)
        self.merges(state="OPEN")
        self.engine._finish(run)
        self.check(run, "reviewed", "independent_verdict", "The second AI review asked for changes.")
        self.engine.card_late(run, BLOCKING)  # its PR merged since, so it goes to you
        saved = self.store.load("r", run.key)
        self.assertEqual((saved.stands, saved.landed, saved.outcome, saved.outcome_text), ("wait", "", "", ""))
        self.setUp()
        run = self.judged(SAFE, check_of="7")
        self.engine._finish(run)
        self.check(run, "reviewed", "independent_verdict", "The second check said safe.")

    def test_a_review_whose_pr_merged_first_waits_for_you(self):
        run = self.judged(BLOCKING)
        self.merges()
        self.engine._finish(run)
        self.assertEqual(run.stands, "wait")
        self.open(run)

    def test_a_merge_offer_ends_once_you_settle_it(self):
        run = self.judged("## Findings\n\nVERDICT: PASS\n")
        self.engine._finish(run)
        self.open(run)
        self.check(self.engine.close_offer(run, "Merged."), "reviewed", "answered", "You settled what the second AI review asked.")

    def test_a_review_that_a_writer_cuts_off_is_dropped(self):
        self.run_of(key="rev-9", stands="wait", step=0, reviewing=True, independent=True)
        self.engine._end_review("r", URL)
        self.check(self.store.load("r", "rev-9"), "dropped", "dropped", "Another run is changing the PR. The review starts again after it.")

    def test_a_word_that_ends_nothing_is_refused(self):
        with self.assertRaisesRegex(ValueError, "paused ends no run like r/7"):
            made({}).conclude("paused")


def writes(tree):
    """Each write to a field, outside the methods of `Run`: the function, the field and the value where it's written out."""
    owner = {id(n): f.name for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) for n in ast.walk(f)}
    own = {id(n) for c in ast.walk(tree) if isinstance(c, ast.ClassDef) and c.name == "Run" for n in ast.walk(c)}
    for node in ast.walk(tree):
        pairs = []
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                several = isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple)
                pairs += zip(target.elts, node.value.elts) if several else [(one, None) for one in target.elts] if isinstance(target, ast.Tuple) else [(target, node.value)]
            pairs = [(target.attr, value) for target, value in pairs if isinstance(target, ast.Attribute)]
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("Run", "replace", "setattr"):
            pairs = [(k.arg, k.value) for k in node.keywords] + ([(ast.literal_eval(node.args[1]), node.args[2])] if node.func.id == "setattr" and isinstance(node.args[1], ast.Constant) else [])
        for name, value in pairs:
            said = value.value if isinstance(value, ast.Constant) else "?"
            if id(node) not in own:
                yield owner.get(id(node), ""), name, said


def marks(tree):
    """Each write to a field that marks an end."""
    return (one for one in writes(tree) if one[1] in ("landed", "replied", "posted", *NEW) or one[1] == "stands" and one[2] in ("finished", "?"))


class OneSetter(unittest.TestCase):
    # What marks no end: a handover, a restack, a green fix, a post of the last round cleared, and checks that stop or pass after the merge. Then what went out, which `conclude` reads next.
    ALLOWED = sorted([
        *[("engine.py", "_finish", "stands", "finished")] * 4, ("engine.py", "_finish", "landed", "green"), ("engine.py", "_finish", "posted", ""), ("engine_interventions.py", "_drop", "stands", "finished"),
        ("engine_reviews.py", "posted", "posted", "?"), ("engine_reviews.py", "send_replies", "replied", True), ("tools.py", "answer_thread", "posted", True),
        ("note.py", "note", "stands", "?"), ("store.py", "", "stands", "?"),  # a running run's own state put back, and the property itself
    ], key=str)

    def test_no_other_code_ends_a_run(self):
        found = [(path.name, *mark) for path in sorted((PLUGIN / "workshop").rglob("*.py")) for mark in marks(ast.parse(path.read_text(encoding="utf-8")))]
        self.assertEqual(sorted(found, key=str), self.ALLOWED, "end the run with `Run.conclude`")

    def test_a_new_place_is_caught(self):
        for line in ('run.stands, run.landed = "finished", "merged"', 'run.stands = "finished"', "run.landed = how", 'run.outcome = "merged"', "run.landed, run.reason = how", 'setattr(run, "landed", how)', 'replace(run, stands="finished")', "run.replied = True"):
            with self.subTest(line):
                self.assertTrue(list(marks(ast.parse(f"def end(run, how):\n    {line}"))))


class Loads(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))

    def test_each_old_shape_gets_its_outcome_and_keeps_its_words_on_the_board(self):
        for fields, outcome, label, word, colour, mark in SHAPES:
            with self.subTest(fields):
                run = before(made(fields))
                self.assertEqual((run.outcome, bool(run.outcome_text)), (outcome, bool(outcome)))
                self.assertEqual((run.label, doing(run), run_style(run), stage_state(run, [0])[0]), (label, word, colour, mark))

    def test_an_old_run_loads_the_same_twice_and_loading_writes_nothing(self):
        rng = random.Random(1204)
        for _ in range(300):
            fields, outcome, *_ = rng.choice(SHAPES)
            noise = {"reason": rng.choice(["", "x"]), "moved": rng.choice(["", "review"]), "claimed": rng.random() < 0.5, "sent": rng.randrange(3), "cleared": rng.random() < 0.5, "begun": rng.uniform(0, 9)}
            run, path = made(noise | fields), self.store.path("r", "7")
            write_json(path, {name: value for name, value in vars(run).items() if name not in NEW} | {"format": FORMAT})
            old, first = path.read_bytes(), self.store.load("r", "7")
            self.assertEqual((first.outcome, path.read_bytes()), (outcome, old))
            self.store.save(first)
            again = self.store.load("r", "7")
            self.assertEqual((again, again.outcome, again.outcome_text), (first, first.outcome, first.outcome_text))

    def test_a_saved_empty_outcome_never_hides_an_ending(self):
        for fields, outcome, label, word, *_ in SHAPES:
            with self.subTest(fields):
                saved = json.loads(json.dumps(vars(made(fields)))) | {"outcome": "", "outcome_text": "", "format": FORMAT}
                run = run_from(json.dumps(saved), Path("r--7.json"))
                self.assertEqual((run.outcome, bool(run.outcome_text), run.label, doing(run)), (outcome, bool(outcome), label, word))
                run = made({})
                vars(run).update(fields)
                self.store.save(run)
                self.assertEqual((run.outcome, self.store.load("r", "7")), (outcome, run))

    def test_a_closed_pr_is_not_marked_as_a_drop(self):
        marks = {landed: stage_state(made({"state": "working", "landed": landed, "pr": URL}), [0]) for landed in ("closed", "dropped")}
        self.assertEqual(marks, {"closed": ("◐", "green", "working"), "dropped": ("◐", "red", "dropped")})

    def test_the_three_json_commands_hold_both_fields(self):
        config = self.store.root / "config.toml"
        config.write_text(f"[repos.r]\npath = '{self.store.root}'\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.store.root), "WORKSHOP_CONFIG": str(config)}):
            store = Store(cli.state_root())
            store.save(made({"landed": "closed", "pr": URL}))
            store.save(made({"state": "held", "held_as": "stop", "reason": "Tests fail."}, "8"))
            said = {}
            for argv in (["status", "--json"], ["needs-you", "--json"], ["explain", "--json", "7"]):
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(cli.main(argv), 0)
                shown = json.loads(out.getvalue())
                said[argv[0]] = {run["key"]: (run["outcome"], run["outcome_text"]) for run in shown.get("runs", [shown])}
        closed, going = ("dropped", "Its PR closed without a merge."), ("", "")
        self.assertEqual(said, {"status": {"7": closed, "8": going}, "needs-you": {"8": going}, "explain": {"7": closed}})

    def test_what_conclude_writes_is_what_the_older_fields_say(self):
        rng = random.Random(1204)
        ended = 0
        for _ in range(500):
            sha = rng.choice(["", "a", "b"])
            run = made({"stands": rng.choice(["working", "stop", "finished"]), "deployed": rng.choice(["", "preprod", "prod"]), "pipeline": rng.choice([ANALYSIS, to_draft()])})
            for word in rng.choices(["", "merged", "closed", "dropped", "reviewed", "swept", "done", "queued"], k=1):
                run.preparing, run.replied, run.posted, run.reviewed = word == "queued", not word and rng.random() < 0.5, sha, rng.choice([sha, "c"])
                run.conclude("" if word == "done" and not run.analysing else word)
            self.assertEqual((run.outcome, run.outcome_text), (before(run).outcome, before(run).outcome_text), vars(run))
            ended += bool(run.outcome)
        self.assertGreater(ended, 200)

    def test_words_this_version_does_not_know(self):
        self.assertEqual(before(made({"landed": "paused"})).outcome, "")
        saved = vars(made({"landed": "merged"})) | {"format": FORMAT, "outcome": "archived", "outcome_text": "Put away."}
        run = run_from(json.dumps(saved), Path("r--7.json"))
        self.assertEqual((run.outcome, run.outcome_text), ("archived", "Put away."))


def log(outcomes):
    """Every old ending, each with a round it paid for. With `outcomes`, the event that ended each run carries it."""
    def end(kind, key, outcome="", **fields):
        return event(kind, key, **fields, **({"outcome": outcome} if outcomes and outcome else {}))

    def handed(key):
        return [event("shadow", key, step="handover", verdict="passes", source="ticket", head="h"), event("finished", key, pr=f"{URL}{key}", pipeline="ticket"), event("intervened", key, what="your-review", step="")]

    def merge(key):
        return event("merged", key, by="me", approved=False, head="h")

    endings = {
        "learn": [event("correction", "learn", correction="a", state="proposed"), event("correction", "learn", correction="b", state="approved", work_item="1"), event("correction", "learn", correction="c", state="approved", work_item="3"), event("correction", "learn", correction="d", state="approved", work_item="4"), end("swept", "learn", "swept")],
        "1": [*handed("1"), merge("1"), event("deployed", "1", environment="prod"), end("landed", "1", "released", state="merged")],
        "2": [*handed("2"), merge("2"), end("landed", "2", "merged", state="merged")],
        "3": [*handed("3"), end("landed", "3", "dropped", state="closed")],
        "4": [event("stop", "4", reason="x"), end("dropped", "4", "dropped", reason="x"), event("intervened", "4", what="drop", step="")],
        "5": [*handed("5"), merge("5"), event("dropped", "5", reason="after the merge"), end("landed", "5", "merged", state="merged")],
        "pr-6": [event("finished", "pr-6", pr=URL), end("posted", "pr-6", "reviewed"), event("landed", "pr-6", state="merged")],
        "reply-7": [event("finished", "reply-7", pr=URL), end("replied", "reply-7", "reviewed", replies=1), event("landed", "reply-7", state="closed")],
        "rev-8": [end("independent_verdict", "rev-8", "reviewed", verdict="CHANGES_NEEDED", blocking=["F1"], head="h")],
        "9": [end("finished", "9", "analysed", pr="", pipeline="analysis")],
        "prep-10": [event("wait", "prep-10", reason="x"), end("prepared", "prep-10", "analysed"), event("intervened", "prep-10", what="drop", step="")],
        "ci-11": [event("green", "ci-11"), end("landed", "ci-11", "merged", state="merged")],
        "12": [*handed("12"), event("finding", "12", step="ai-review", id="F1", outcome="dropped", round=1, model="m") | {"kind": "blocking"}],
    }
    start = lambda key: [event("claimed", key, override=False, restart=False), event("spent", key, step="build", model="m", usd=1.0, tokens_in=10, tokens_out=1, turns=1, minutes=2.0)]  # noqa: E731
    return [e for key, found in endings.items() for e in [*start(key), *found]]


def figures(events):
    """What `workshop stats`, the Shipped tab and the ledger of corrections say of the log."""
    data = stats_data(events)
    picked = {name: data[name] for name in ("tickets_finished", "analysis", "send_backs_per_merged", "merged_without_approval", "corrections")}
    waits = (data["interventions"]["count"], data["interventions"]["stops_measured"])
    return picked | {"waits": waits, "shadow": _shadow(events), "shipped": sorted((one.key, one.event["type"], _cost(one)) for one in shipped.delivered(events)), "ledger": {key: one["state"] for key, one in ledger(events, "r").items()}}


MONDAY = int(datetime(2026, 12, 21, tzinfo=UTC).timestamp())
DAY = 86400


def at(when, kind, key, **fields):
    return event(kind, key, at=f"{datetime.fromtimestamp(when, UTC):%Y-%m-%dT%H:%M:%SZ}", **fields)


def merge_figures(events):
    """Each figure on the count or time of merges: in `workshop stats`, the week figures and the cost of the leads."""
    data = stats_data(events)
    finish = [(one["now"], one["before"]) for one in week_figures.rows(events, MONDAY, WORK) if one["question"] == "finish"]
    return {"prs": [(m.key, m.at) for m in merged_prs(events)], "months": _outcomes(events), "finish": finish} | {name: data[name] for name in ("send_backs_per_merged", "merged_without_approval", "lead_cost_per_merged")}


def _cost(one):
    return sum(e["usd"] for e in one.spent)


class Readers(unittest.TestCase):
    maxDiff = None
    FIGURES = {  # from the code before `outcome`
        "tickets_finished": 7,
        "analysis": {"finished": 1, "cost_per_run": 1.0},
        "send_backs_per_merged": {"2026-10-26": {"merged": 3, "send_backs": 0, "per_ticket": 0.0}},
        "merged_without_approval": {"r": 3},
        "corrections": {"r": {"open": {}, "landed": 1, "rejected": 0, "released": 2}},
        "waits": (7, 6),
        "shadow": ["Shadow false approvals, passed and then changed by you:", "  r/3 at handover (ticket)", "Shadow verdict on handovers, by source:", "  ticket: 4 judged, 3 matched, 1 false approvals, 0 missed savings", "Interventions an automatic approval would have saved: 5", "  5 x your-review"],
        "shipped": [("1", "merged", 1.0), ("2", "merged", 1.0), ("5", "merged", 1.0), ("9", "finished", 1.0), ("learn", "swept", 1.0)],
        "ledger": {"b": "landed", "c": "released", "d": "released"},
    }

    def test_the_figures_are_as_they_were_with_and_without_the_field(self):
        self.assertEqual(figures(log(False)), self.FIGURES)
        self.assertEqual(figures(log(True)), self.FIGURES)
        self.assertEqual(stats_data(log(True)), stats_data(log(False)))

    def test_any_log_gives_the_same_stats_with_and_without_the_field(self):
        rng, pairs, seen = random.Random(1300), list(zip(log(False), log(True), strict=True)), 0
        for _ in range(300):
            when, old, new = MONDAY - 15 * DAY, [], []
            for before_it, after_it in rng.choices(pairs, k=rng.randrange(60)):
                when += rng.randrange(DAY // 4)
                same = {"key": "prep-" * before_it["key"].startswith("prep-") + rng.choice("12345"), "at": at(when, "claimed", "1")["at"]}
                old.append(before_it | same)
                new.append(after_it | same)
            self.assertEqual(stats(new), stats(old))
            self.assertEqual(json.dumps(stats_data(new)), json.dumps(stats_data(old)))
            self.assertEqual(week_figures.rows(new, MONDAY, WORK), week_figures.rows(old, MONDAY, WORK))
            seen += sum(a != b for a, b in zip(old, new, strict=True))
        self.assertGreater(seen, 200)

    def test_an_event_is_read_by_its_field_and_an_older_line_by_its_shape(self):
        self.assertEqual([ended_as(e) for e in log(True) if "outcome" in e and e["type"] != "finding"], ["swept", "released", "merged", "dropped", "dropped", "merged", "reviewed", "reviewed", "reviewed", "analysed", "analysed", "merged"])
        self.assertEqual([ended_as(event(kind, **fields)) for kind, fields in (("landed", {"state": "merged"}), ("landed", {"state": "closed"}), ("dropped", {}), ("swept", {}), ("finished", {"pipeline": "analysis"}), ("finished", {"pipeline": "ticket"}), ("merged", {}), ("finding", {"outcome": "dropped"}))], ["merged", "dropped", "dropped", "swept", "analysed", "", "", ""])

    def waits(self, kind, **fields):
        return figures([event("stop", reason="x"), event(kind, **fields), event("intervened", what="retry", step="")])["waits"][1]

    def shadow(self, kind, **fields):
        return [said for *_, said in shadow_verdicts([event("claimed"), event("shadow", step="handover", verdict="passes", head="h"), event(kind, **fields)])]

    def reports(self, **fields):
        found = figures([event("claimed"), event("spent", step="build", model="m", usd=1.0, tokens_in=1, tokens_out=1, turns=1, minutes=1.0), event("finished", pr="", **fields)])
        return found["analysis"]["finished"], found["tickets_finished"]

    def test_each_reader_follows_the_outcome_where_the_older_fields_say_another_end(self):
        self.assertEqual((self.waits("landed", state="merged", outcome="reviewed"), self.waits("swept", outcome="dropped")), (1, 0))
        self.assertEqual((self.shadow("landed", state="merged", outcome="dropped"), self.shadow("landed", state="closed", outcome="merged")), (["false"], []))
        self.assertEqual((self.reports(pipeline="ticket", outcome="analysed"), self.reports(pipeline="analysis", outcome="reviewed")), ((1, 0), (0, 1)))

    def test_no_outcome_is_read_by_the_older_fields_and_an_unknown_word_is_no_known_end(self):
        for more in ({}, {"outcome": None}):
            with self.subTest(more):
                self.assertEqual((self.waits("landed", state="merged", **more), self.shadow("landed", state="closed", **more), self.reports(pipeline="analysis", **more)), (0, ["false"], (1, 0)))
        new = {"outcome": "archived"}
        self.assertEqual((self.waits("landed", state="merged", **new), self.shadow("landed", state="closed", **new), self.reports(pipeline="analysis", **new)), (1, [], (0, 1)))

    def test_a_dropped_finding_ends_no_run(self):
        finding = next(e for e in log(True) if e["type"] == "finding") | {"key": "1"}
        self.assertEqual(figures([event("stop", reason="x"), finding, event("intervened", what="retry", step="")])["waits"], (1, 1))
        self.assertEqual(list(shadow_verdicts([event("claimed"), event("shadow", step="handover", verdict="passes", head="h"), finding])), [])

    def test_a_merge_not_yet_in_prod_counts_at_the_time_it_merged(self):
        merged = MONDAY - 7 * DAY - 3600  # late on a Sunday, and first seen on the Monday
        lead = at(merged, "spent", "lead", step="principal", model="m", usd=6.0, tokens_in=1, tokens_out=1, turns=1, minutes=1.0) | {"repo": "workshop"}
        found = merge_figures([at(merged - 7200, "claimed", "1"), lead, at(merged + 7200, "merged", "1", by="me", approved=True, merged_at=merged), at(merged + 7300, "deployed", "1", environment="preprod")])
        self.assertEqual((found["prs"], found["finish"]), ([("1", merged)], [(round(1 / 7, 4), 0), (2, None)]))
        self.assertEqual(found["send_backs_per_merged"], {"2026-12-07": {"merged": 1, "send_backs": 0, "per_ticket": 0}})
        self.assertEqual(found["lead_cost_per_merged"], {"2026-12-07": {"merged": 1, "usd": 6.0, "per_ticket": 6.0}})

    def test_no_merge_is_counted_or_timed_from_an_outcome(self):
        rng, seen = random.Random(1300), 0
        for _ in range(200):
            events, merges = [], []
            for key in map(str, range(rng.randrange(8))):
                when = MONDAY - rng.randrange(1, 15 * DAY)
                events.append(at(when, "claimed", key))
                for kind in rng.choices(("merged", "landed", "dropped", "posted", "finished", "deployed"), k=rng.randrange(5)):
                    when += rng.randrange(1, DAY)
                    known = when - rng.randrange(DAY) if rng.random() < 0.7 else None
                    events.append(at(when, kind, key, **{"merged": {"merged_at": known, "approved": False}, "landed": {"state": rng.choice(("merged", "closed"))}}.get(kind, {})))
                    merges += [(key, known or when)] if kind == "merged" else []
            events.sort(key=lambda e: e["at"])
            told = [e | {"outcome": rng.choice(("merged", "released", "dropped", "reviewed", "archived", None))} for e in events]
            self.assertEqual(sorted(merge_figures(told)["prs"]), sorted(merges))
            self.assertEqual(merge_figures(told), merge_figures(events))
            seen += len(merges)
        self.assertGreater(seen, 200)

    def test_workshop_events_lists_the_field_on_each_event_that_ends_a_run(self):
        listed = {part.split("`")[1] for part in render().split("\n## ") if "`outcome` | sometimes" in part}
        self.assertEqual(listed, {"answered", "dropped", "finished", "independent_verdict", "landed", "posted", "prepared", "replied", "swept"})


if __name__ == "__main__":
    unittest.main()
