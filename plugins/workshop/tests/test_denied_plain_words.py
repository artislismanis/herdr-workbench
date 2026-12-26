"""The plain words of a denied search stay in what workshop sends out. All else of the command is cut as before."""

import isolation  # noqa: F401
import itertools
import random
import re
import time
import unittest
from unittest import mock

from workshop import spacing
from workshop.engine_base import DENIED_TEXT, MARKS, SAID, scrubbed, unbodied
from workshop.features.hide_tokens import HIDDEN, hide
from workshop.tools import _parts, refuses_acting

PHRASE = "quiet harbour"
SEARCH = f'grep -E "amber lamp|{PHRASE}|stone bridge" notes.txt'


def old_scrubbed(text, commands):
    """The cut as it was before plain words were left out of it."""
    spans = set()
    for command in (MARKS.sub("", one) for one in commands.values()):
        spans.add(command)
        for line in unbodied(command).split("\n"):
            spans.update(span for span in [line, *_parts(line)] if len(span.split()) > 1)
        kept = hide(command).split(HIDDEN)
        at = len(kept[0])
        for piece in [*filter(None, kept[1:-1]), *kept[1:][-1:]]:
            end = command.index(piece, at) if piece else len(command)
            spans.add(command[at:end])
            at = end + len(piece)
    pieces = re.split(rf"({SAID[0]}.*?{SAID[1]})", text, flags=re.DOTALL)
    pieces[::2] = [MARKS.sub("", piece) for piece in pieces[::2]]
    for span in sorted({span.strip() for span in spans}, key=len, reverse=True):
        if len(span) >= 8:
            pieces[::2] = [piece.replace(span, DENIED_TEXT) for piece in pieces[::2]]
    pieces[1::2] = [piece[len(SAID[0]) : -len(SAID[1])] for piece in pieces[1::2]]
    return hide("".join(pieces))


class Case(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch("shutil.which", lambda name: f"/bin/{name}" if name in ("git", "curl", "bash") else None))

    def assert_kept(self, command, words=PHRASE):
        self.assertEqual(scrubbed(f"The {words} is here.", {"a": command}), f"The {words} is here.", command)

    def assert_cut(self, command, words=PHRASE):
        self.assertEqual(scrubbed(f"The {words} is here.", {"a": command}), f"The {DENIED_TEXT} is here.", command)


class Kept(Case):
    def test_plain_words_between_two_others_in_a_search(self):
        for front, program, quote in itertools.product(("", "sudo ", "LANG=C ", "sudo LANG='a b' ", "cd /x && "), ("grep -E", "egrep", "fgrep", "rg", "git grep -E"), "'\""):
            self.assert_kept(f"{front}{program} {quote}amber lamp|{PHRASE}|stone bridge{quote} notes.txt")

    def test_a_search_over_several_lines_is_one_text(self):
        self.assert_kept(f"grep -F 'amber lamp\n{PHRASE}\nstone bridge' notes.txt")

    def test_letters_of_any_alphabet_and_a_capital_at_the_start(self):
        for words in ("Quiet Harbour", "klusā osta", "тихая гавань"):
            self.assert_kept(SEARCH.replace(PHRASE, words), words)

    def test_common_ways_to_write_a_search(self):
        for command in (f"cat x | {SEARCH} | head -5", f"{SEARCH} 2>/dev/null; {SEARCH}", SEARCH.replace("grep ", "grep --include=*.{md,txt} \\\n  "), SEARCH.replace("bridge", "bridge$"), SEARCH.replace("notes.txt", '"$HOME/x"'), f"{SEARCH} {'$(' * 5}x{')' * 5}"):
            self.assert_kept(command)

    def test_words_that_a_second_denied_search_takes_too(self):
        for second in (SEARCH, f"rg '{PHRASE}|amber lamp' x", f"grep -F '{PHRASE}' x"):
            self.assertEqual(scrubbed(PHRASE, {"a": SEARCH, "b": second}), PHRASE, second)


