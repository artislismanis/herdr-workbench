import isolation  # noqa: F401
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import doctor
from workshop.doctor import Result, _tools, minimums, parse_version

OUTPUTS = {
    "herdr": ("herdr 0.9.5", (0, 9, 5)),
    "wt": ("wt v0.85.1", (0, 85, 1)),
    "hunk": ("0.26.0", (0, 26, 0)),
    "gh": ("gh version 2.108.0 (2026-12-16)\nhttps://github.com/cli/cli/releases/tag/v2.108.0", (2, 108, 0)),
}


class Versions(unittest.TestCase):
    def test_each_tool_prints_its_version_in_its_own_shape(self):
        for tool, (printed, expected) in OUTPUTS.items():
            with self.subTest(tool):
                self.assertEqual(parse_version(printed), expected)

    def test_a_version_on_a_later_line_or_as_x_y_is_read(self):
        self.assertEqual(parse_version("warning: odd\nherdr 0.9.5"), (0, 9, 5))
        self.assertEqual(parse_version("herdr 1.0"), (1, 0, 0))

    def test_the_number_after_the_tool_name_wins(self):
        self.assertEqual(parse_version("rustc 1.80.0\nherdr 0.9.5", "herdr"), (0, 9, 5))
        self.assertEqual(parse_version("node 20.1.0", "hunk"), (20, 1, 0))

    def test_a_line_with_no_version_reads_as_none(self):
        self.assertIsNone(parse_version("usage: herdr"))

    def test_numbers_compare_part_by_part(self):
        self.assertGreater(parse_version("0.10.0"), parse_version("0.9.5"))
        self.assertGreater(parse_version("2.108.0"), parse_version("2.48.0"))

    def test_pins_hold_a_minimum_for_each_tool(self):
        self.assertEqual(set(minimums()), {"herdr", "wt", "hunk", "gh"})


class Tools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = Path(self.tmp.name)
        pins = self.bin / "pins"
        pins.write_text("HERDR_MIN=0.9.5\nWT_MIN=0.85.1\nHUNK_MIN=0.26.0\nGH_MIN=2.48.0\n")
        patcher = mock.patch.object(doctor, "minimums", lambda: minimums(pins))
        patcher.start()
        self.addCleanup(patcher.stop)

    def stub(self, tool, printed):
        path = self.bin / tool
        path.write_text(f"#!/bin/sh\ncat <<'X'\n{printed}\nX\n")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def results(self, **printed):
        for tool, (line, _) in OUTPUTS.items():
            self.stub(tool, printed.get(tool, line))
        with mock.patch.dict("os.environ", {"PATH": f"{self.bin}:/usr/bin:/bin"}):
            return {r.name: r for r in _tools()}

    def test_a_tool_at_its_minimum_passes_with_path_version_and_minimum(self):
        for tool in OUTPUTS:
            with self.subTest(tool):
                r = self.results()[f"tool {tool}"]
                self.assertTrue(r.ok)
                self.assertIn(str(self.bin / tool), r.note)
                self.assertIn("(minimum", r.note)

    def test_a_tool_below_its_minimum_fails_its_own_line_only(self):
        for tool, old in {"herdr": "herdr 0.9.4", "wt": "wt v0.85.0", "hunk": "0.25.9", "gh": "gh version 2.9.0 (2024-01-01)"}.items():
            with self.subTest(tool):
                found = self.results(**{tool: old})
                self.assertFalse(found[f"tool {tool}"].ok)
                self.assertIn("older than the minimum", found[f"tool {tool}"].detail)
                self.assertEqual([n for n, r in found.items() if not r.ok and n.split()[1] in OUTPUTS], [f"tool {tool}"])

    def test_an_unreadable_version_fails_and_shows_what_it_printed(self):
        r = self.results(herdr="hello there")["tool herdr"]
        self.assertFalse(r.ok)
        self.assertIn("hello there", r.detail)

    def test_a_tool_that_hangs_is_read_as_unreadable(self):
        with mock.patch("workshop.doctor.shutil.which", return_value="/x/herdr"), \
             mock.patch("workshop.doctor.subprocess.run", side_effect=subprocess.TimeoutExpired("x", 5)):
            r = doctor._versioned("herdr", "0.9.5")
        self.assertFalse(r.ok)
        self.assertIn("no version I can read", r.detail)

    def test_a_missing_hunk_fails_and_says_reviews_cannot_open(self):
        with mock.patch("workshop.doctor.shutil.which", side_effect=lambda t: None if t == "hunk" else "/x/" + t), \
             mock.patch("workshop.doctor.subprocess.run") as ran:
            ran.return_value.stdout = "9.9.9"
            found = {r.name: r for r in _tools()}
        self.assertFalse(found["tool hunk"].ok)
        self.assertIn("reviews cannot open", found["tool hunk"].detail)

    def test_a_missing_tool_fails(self):
        for tool in ("herdr", "wt", "gh"):
            with self.subTest(tool):
                with mock.patch("workshop.doctor.shutil.which", side_effect=lambda t: None if t == tool else "/x/" + t), \
                     mock.patch("workshop.doctor.subprocess.run") as ran:
                    ran.return_value.stdout = "9.9.9"
                    found = {r.name: r for r in _tools()}
                self.assertFalse(found[f"tool {tool}"].ok)
                self.assertEqual(found[f"tool {tool}"].detail, "not on PATH")
