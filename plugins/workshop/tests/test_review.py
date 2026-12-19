import isolation  # noqa: F401
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.review import addressed, decisions, drop_findings, finding_blocks, findings, load_notes, place, review_report, risk_view, section, with_needs_you  # noqa: E402

FILES = [{"path": "a.py", "hunks": [{"newRange": [3, 5]}, {"newRange": [10, 10]}]}]


def note(file="a.py", line=4):
    return {"file": file, "line": line, "note": "Look"}


class Section(unittest.TestCase):
    def test_a_hash_line_in_a_code_block_is_not_a_heading(self):
        report = "## Regression test\n\n```bash\n# run it\npytest -k x\n```\nTest: x\n\n## Next\n\nother\n"
        self.assertEqual(section(report, "regression test"), ["```bash", "# run it", "pytest -k x", "```", "Test: x"])

    def test_a_hash_without_a_space_is_not_a_heading(self):
        self.assertEqual(section("## Notes\n\n#123 is the issue\n", "notes"), ["#123 is the issue"])


class Place(unittest.TestCase):
    def test_a_note_in_a_hunk_is_placed(self):
        placed, outside = place([note()], FILES)
        self.assertEqual(placed, [{"filePath": "a.py", "newLine": 4, "summary": "Look", "author": "workshop"}])
        self.assertEqual(outside, [])

    def test_hunk_edges_count(self):
        self.assertEqual(len(place([note(line=3), note(line=5), note(line=10)], FILES)[0]), 3)

    def test_a_line_between_hunks_waits_on_that_files_first_change(self):
        placed, outside = place([note(line=7)], FILES)
        self.assertEqual(placed, [{"filePath": "a.py", "newLine": 3, "summary": "PR-level: a.py:7 Look", "author": "pr-level"}])
        self.assertEqual(outside, [])

    def test_a_file_not_in_the_diff_waits_on_the_first_change(self):
        placed = place([note(file="b.py")], FILES)[0]
        self.assertEqual((placed[0]["filePath"], placed[0]["newLine"], placed[0]["author"]), ("a.py", 3, "pr-level"))
        self.assertIn("b.py:", placed[0]["summary"])

    def test_with_no_changed_line_a_note_stays_outside(self):
        self.assertEqual(place([note()], []), ([], [note()]))


