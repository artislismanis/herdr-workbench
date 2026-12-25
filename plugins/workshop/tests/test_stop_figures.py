"""The figures read the reason code of a stop, and its text where the code says too little: docs/reference/run-files.md, "The reason code of a stop"."""

import isolation  # noqa: F401
import ast
import random
import re
import tempfile
import tomllib
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from fakes import Case
from test_stop_kinds import PLACE, PLUGIN, reasons
from test_events import sources
from workshop.events import logged_as
from workshop import learn, stats
from workshop.engine_base import ON_BOARD, refused_note, route_code
from workshop.features import design_note, ladder, trial
from workshop.reason_codes import CODES, KINDS, RAW_ERROR, UNKNOWN, caps, kind_of, old_code, wait_in_stops, wait_in_trial

ERRORS = ("broken", "failed", "changed", "conflict", "rule", UNKNOWN)  # what a stop that came up as an error can carry
OLD_WAITS = r"[a-z][a-z0-9-]* asks:|It has spent \$"  # copies of what the figures matched before the codes
OLD_NOT_ASKING = r"It has spent \$|\S+ needs your approval\.\Z|The report needs your go: "
OLD_CAPPED = r"\S+ still says \S+ after \d+ rounds\."
WAITS = [
    ("It has spent $1 of its $1 budget: 1.", "budget"),
    ("qa asks: Which API?", "question"),
    ("qa asks: Which API?" + refused_note(["git push"], "/w"), "denied"),
    ("The report needs your go: r.md\nTicket: u", "gate"),
    ("The report needs your go: r.md\nWork item: u", "gate"),
    ("tasks needs your approval.", "gate"),
    ("Ask: Approve and merge u at abc?", "gate"),
    ("Ask: u merged with a fault its review found. Will you fix it?", "question"),
    ("It's in prod, and it has release steps to do by hand.", "gate"),
    ("The live check lost its `check.json`, so workshop can't read the runs inside.", "broken"),
    ("qa asks to change 1 protected file.", "rule"),
]


def codes_at() -> dict[str, list[str]]:
    """The codes each stop in the source can give, by where it is."""
    found = {}
    for path in sources():
        for call in (n for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.Call)):
            name = getattr(call.func, "attr", getattr(call.func, "id", ""))
            if name in PLACE and len(call.args) > PLACE[name] + 1:
                code = call.args[PLACE[name] + 1]
                given = [n.value for n in ast.walk(code) if isinstance(n, ast.Constant) and n.value in CODES]
                found[f"{path.name}:{call.lineno}"] = given
    return found


def carried(text: str, given: list[str]) -> list[str]:
    """A code found as it runs is any an error has, for a raw error. Other text comes from a `Park` with one of its own."""
    return given or list(ERRORS if re.match(RAW_ERROR, text) else ("broken", "changed", UNKNOWN))


def held() -> list[tuple[str, str]]:
    """Each text the source stops a run for, with each code it can have."""
    at, steps = codes_at(), tomllib.loads((PLUGIN / "steps.toml").read_text(encoding="utf-8"))["step"]
    routes = {f"{rule['park']} 1": route_code({"id": step}, verdict) for step, found in steps.items() for verdict, rule in found.get("then", {}).items() if "park" in rule}
    return [(text, code) for where, text in reasons() for code in ([routes[text]] if text in routes else carried(text, at[where]) if where in at else [])]  # a call with no code refuses a command


def filled(text: str, pick: random.Random) -> str:
    """The text with made-up values, and now and then the words of another stop after it."""
    def value(found: re.Match[str]) -> str:
        counted = text[: found.start()].endswith(("after ", "sent ", "PR ", "Done line "))
        return str(pick.randint(2, 99)) if counted else pick.choice(["build", "ai-review", "a/b.md", "7"])

    quoted = ["", "", " It still says CHANGES_NEEDED after 2 rounds.", " Rejected at gate: no", " x failed: y", " It has spent $1"]
    return re.sub(r"\b1\b", value, text) + pick.choice(quoted)


def event(kind, reason="", code=None, **fields):
    return {"at": "2026-12-10T00:00:00Z", "repo": "r", "key": "1", **logged_as(kind), "reason": reason} | ({} if code is None else {"reason_code": code}) | fields


