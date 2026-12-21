import isolation  # noqa: F401
import ast
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import AFTER_MERGE_STEP, RESTACK_STEP  # noqa: E402
from workshop.reasons import ANSWER, FAILURE, PLANNED, REASONS, RETRY, TALK, WORKING, counted, tool_word  # noqa: E402

CODE = Path(__file__).resolve().parents[1] / "workshop"
# Where the word is worked out as the run stops, rather than written in.
WORKED_OUT = {"word", "word_of(stop)", "stop.reason", "rule.get('reason', 'failed-changed' if changed else 'other')", "tool_word(step['id'])", "('died' if gone else 'time-limit') + ('-changed' if also else '')", "'failed-changed' if changed else 'failed'", "'refused' if denied else 'asks'", "'release' if verdict == 'PASS' else 'live'", "reason"}


def stop_words() -> list[tuple[str, int, str | None, str]]:
    """The reason given at each place the code holds a run: `Held(...)`, `_hold(...)` and `_stopped(...)`."""
    found = []
    for path in sorted(CODE.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
            at = {"Held": 0, "_hold": 1, "_stopped": 2}.get(name)
            if at is None or len(node.args) <= at or name != "Held" and path.name == "throttle.py":  # the throttle has a hold of its own
                continue
            given = node.args[at]
            found.append((path.name, node.lineno, given.value if isinstance(given, ast.Constant) else None, ast.unparse(given).replace('"', "'")))
    return found


class Table(unittest.TestCase):
    def test_each_word_has_one_type_group_and_lead_choice(self):
        for word, reason in REASONS.items():
            self.assertIn(reason.type, (FAILURE, PLANNED, TALK, WORKING), word)
            self.assertTrue(reason.group, word)
            self.assertIn(reason.lead, ("", RETRY, ANSWER), word)
            self.assertFalse(reason.lead == RETRY and reason.type != FAILURE, word)
            self.assertFalse(reason.lead == ANSWER and reason.type != PLANNED, word)

    def test_a_working_word_or_a_talk_is_no_stop_stats_count(self):
        for word, reason in REASONS.items():
            if reason.type in (WORKING, TALK):
                self.assertEqual("", counted(word), word)
        self.assertEqual("question", counted("asks"))
        self.assertEqual("", counted("gate"))
        self.assertEqual("other", counted("other"))

    def test_a_tool_error_takes_its_steps_group(self):
        self.assertEqual("conflict-tool", tool_word("fix-conflict"))
        self.assertEqual("ci", tool_word("ci"))
        self.assertEqual("tool", tool_word("build"))


class EveryStop(unittest.TestCase):
    def test_every_stop_in_the_code_gives_a_word_from_the_list(self):
        sites = stop_words()
        self.assertGreater(len(sites), 100)
        for file, line, word, code in sites:
            with self.subTest(site=f"{file}:{line}"):
                self.assertTrue(word in REASONS if word is not None else code in WORKED_OUT, code)

    def test_each_word_worked_out_can_only_be_one_from_the_list(self):
        for word in ("failed-changed", "died-changed", "time-limit-changed", "refused", "asks", "release", "live", *(tool_word(step) for step in ("fix-conflict", "ci", "copilot", "build"))):
            self.assertIn(word, REASONS)

    def test_every_park_rule_names_a_failure(self):
        steps = tomllib.loads((CODE.parent / "steps.toml").read_text(encoding="utf-8"))
        rules = [rule for step in steps["step"].values() for rule in step.get("then", {}).values()]
        rules += [rule for step in (AFTER_MERGE_STEP, RESTACK_STEP) for rule in step["then"].values()]
        parks = [rule for rule in rules if "park" in rule]
        self.assertGreaterEqual(len(parks), 8)
        for rule in parks:
            self.assertEqual(FAILURE, REASONS[rule["reason"]].type, rule)

    def test_no_list_the_lead_or_stats_read_holds_stop_text(self):
        from workshop import engine, engine_base, lead, learn

        for module in (engine, engine_base, lead, learn):
            for name in ("PERSON", "MOVED", "WAITING", "REVIEW_CALL", "REFUSED", "ASKED", "BUDGET"):
                with self.subTest(name=f"{module.__name__}.{name}"):
                    self.assertFalse(hasattr(module, name))


if __name__ == "__main__":
    unittest.main()
