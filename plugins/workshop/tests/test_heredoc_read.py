"""The read of heredocs in a command: it takes under a second, and reads a command of normal length as a shell does."""

import isolation  # noqa: F401
import time
import unittest

from workshop import engine_base
from workshop.engine_base import DENIED_TEXT, scrubbed
from workshop.features import test_minutes

LINES, ONE_LINE = "cat <<EOF\n", "cat <<EOF "
SIZES = (60 * 1024, 1024 * 1024)


def made_up(part, size):
    return (part * (size // len(part) + 1))[:size]


class Quick(unittest.TestCase):
    def assert_quick(self, read, command):
        start = time.perf_counter()
        found = read(command)
        self.assertLess(time.perf_counter() - start, 1)
        return found

    def test_the_test_run_check_takes_under_a_second(self):
        runs = test_minutes.picker({})
        for size in SIZES:  # no subtests, so a slow read fails at the small size and never starts the large one
            for part in (LINES, ONE_LINE):
                self.assertFalse(self.assert_quick(runs, made_up(part, size)), (size, part))

    def test_the_read_for_the_cut_takes_under_a_second(self):
        for size in SIZES:
            for part in (LINES, ONE_LINE):
                command = made_up(part, size)
                self.assertEqual(self.assert_quick(engine_base.unbodied, command), command, (size, part))

    def test_a_huge_command_is_still_cut_from_text(self):
        for part in (LINES, ONE_LINE):
            with self.subTest(part=part):
                command = made_up(part, SIZES[-1]).strip()
                self.assertEqual(scrubbed(f"ran {command} then", {"a": command}), f"ran {DENIED_TEXT} then")


class Reads(unittest.TestCase):
    def test_a_closed_body_is_dropped(self):
        for command, left in (
            ("cat <<EOF > n\nbody\nEOF\nls", "cat <<EOF > n\nls"),
            ("cat <<'EOF'\nbody\nEOF", "cat <<'EOF'"),
            ('cat <<"EOF"\nbody\nEOF', 'cat <<"EOF"'),
            ("cat <<-EOF\n\tbody\n\tEOF\nls", "cat <<-EOF\nls"),
            ("cat <<EOF\nEOF\nls", "cat <<EOF\nls"),
            ("cat <<A <<B\none\nA\ntwo\nB", "cat <<A <<B\ntwo\nB"),
            ("cat <<A\ncat <<B\nA\nkept\nB", "cat <<A\nkept\nB"),
        ):
            with self.subTest(command=command):
                self.assertEqual(engine_base.unbodied(command), left)

    def test_an_unclosed_one_is_kept_and_a_later_closed_one_is_found(self):
        self.assertEqual(engine_base.unbodied("cat <<NO\nkept\ncat <<EOF\nbody\nEOF"), "cat <<NO\nkept\ncat <<EOF")
        self.assertEqual(engine_base.unbodied("cat <<NO <<EOF\nbody\nEOF"), "cat <<NO <<EOF")
        for command in ("cat <<EOF", "cat <<'EOF'\nbody\nE", "cat <<EOF\nbody\n EOF", "cat <<EOF\nbody\nEOF "):
            with self.subTest(command=command):
                self.assertEqual(engine_base.unbodied(command), command)

    def test_three_marks_are_no_heredoc(self):
        command = "cat <<<EOF\nkept\nEOF"
        self.assertEqual(engine_base.unbodied(command), command)

    def test_an_unquoted_word_is_closed_by_the_longest_start_of_it(self):
        self.assertEqual(engine_base.unbodied("cat <<EOF\nbody\nE\nmore\nEO\nls"), "cat <<EOF\nls")


if __name__ == "__main__":
    unittest.main()