def step(name, state="done", verdict="CHANGES_NEEDED"):
    return event("step", step=name, state=state, arm="trial", model="m", share=50, **({"verdict": verdict} if state == "done" else {}))


def old_kind(reason):
    return next((kind for kind, words in KINDS if re.match(words, reason)), "other")


class OldAndNew(unittest.TestCase):
    def test_each_stop_in_the_source_with_its_code_keeps_its_group(self):
        found, pick = held(), random.Random(1223)
        self.assertGreater(len(found), 150)
        for kind, (text, code) in [("stop", one) for one in found * 5] + [("wait", one) for one in WAITS * 5]:
            said = filled(text, pick)
            with self.subTest(code=code, said=said):
                counts = kind == "stop" or re.match(OLD_WAITS, said)
                self.assertEqual(stats._stops([event(kind, said, code)]), {old_kind(said): 1} if counts else {})
                if kind == "stop":
                    self.assertEqual(learn._kind(said), old_kind(said))
                self.assertIn(old_code(said), (code, UNKNOWN))

    def test_events_with_no_code_count_as_before(self):
        texts, pick = [(kind, text) for kind, found in (("stop", held()), ("wait", WAITS)) for text, _ in found], random.Random(1223)
        for turn in range(300):
            log = []
            for kind, text in pick.choices(texts, k=6):
                said = filled(text, pick)
                log += [step(pick.choice(["build", "ai-review"])), event(kind, said)]
            with self.subTest(turn=turn):
                old = [e for e in log if e.get("held_as") == "stop" or e.get("held_as") == "wait" and re.match(OLD_WAITS, e["reason"])]
                self.assertEqual(stats._stops(log), dict(Counter(old_kind(e["reason"]) for e in old).most_common()))
                for e in (e for e in log if e.get("held_as") == "wait"):
                    self.assertEqual(wait_in_trial(e["reason"], None), not re.match(OLD_NOT_ASKING, e["reason"]))
                self.assertEqual(caps(log), {at: e["reason"].split()[0] for at, e in enumerate(log) if e.get("held_as") == "stop" and re.match(OLD_CAPPED, e["reason"])})


class OldText(unittest.TestCase):
    def test_a_cap_a_rejection_a_budget_stop_and_a_question_are_never_unknown(self):
        for text, code in [("qa still says FAILED after 2 rounds. See r.", "rounds"), ("qa still says PENDING after 2 tries. See r.", "rounds"), ("Rejected at decide: no", "gate"), *WAITS[:3]]:
            with self.subTest(text):
                self.assertEqual(old_code(text), code)


class NewWording(unittest.TestCase):
    def test_a_stop_lands_in_the_group_of_its_code(self):
        groups = {"budget": "budget", "report": "report", "gate": "rejected", "denied": "question", "rule": "safety", "rounds": "round cap", "conflict": "conflict", "question": "question"}
        for code in CODES:
            with self.subTest(code):
                self.assertEqual(stats._stops([event("stop", "Said another way.", code)]), {groups.get(code, "other"): 1})

    def test_a_wait_counts_by_its_code(self):
        for code in CODES:
            with self.subTest(code):
                self.assertEqual(wait_in_stops("Said another way.", code), code in ("question", "denied", "budget"))
        for code in ("question", "denied", "budget", "gate"):
            log = [event("claimed"), step("tasks", "running"), event("wait", "Said another way.", code, step="tasks")]
            with self.subTest(code):
                self.assertEqual([row["stops"] for row in trial.rows(log)], [int(code in ("question", "denied"))])
        self.assertTrue(wait_in_trial("Ask: Approve and merge u?", "gate"))
        self.assertFalse(wait_in_stops("Ask: u merged with a fault. Will you fix it?", "question"))

    def test_one_log_counts_old_events_by_their_text_and_new_ones_by_their_code(self):
        self.assertEqual(stats._stops([event("stop", "Rejected at decide: no"), event("stop", "Said another way.", "rule")]), {"rejected": 1, "safety": 1})

    def test_the_learn_sweep_groups_a_stop_by_its_code(self):
        with tempfile.TemporaryDirectory() as empty:
            store = mock.Mock(**{"files.return_value": Path(empty)})
            found = learn._of_run(store, mock.Mock(reviewing=False), [event("stop", "Said another way.", "rounds")], 0)
        self.assertEqual([one.name for one in found], ["stopped, round cap"])

    def test_a_code_that_is_missing_bad_or_unknown_counts_by_the_text(self):
        for bad in (None, 7, True, ["gate"], {"gate": 1}, "", "no-such-code", UNKNOWN):
            with self.subTest(bad=bad):
                self.assertEqual(stats._stops([event("stop", "tasks failed: 'x'") | {"reason_code": bad}]), {"tool error": 1})
                self.assertEqual(stats._stops([event("stop", ON_BOARD) | {"reason_code": bad}]), {"other": 1})

    def test_an_empty_or_hidden_text_counts_by_its_code_and_a_quoted_stop_counts_for_nothing(self):
        self.assertEqual((kind_of("", "gate"), kind_of(ON_BOARD, "question"), kind_of("")), ("rejected", "question", "other"))
        quoted = "qa failed. It still says CHANGES_NEEDED after 2 rounds."
        self.assertEqual((kind_of(quoted, "failed"), learn._kind(quoted), old_code(quoted)), ("step failed", "step failed", UNKNOWN))