class Cut(Case):
    def test_the_whole_command_and_each_line_outside_the_search(self):
        command = f"curl -u a:b https://h.invalid\nstone garden\n{SEARCH}"
        for words in (command, *command.split("\n")):
            self.assert_cut(command, words)

    def test_a_part_that_starts_with_a_program(self):
        for command in ("cd /x && git status", 'bash -c "true; git status; true"', SEARCH.replace(PHRASE, "git status")):
            self.assert_cut(command, "git status")
        self.assert_cut(SEARCH.replace(PHRASE, "source secrets"), "source secrets")  # a command of the shell itself

    def test_a_part_that_is_more_than_plain_words(self):
        for words in ("quiet /srv/harbour", "quiet --harbour", "quiet harbour7", "quiet a@h.invalid", "quiet https://h.invalid", "quiet hArbour", "quiet_harbour x"):
            self.assert_cut(SEARCH.replace(PHRASE, words), words)

    def test_a_value_the_scanner_flags(self):
        made = "".join(["Zq7w", "Lm2x", "Vb9n", "Kd4r"])  # in parts, so no scanner reads it as real
        self.assert_cut(SEARCH.replace(PHRASE, f"API_TOKEN={made} x"), made)

    def test_words_that_are_a_command_too(self):
        for command in (f"{SEARCH}; {PHRASE}", f"{PHRASE}\n{SEARCH}", f"{SEARCH} # x; {PHRASE}", f"cat <<E-F\n{PHRASE}\nE-F\n{SEARCH}"):
            self.assert_cut(command)
        self.assertNotIn(PHRASE, scrubbed(PHRASE, {"a": SEARCH, "b": f"true; {PHRASE}"}))

    def test_words_inside_a_longer_part_that_is_no_search(self):
        for command in (
            f'export PASS="{PHRASE}"; {SEARCH}', f"PGPASSWORD='{PHRASE}' psql -h h.invalid; {SEARCH}", f"tool login --password '{PHRASE}' && {SEARCH}", f"echo '{PHRASE}' | sudo -S true; {SEARCH}",
            f"PASS='{PHRASE}' {SEARCH}", f"{SEARCH} # the pass is {PHRASE}", f"{SEARCH}\ncat <<E-F\npass: {PHRASE}\nE-F", f"sudo {PHRASE}; {SEARCH}", f"if {PHRASE}; then x; fi; {SEARCH}", f"{PHRASE} > out; {SEARCH}",
        ):
            self.assert_cut(command)
            other = command.replace(SEARCH, "true")
            self.assertEqual(scrubbed(PHRASE, {"a": SEARCH, "b": other}), DENIED_TEXT, other)

    def test_words_that_a_shell_joins_in_another_way(self):
        for words in ("quiet\\ harbour", "'quiet'\\ 'harbour'", '"quiet "harbour', "quiet' 'harbour", "qui'et harbour'", "'quiet \\\nharbour'"):
            self.assert_cut(f"tool --password {words}; {SEARCH}")

    def test_words_that_are_no_argument_of_a_search(self):
        text = f"amber lamp|{PHRASE}|stone bridge"
        for command in (
            f"echo '{text}'", f"python3 -c '{text}'", f"gh pr create --body '{text}'", f"X='{text}' grep x y", f"grep x <<< '{text}'", f"grep x > '{text}'",
            f"bash -c '{SEARCH}'", f'echo "$({SEARCH})"', f'grep "$({SEARCH})" x', f'grep "x|$(true; {PHRASE}; true)|y" x', f"grep x $(bash -c '{text}')",
            f"bash -c $(x) grep '{text}'", f"sudo -u grep bash -c '{text}'", f'grep () {{ bash -c "{text}"; }}', f"grep x; bash -c '{text}'",
        ):
            self.assert_cut(command)

    def test_a_command_that_cant_be_read_is_cut_as_before(self):
        for command in (f"{SEARCH}; echo 'open", f"{SEARCH} {'$(' * 60}x{')' * 60}", SEARCH.replace("amber", "\ue022amber")):
            self.assert_cut(command)
        with mock.patch.object(spacing, "_parts", side_effect=ValueError("no")):
            self.assert_cut(SEARCH)

    def test_nothing_is_cut_for_an_empty_command(self):
        self.assert_kept("")
        self.assertEqual(scrubbed(PHRASE, {}), PHRASE)

    def test_a_long_command_takes_under_a_second(self):
        letters = "abcdefghij"
        many = "|".join(f"{''.join(four)} harbour" for four in itertools.product(letters, repeat=4))
        for command in (f"grep -E '{many}' x", SEARCH.replace(PHRASE, "|".join([PHRASE] * 4000)), f"{SEARCH}; " * 1000, f"{SEARCH} {'$(a) ' * 12000}"):
            start = time.perf_counter()
            scrubbed(f"ran {command} then", {"a": command})
            self.assertLess(time.perf_counter() - start, 1, command[:80])
        self.assert_cut(f"grep -E 'x|{many}' x", "abcd harbour")  # too many names to look up on the `PATH`


