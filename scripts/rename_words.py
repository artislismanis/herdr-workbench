#!/usr/bin/env python3
"""Swaps every old word for its new one in a checkout, by the tables in rename/.

Usage: rename_words.py <checkout> [table.toml ...] [--apply]

With no --apply it prints each change and writes nothing. With no table it takes every one in rename/.
"""

import argparse
import io
import os
import re
import shutil
import subprocess
import sys
import tokenize
import tomllib
from pathlib import Path, PurePosixPath

TABLES = Path(__file__).resolve().parent / "rename"
# The script's own files are kept, or a swap rewrites the old words in the tables that the next branch needs.
KEPT = ("CHANGELOG.md", "docs/decisions/", "plugins/workshop/evals/free/recorded/gh.json",
        "scripts/rename_words.py", "scripts/rename/", "plugins/workshop/tests/test_rename_words.py",
        "scripts/move_state.py", "plugins/workshop/tests/test_move_state.py")
PLAIN = ("names", "strings", "words", "files")
EXTRA = {"attrs": "except", "kwargs": "values"}
QUOTED = re.compile(r"""(?s)^([A-Za-z]*)('{3}|"{3}|'|")(.*)\2$""")


def bounded(words):
    """A pattern for any of these words with no letter, digit, `_` or `-` beside it, the longest first."""
    either = "|".join(map(re.escape, sorted(words, key=len, reverse=True)))
    return re.compile(rf"(?<![\w-])(?:{either})(?![\w-])" if either else r"(?!)")


def listed(value):
    return isinstance(value, list) and all(isinstance(one, str) for one in value)


def load(paths):
    """The tables as one, and each thing wrong with them. An entry is `old: (new, the owners or values it names)`."""
    tables = {section: {} for section in (*PLAIN, *EXTRA)} | {"skip": []}
    faults, first, news = [], {}, []
    for path in map(Path, paths):
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            faults.append(f"{path.name}: {error}")
            continue
        for section, entries in data.items():
            if section == "saved" and isinstance(entries, dict):  # names in saved runs, which move_state.py reads and checks
                continue
            if section not in tables or not isinstance(entries, dict):
                faults.append(f"{path.name}: unknown section `{section}`")
                continue
            for old, value in entries.items():
                key = f"{path.name}: unknown key or wrong value at `{section}.{old}`"
                if section == "skip":
                    if old == "paths" and listed(value):
                        tables["skip"] += value
                    else:
                        faults.append(key)
                    continue
                extra = EXTRA.get(section)
                entry = value if extra else {"to": value}
                if not (isinstance(entry, dict) and set(entry) <= {"to", extra} and isinstance(entry.get("to"), str) and listed(entry.get(extra, []))):
                    faults.append(key)
                    continue
                new, more = entry["to"], set(entry.get(extra, []))
                form, table = first.setdefault(old, (re.sub("[_-]", " ", new), path.name))
                had, others = tables[section].get(old, (new, set()))
                if form != re.sub("[_-]", " ", new) or had != new:
                    faults.append(f"`{old}` has two new words, in {table} and {path.name}")
                tables[section][old] = (new, more | others)
                news.append((new, path.name))
    olds = bounded(first)
    faults += [f"{table}: the new word `{new}` holds the old word `{found[0]}`, so a second run would change it again"
               for new, table in news if (found := olds.search(new))]
    return tables, faults


def renamed(tokens, at, tables, within):
    """The new word for the Python name at `tokens[at]`, "" to leave it, or None to leave it and list its line.

    `within` is the innermost thing open around it.
    """
    old = tokens[at].string
    before = tokens[at - 1].string if at else ""
    after = [token.string for token in tokens[at + 1:at + 3]]
    if within != "def" and old in tables["kwargs"] and before in ("(", ",") and after[:1] == ["="] and (value := QUOTED.match(after[-1])):
        new, values = tables["kwargs"][old]
        if value[3] in values:
            return new if within == "(" else None
    if old in tables["attrs"] and before == ".":
        new, owners = tables["attrs"][old]
        return "" if tokens[at - 2].string in owners else new
    return tables["names"].get(old, ("",))[0]