def a_log(cap: str, coded: bool) -> list[dict]:
    """A run that was sent back, stepped up, took a design note and hit its cap, with each kind of stop."""
    def stop(kind, reason, code):
        return event(kind, reason, code if coded else None, step="ai-review")

    back = [step("ai-review"), event("sent_to", sender="ai-review", verdict="CHANGES_NEEDED", step="build")]
    return [
        event("claimed"), *back, *back,
        event("design_note", by="ai-review", round=2, step="build"),
        event("stepped_up", rung=1, by="ai-review", step="build"),
        stop("wait", "build asks: Which API?", "question"),
        stop("wait", "It has spent $1 of its $1 budget: x.", "budget"),
        stop("wait", "tasks needs your approval.", "gate"),
        stop("stop", "ai-review sent 3 bad diffs for protected files. The last one: x", "rounds"),
        stop("stop", "Rejected at decide: no", "gate"),
        stop("stop", "build failed: x", "broken"),
        step("ai-review"),
        stop("stop", cap, "rounds"),
    ]


class Figures(unittest.TestCase):
    def figures(self, log):
        data = stats.stats_data(log)
        return (data["stops"], [row["stops"] for row in trial.rows(log)], data["ladder_rungs"], data["design_note"])

    def test_a_log_gives_the_same_figures_with_codes_and_without(self):
        expected = (
            {"round cap": 2, "question": 1, "budget": 1, "rejected": 1, "tool error": 1},
            [5],
            {"1": {"taken": 1, "fixed": 0, "open": 0}},
            {"with_note": {"rounds": 1, "sent_back_again": 1}, "without_note": {"rounds": 0, "sent_back_again": 0}},
        )
        for coded in (True, False):
            with self.subTest(coded=coded):
                self.assertEqual(self.figures(a_log("ai-review still says CHANGES_NEEDED after 2 rounds. See r.", coded)), expected)

    def test_a_cap_with_new_wording_counts_against_the_step_that_hit_it(self):
        for cap in ("Said another way.", "ai-review had its last round."):
            with self.subTest(cap):
                log = a_log(cap, True)
                self.assertEqual((ladder.figures(log)["1"], design_note.figures(log)["with_note"]["sent_back_again"]), ({"taken": 1, "fixed": 0, "open": 0}, 1))
        log = [step("qa"), step("ai-review"), event("stop", "qa is out of rounds.", "rounds"), event("stop", "DE-1 is out of rounds.", "rounds")]
        self.assertEqual(caps(log), {2: "qa", 3: "ai-review"})

    def test_other_stops_with_the_code_rounds_are_no_cap(self):
        for text in ("ai-review sent 3 bad diffs for protected files. The last one: x", "watch: three pushes haven't settled CI. See r.", "DE-1's fixes failed twice on one premise. See r.", "ci still says PENDING after 3 tries. See r."):
            with self.subTest(text):
                self.assertEqual(caps([step("ai-review"), event("stop", text, "rounds")]), {})


