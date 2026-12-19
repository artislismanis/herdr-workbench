import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.app_evidence import problems, tally  # noqa: E402

HEAD = "| # | Criterion | Status | Capture | What was seen |\n|---|---|---|---|---|"
SHOWN = "| 1 | Saves | shown | `save.png` | it saved |"
UNSEEN = "- 2: backend only"


def said(*rows, head=HEAD, unseen=UNSEEN):
    return "\n".join(["## Criteria", "", head, *rows, "", "## Not visible in the app", "", unseen, ""])


class Problems(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.captures = Path(folder.name)
        (self.captures / "save.png").write_bytes(b"png")
        (self.captures / "empty.png").write_bytes(b"")

    def found(self, report):
        return problems(report, 2, self.captures)

    def test_a_sound_report_has_none(self):
        self.assertEqual(self.found(said(SHOWN)), [])

    def test_a_table_without_the_five_columns(self):
        report = said("| 1 | shown |", head="| # | Status |\n|---|---|")
        self.assertEqual(self.found(report), ["`## Criteria` has no table with the columns `| # | Criterion | Status | Capture | What was seen |`."])

    def test_a_row_whose_number_is_no_criterions(self):
        for number in ("0", "3", "x"):
            with self.subTest(number=number):
                row = f"| {number} | Other | not shown | | |"
                self.assertEqual(self.found(said(SHOWN, row)), [f"This row's # isn't a criterion's number: {row}"])

    def test_a_row_also_listed_as_not_visible(self):
        report = said(SHOWN, "| 2 | Logs | not shown | | |")
        self.assertEqual(self.found(report), ["Criterion 2 has a row and is also listed as not visible in the app."])

    def test_an_unknown_status(self):
        report = said("| 1 | Saves | maybe | `save.png` | |")
        self.assertEqual(self.found(report), ["Criterion 1: the status isn't shown, not shown or couldn't run."])

    def test_shown_with_no_capture_named(self):
        report = said("| 1 | Saves | shown | | it saved |")
        self.assertEqual(self.found(report), ["Criterion 1 is shown and names no capture."])

    def test_shown_with_an_empty_capture(self):
        report = said("| 1 | Saves | shown | `empty.png` | it saved |")
        self.assertEqual(self.found(report), [f"Criterion 1: `empty.png` isn't a file with anything in it under `{self.captures}`."])


if __name__ == "__main__":
    unittest.main()


class Tally(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.captures = Path(folder.name)

    def made(self, *names):
        for name in names:
            (self.captures / name).write_bytes(b"x")
        return tally(self.captures)

    def test_screenshots_alone_are_a_count(self):
        self.assertEqual(self.made("save.png", "flow.webm"), "2")

    def test_a_produced_file_and_its_page_images_are_counted_apart(self):
        self.assertEqual(self.made("save.png", "report.pdf", "report.pdf.page-1.png", "report.pdf.page-2.png", "sales.csv", "sales.csv.rows.png"), "1 screenshot, 2 files and 3 page images")