def python_edits(text, tables, odd):
    """The (start, end, new) of each name and whole string to swap, and a mask of where a word may not.

    It adds to `odd` the (line, word) of each name to edit by hand.
    """
    starts = [0, *(found.end() for found in re.finditer("\n", text))]
    tokens = [token for token in tokenize.generate_tokens(io.StringIO(text).readline) if token.type not in (tokenize.COMMENT, tokenize.NL)]
    edits, taken = [], bytearray(len(text))
    opened = []  # each open bracket, `def` for that of its parameters, and each `lambda` up to its `:`
    for at, token in enumerate(tokens):
        mark = token.string if token.type in (tokenize.OP, tokenize.NAME) else ""
        if mark in ("(", "[", "{", "lambda"):
            opened.append("def" if at > 1 and tokens[at - 2].string == "def" else mark)
        elif mark in (")", "]", "}") and opened or mark == ":" and opened[-1:] == ["lambda"]:
            opened.pop()
        if token.type not in (tokenize.NAME, tokenize.STRING):
            continue
        start = starts[token.start[0] - 1] + token.start[1]
        end = start + len(token.string)
        if text[start:end] != token.string:
            raise SyntaxError(f"tokenize misplaced a token on line {token.start[0]}")
        if token.type == tokenize.NAME:
            new = renamed(tokens, at, tables, "".join(opened[-1:]))
            if new is None:
                odd.append((token.start[0], token.string))
        elif (found := QUOTED.match(token.string)) and found[3] in tables["strings"]:
            new = tables["strings"][found[3]][0]
            start, end = start + found.start(3), start + found.end(3)
        else:
            continue
        taken[start:end] = b"\1" * (end - start)
        if new:
            edits.append((start, end, new))
    return edits, taken


def swap(text, python, tables, odd=None):
    edits, taken = python_edits(text, tables, [] if odd is None else odd) if python else ([], bytearray(len(text)))
    edits += [(found.start(), found.end(), tables["words"][found[0]][0])
              for found in bounded(tables["words"]).finditer(text) if not any(taken[found.start():found.end()])]
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, stdout=subprocess.PIPE).stdout.decode("utf-8", "surrogateescape")


def plan(root, tables):
    """What to write as (name, old, new), what to rename as (name, to), and each file left as it is, with why."""
    writes, moves, left = [], [], []
    kept = (*KEPT, *tables["skip"])
    for name in sorted(set(filter(None, git(root, "ls-files", "-z").split("\0")))):
        path = root / name
        if path.is_symlink() or not path.is_file() or any(name == one or one.endswith("/") and name.startswith(one) for one in kept):
            continue
        try:
            old = path.read_bytes().decode("utf-8")
            python = path.suffix == ".py" or bool(re.match("#!.*python", old))
            odd = []
            new = swap(old, python, tables, odd)
            if swap(new, python, tables) != new:  # the words beside a new one can spell another old one
                left.append(f"{name}: one swap leads to another, so edit it by hand")
                continue
        except (UnicodeDecodeError, SyntaxError, tokenize.TokenError) as error:
            left.append(f"{name}: {error}")
            continue
        left += [f"{name}:{line}: `{word}` in an unpacking or a `lambda`, so edit it by hand" for line, word in odd]
        if new != old:
            writes.append((name, old, new))
        if path.stem in tables["files"]:
            moves.append((name, str(PurePosixPath(name).with_name(tables["files"][path.stem][0] + path.suffix))))
    return writes, moves, left


def main(argv=None):
    if sys.version_info < (3, 12):
        print("rename_words: it needs Python 3.12 or later")
        return 1
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("checkout")
    parser.add_argument("tables", nargs="*")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    tables, faults = load(args.tables or sorted(TABLES.glob("*.toml")))
    if faults:
        print("\n".join(faults))
        return 1
    root = Path(git(args.checkout, "rev-parse", "--show-toplevel").rstrip("\n"))
    writes, moves, left = plan(root, tables)
    targets = [to for _, to in moves]
    clashes = [f"{name} -> {to}: {to} is already there, so nothing is written" for name, to in moves
               if os.path.lexists(root / to) or targets.count(to) > 1]
    if clashes:
        print("\n".join(clashes))
        return 1
    lines = 0
    for name, old, new in writes:
        for number, (was, now) in enumerate(zip(old.split("\n"), new.split("\n")), 1):
            if was != now:
                lines += 1
                print(f"{name}:{number}\n- {was.rstrip()}\n+ {now.rstrip()}")
    for name, to in moves:
        print(f"{name} -> {to}")
    for why in left:
        print(f"left as it is: {why}")
    if args.apply:
        for name, _, new in writes:
            path = root / name
            spare = path.with_name(path.name + ".rename-tmp")  # a fixed name, so a run after a stop takes it over
            spare.write_bytes(new.encode("utf-8"))
            shutil.copymode(path, spare)
            os.replace(spare, path)
        for name, to in moves:
            git(root, "mv", "--", name, to)
    done = "Changed" if args.apply else "Would change"
    print(f"{done} {lines} lines in {len(writes)} files, and {len(moves)} file names.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