class Guard(unittest.TestCase):
    def test_the_acting_guard_still_splits_inside_quotes(self):
        for mark in "|;":
            self.assertTrue(refuses_acting(f'grep -E "a{mark} workshop approve r/5 {mark}b" x'))


class Always(Case):
    """Over made-up commands, from a fixed seed."""

    WORDS = ("quiet", "harbour", "Stone", "git", "curl", "/srv/x", "--all", "a7b", "hArbour", "eval", "лес")
    JOINS = ("|", ";", " && ", "\n", " || ")

    def phrase(self, rng):
        return " ".join(rng.choices(self.WORDS, k=rng.randint(1, 3)))

    def quoted(self, rng):
        quote = rng.choice("'\"")
        return quote + "".join(self.phrase(rng) + rng.choice(self.JOINS) for _ in range(rng.randint(0, 4))) + self.phrase(rng) + quote

    def made(self, rng, programs):
        """A command, and the same command less the texts that a search takes."""
        pieces, outside = [], []
        for _ in range(rng.randint(1, 4)):
            program, text, phrase = rng.choice(programs), self.quoted(rng), self.phrase(rng)
            shape = rng.choice(("{0} {1} x", "{2}", "{0} {1} x", "sudo {0} {1}", "{0} x # {2}", "$({0} {1})", "{0} x ]] {0} {1}", 'export X="{2}"', "{0} {1} x # y; {2}; z"))
            pieces.append(shape.format(program, text, phrase))
            searched = shape[0] != "$" and program in ("grep -E", "rg", "git grep")
            outside.append(shape.format(program, "''" if searched else text, phrase))
        joins, end = rng.choices(self.JOINS, k=len(pieces) - 1), rng.choice(("",) * 9 + (" 'open",))
        return tuple("".join(itertools.chain.from_iterable(itertools.zip_longest(some, joins, fillvalue=""))) + end for some in (pieces, outside))

    def test_each_part_that_was_cut_still_is_but_for_plain_words_of_a_search(self):
        rng, spared = random.Random(1260), 0
        for _ in range(4000):
            command, outside = self.made(rng, ("grep -E", "rg", "git grep", "echo", "bash -c"))
            for part in {command, *command.split("\n"), *_parts(command)}:
                old, new = (cut(part, {"a": command}) for cut in (old_scrubbed, scrubbed))
                if old == new:
                    continue
                spared += 1
                self.assertFalse(command.endswith("'open") and "#" not in command, command)  # in a comment it opens nothing
                first, *rest = part.split()
                self.assertIn(first, ("quiet", "harbour", "Stone", "лес"), command)
                self.assertFalse({"/srv/x", "--all", "a7b", "hArbour"} & set(rest), (command, part))
                self.assertNotIn(part, outside, command)
        self.assertGreater(spared, 100)

    def test_old_and_new_agree_with_no_quoted_search(self):
        rng = random.Random(1260)
        for _ in range(4000):
            command, _ = self.made(rng, ("echo", "bash -c", "python3 -c", "gh pr create --body"))
            text = f"{command} then {' '.join(_parts(command))} and {self.phrase(rng)}"
            self.assertEqual(scrubbed(text, {"a": command}), old_scrubbed(text, {"a": command}), command)


if __name__ == "__main__":
    unittest.main()