class HiddenReason(Case):
    def logged(self, text):
        """The event of a stop in a run with a denied command, as the last of a trial's log."""
        self.setUp()
        self.tools.denied_text, self.tools.denials = {"a": "git push --force"}, [("a", "Bash", "bash_rule")]
        run = self.start()
        self.engine._park(run, text, "rounds")
        found = [e for e in self.engine.store.events(run) if e.get("held_as") == "stop"][-1]
        self.assertTrue(found["reason"].startswith(ON_BOARD))
        return found | {"repo": "r", "key": "1", "at": "2026-12-10T00:00:00Z"}

    def test_a_hidden_stop_counts_as_a_cap_only_where_it_is_one(self):
        texts, figures = {text for text, code in held() if code == "rounds"}, Figures().figures
        self.assertEqual(len(texts), 6)
        for text in texts:
            with self.subTest(text):
                before = a_log(text, True)[:-1]
                real = " rounds. " in text
                stops, trial_stops, *rest = figures([*before, self.logged(text)])
                shown = figures([*before, event("stop", "ai-review still says CHANGES_NEEDED after 2 rounds.", "rounds")])
                self.assertEqual(rest, list(shown[2:] if real else figures(before)[2:]))
                self.assertEqual((stops["round cap"], stops.get("other", 0)), (2, 0) if real else (1, 1))

    def test_an_old_event_or_a_bad_field_counts_by_the_text(self):
        for bad in ({}, *({"round_cap": one} for one in (None, 0, "no", [False], {}))):
            for text, count in ((ON_BOARD, 1), ("watch: three pushes haven't settled CI.", 0), ("ai-review still says CHANGES_NEEDED after 2 rounds.", 1)):
                with self.subTest(bad=bad, text=text):
                    stop = event("stop", text, "rounds", **bad)
                    self.assertEqual((len(caps([stop])), stats._stops([stop])), (count, {"round cap" if count else "watch": 1}))


class OnePlace(unittest.TestCase):
    def test_no_figure_holds_a_pattern_for_stop_text(self):
        words = [text for _, text in reasons() if len(text) > 20] + [text for text, _ in WAITS]
        for name in ("rules", "engine_rules", "learn", "stats", "features/trial", "features/ladder", "features/design_note"):
            source = (PLUGIN / f"workshop/{name}.py").read_text(encoding="utf-8")
            tree = ast.parse(source)
            patterns = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) > 8 and "\\" in n.value]
            with self.subTest(name):
                self.assertNotIn("CAPPED", source)
                self.assertEqual([p for p in patterns if any(re.match(p, text) for text in words)], [])

    def test_no_reader_of_a_stop_holds_the_words_it_looks_for(self):
        """The words a read of a `reason` holds, itself or by a name one of these files sets."""
        stops, trees = [text for text, _ in [*held(), *WAITS]], {name: ast.parse((PLUGIN / f"workshop/{name}.py").read_text(encoding="utf-8")) for name in ("rules", "engine_rules", "lead", "engine_base", "engine_interventions")}
        literals = lambda node: [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) > 8]  # noqa: E731
        names = lambda node: {n.id if isinstance(n, ast.Name) else n.attr for n in ast.walk(node) if isinstance(n, (ast.Name, ast.Attribute))}  # noqa: E731
        given = {t.id: literals(n.value) for tree in trees.values() for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
        for name, tree in trees.items():
            reads = [n for n in ast.walk(tree) if (isinstance(n, (ast.Compare, ast.GeneratorExp)) or isinstance(n, ast.Call) and getattr(n.func, "attr", "") in ("startswith", "match", "search")) and "reason" in names(n)]
            found = {word for n in reads for word in [*literals(n), *(w for one in names(n) for w in given.get(one, []))]}
            with self.subTest(name):
                self.assertEqual([w for w in found if any(w in text or "\\" in w and re.match(w, text) for text in stops)], [])


if __name__ == "__main__":
    unittest.main()