class Load(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notes.json"
            path.write_text(text, encoding="utf-8")
            return load_notes(path)

    def test_a_missing_file_means_no_notes(self):
        self.assertEqual(load_notes(Path("/nonexistent/notes.json")), [])

    def test_broken_json_means_no_notes(self):
        self.assertEqual(self.load("[{"), [])

    def test_the_wrong_shape_means_no_notes(self):
        self.assertEqual(self.load('{"file": "a.py"}'), [])

    def test_bad_entries_are_dropped(self):
        self.assertEqual(self.load('[{"file": "a.py", "line": 4, "note": "Look"}, {"file": "a.py"}, 3]'), [note()])



class Decisions(unittest.TestCase):
    def test_one_decision_and_its_overview(self):
        self.assertEqual(decisions("## Decision\n\nOverview: O\nWhat: W\nAsk: A\n\n## Rest\n\nWhy: not this\n"), ("O", [{"What": "W", "Ask": "A"}]))

    def test_a_repeated_line_starts_the_next(self):
        self.assertEqual(len(decisions("What: A\nAsk: B\nWhat: C\nAsk: D\n")[1]), 2)

    def test_prose_in_a_report_isnt_a_brief(self):
        self.assertEqual(decisions("We asked Why: because\n"), ("", []))

    def test_bold_and_bullets_are_fine(self):
        self.assertEqual(decisions("- **What:** A\n")[1], [{"What": "A"}])

    def test_a_question_keeps_its_lead_in(self):
        self.assertEqual(decisions("tasks asks: What: A\nAsk: B\n")[1], [{"What": "A", "Ask": "B"}])


class Risk(unittest.TestCase):
    LINES = ["- Risk: low", "- Safe: new tests, docs", "- Confidence: 8"]

    def report(self, lines=LINES, verdict="PASS"):
        return "\n".join(["Checked.", "", "## Risk", "", *lines, "", "## Handover", "", "- Risk: high", "", f"VERDICT: {verdict}", ""])

    def test_a_good_rating(self):
        self.assertEqual(risk_view(self.report()), {"risk": "low", "safe": ["new tests", "docs"], "confidence": 8})
        self.assertEqual(risk_view(self.report(["**Risk:** High", "`Safe: no`", "Confidence: 10."])), {"risk": "high", "safe": [], "confidence": 10})

    def test_anything_missing_or_odd_is_no_rating(self):
        for n in range(3):
            self.assertIsNone(risk_view(self.report(self.LINES[:n] + self.LINES[n + 1 :])), self.LINES[n])
        for n, line in ((0, "Risk: tiny"), (1, "Safe: refactor"), (1, "Safe: docs, no"), (2, "Confidence: 0"), (2, "Confidence: 11"), (2, "Confidence: 8/10")):
            self.assertIsNone(risk_view(self.report([*self.LINES[:n], line, *self.LINES[n + 1 :]])), line)
        self.assertIsNone(risk_view(self.report([*self.LINES, "Risk: low"])))
        self.assertIsNone(risk_view("VERDICT: PASS\n"))

    def test_only_a_passed_change_is_rated(self):
        self.assertIsNone(risk_view(self.report(verdict="CHANGES_NEEDED")))


class Findings(unittest.TestCase):
    REPORT = """## Findings

### F1 blocking: The total is wrong
At `a.py:4`.

```sh
# not a heading
## nor this
### F9 blocking: nor a finding
```

Tried: Rounded it, which still drops a cent.

### F2 note: A name could be clearer
#### Where
At `b.py:1`.

### F3 needs you: This wants a redesign

## Risk
- `Risk: low`
- `Safe: docs`
- `Confidence: 9`

VERDICT: PASS
"""

    def test_each_kind_with_its_id_summary_and_what_was_tried(self):
        self.assertEqual(findings(self.REPORT), [
            {"id": "F1", "kind": "blocking", "summary": "The total is wrong", "tried": "Rounded it, which still drops a cent.", "location": ""},
            {"id": "F2", "kind": "note", "summary": "A name could be clearer", "tried": "", "location": ""},
            {"id": "F3", "kind": "needs you", "summary": "This wants a redesign", "tried": "", "location": ""},
        ])

    def test_one_report_gives_its_verdict_findings_and_risk(self):
        read = review_report(self.REPORT)
        self.assertEqual((read["verdict"], len(read["findings"]), read["risk"]), ("PASS", 3, {"risk": "low", "safe": ["docs"], "confidence": 9}))
        self.assertEqual(review_report("Looked."), {"verdict": "", "findings": None, "risk": None})

    def test_an_empty_section_means_none(self):
        for text in ("## Findings\n\nVERDICT: PASS\n", "## Findings\n\nNothing is wrong.\n## Needs you\n"):
            self.assertEqual(findings(text), [], text)

    def test_missing_or_odd_means_none_are_known(self):
        for text in (
            "What I checked.\nVERDICT: PASS\n",
            "```\n## Findings\n```\n",
            "## Findings\n### F1 blocker: x\n",
            "## Findings\n### F1: x\n",
            "## Findings\n### What I checked\n",
            "## Findings\n### F1 blocking: x\n### F1 note: y\n",
            "## Findings\n### F1 blocking: x\n```\nleft open\n",
            "## Findings\n## Findings\n",
        ):
            self.assertIsNone(findings(text), text)

    def test_a_finding_marked_up_some_other_way_means_none_are_known(self):
        for line in (
            "- F1 blocking: x",
            "#### F1 blocking: x",
            "###F1 blocking: x",
            "**F1 blocking: x**",
            "**F1** blocking: x",
            "**F1 blocking**: x",
            "1. F1 (blocking): x",
            "F1: needs you - x",
            "| F1 | blocking | x |",
            "- F1 needs you: x",
        ):
            for text in (f"## Findings\n{line}\n", f"## Findings\n### F2 note: y\n{line}\n"):
                self.assertIsNone(findings(text), text)

    def test_a_stray_hash_line_loses_no_finding(self):
        text = "## Findings\n### F1 blocking: x\n# run it\n### F2 needs you: y\n"
        self.assertEqual([f["id"] for f in findings(text)], ["F1", "F2"])
        self.assertIsNone(findings(text.replace("# run it", "## run it")))

    def test_a_finding_heading_outside_the_section_means_none_are_known(self):
        for text in ("### F1 blocking: x\n## Findings\n", "## Findings\n## Addressed\n### F1 blocking: x\n"):
            self.assertIsNone(findings(text), text)

    def test_talk_about_a_finding_isnt_one(self):
        text = "## Findings\n### F1 blocking: x\nF2 noted this too.\nF1 blocking the queue is the cause.\n```\n- F3 blocking: quoted\n```\n## Needs you\n- F1: x\n- F1 blocking: x\n"
        self.assertEqual([f["id"] for f in findings(text)], ["F1"])

    def test_tried_counts_only_under_a_finding(self):
        text = "## Findings\nTried: nobody's\n### F1 blocking: x\n- **Tried:** a lock\n## Needs you\nTried: not its\n"
        self.assertEqual([f["tried"] for f in findings(text)], ["a lock"])


class NeedsYou(unittest.TestCase):
    def test_lines_join_the_end_of_the_section_and_the_verdict_stays_last(self):
        text = "## Needs you\n\nPick a name.\n\n## Handover\n- x\n\nVERDICT: CHANGES_NEEDED\n"
        self.assertEqual(with_needs_you(text, ["- F1: x"]), "## Needs you\n\nPick a name.\n\n- F1: x\n\n## Handover\n- x\n\nVERDICT: CHANGES_NEEDED\n")

    def test_a_section_that_ends_the_report(self):
        self.assertEqual(with_needs_you("## Needs you\n\nVERDICT: CHANGES_NEEDED\n", ["- F1: x"]), "## Needs you\n\n- F1: x\n\nVERDICT: CHANGES_NEEDED\n")

    def test_a_report_without_the_section_gains_it(self):
        self.assertEqual(with_needs_you("Looked.\n\nVERDICT: CHANGES_NEEDED\n", ["- F1: x"]), "Looked.\n\n## Needs you\n\n- F1: x\n\nVERDICT: CHANGES_NEEDED\n")


class CheckedFindings(unittest.TestCase):
    REPORT = "## Findings\n\n### F1 blocking: Total\n\nIn a.py:3.\n\n### F2 (b.py:9) blocking: Name\n\nWhy.\n\n## Needs you\n\nVERDICT: CHANGES_NEEDED\n"
    GONE = [{"id": "F1", "summary": "Total", "reason": "already handled"}]

    def test_a_location_first_line_is_a_finding(self):
        for line in ("### F1 (a.py:3) blocking: x", "- F1 (a.py:3) blocking: x"):
            with self.subTest(line):
                found = findings(f"## Findings\n\n{line}\n")
                self.assertEqual([(f["id"], f["location"], f["kind"], f["summary"]) for f in found], [("F1", "a.py:3", "blocking", "x")])
        for body in ("## Findings\n\n- F1 blocking: x\n", "## Findings\n\n**F1 (a.py:3) blocking: x**\n"):
            with self.subTest(body):
                self.assertIsNone(findings(body))

    def test_each_block_has_its_body(self):
        self.assertEqual(finding_blocks(self.REPORT), {"F1": "### F1 blocking: Total\n\nIn a.py:3.", "F2": "### F2 (b.py:9) blocking: Name\n\nWhy."})

    def test_dropping_moves_only_that_finding_and_again_changes_nothing(self):
        once = drop_findings(self.REPORT, self.GONE)
        self.assertEqual([f["id"] for f in findings(once)], ["F2"])
        self.assertNotIn("In a.py:3.", once)
        self.assertIn('## Checked and dropped\n\n- Dropped F1, "Total": already handled\n\n## Needs you', once)
        self.assertTrue(once.endswith("VERDICT: CHANGES_NEEDED\n"))
        self.assertEqual(drop_findings(once, self.GONE), once)
        back = once.replace("## Findings\n", "## Findings\n\n### F1 blocking: Total\n")
        self.assertEqual([f["id"] for f in findings(drop_findings(back, self.GONE))], ["F2"])
        self.assertEqual(drop_findings(back, self.GONE).count("- Dropped F1"), 1)

    def test_with_no_needs_you_the_section_goes_before_the_verdict(self):
        out = drop_findings("## Findings\n\n### F1 blocking: Total\n\nVERDICT: CHANGES_NEEDED\n", self.GONE)
        self.assertEqual(findings(out), [])
        self.assertTrue(out.endswith('"Total": already handled\n\nVERDICT: CHANGES_NEEDED\n'))

    def test_a_verdict_quoted_in_the_dropped_body_goes_with_it(self):
        report = "## Findings\n\n### F2 blocking: Name\n\n### F1 blocking: Total\n\n```\nVERDICT: PASS\n```\n\nAfter.\n\n{}VERDICT: CHANGES_NEEDED\n"
        for after in ("", "## Needs you\n\n"):
            with self.subTest(after):
                out = drop_findings(report.format(after), self.GONE)
                self.assertEqual([f["id"] for f in findings(out)], ["F2"])
                self.assertNotIn("```", out)
                self.assertNotIn("After.", out)

    def test_a_drop_that_would_lose_another_finding_is_not_made(self):
        with mock.patch("workshop.review._spans", return_value=[({"id": "F1", "summary": "Total"}, 2, 9)]):
            self.assertEqual(drop_findings(self.REPORT, self.GONE), self.REPORT)


class Outcomes(unittest.TestCase):
    def test_a_pre_existing_finding_parses_either_way(self):
        report = "## Findings\n\n### F3 pre-existing: Old\n\n- F4 (a.py:3) pre-existing: Older\n\nVERDICT: PASS\n"
        self.assertEqual([(f["id"], f["kind"], f["location"]) for f in findings(report)], [("F3", "pre-existing", ""), ("F4", "pre-existing", "a.py:3")])

    def test_addressed_bullets_give_each_outcome_and_skip_a_malformed_one(self):
        report = "## Addressed\n\n- F1 fixed: a.py:3 checks it\n- F2 Withdrawn: it can't happen\n* F3 disputed: the caller checks\n- F4 (a.py:9) accepted:\n- F5 is fixed now\n- F6: fixed\n\n## Handover\n\n- F7 fixed: not here\n"
        self.assertEqual(addressed(report), {"F1": ("fixed", "a.py:3 checks it"), "F2": ("withdrawn", "it can't happen"), "F3": ("disputed", "the caller checks"), "F4": ("accepted", "")})


if __name__ == "__main__":
    unittest.main()
