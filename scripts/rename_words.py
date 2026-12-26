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
        "scripts/move_state.py",
        *(f"plugins/workshop/tests/test_move_state{one}.py" for one in ("", "_drop_reason", "_format_3", "_sample_timer", "_send_back_sender", "_undo", "_wrong_type")))
PLAIN = ("names", "strings", "words", "files", "folders", "tests", "code", "beside", "prose")
LISTS = {"skip": "paths", "keep": "phrases", "calls": "names"}
EXTRA = {"attrs": "except", "kwargs": "values"}
QUOTED = re.compile(r"""(?s)^([A-Za-z]*)('{3}|"{3}|'|")(.*)\2$""")


def bounded(words):
    """A pattern for any of these words with no letter, digit, `_` or `-` beside it, the longest first."""
    either = "|".join(map(re.escape, sorted(words, key=len, reverse=True)))
    return re.compile(rf"(?<![\w-])(?:{either})(?![\w-])" if either else r"(?!)")


def in_prose(text, words):
    """Each of these words in plain text. One in a path, a name, a tag, a key or quotes of its own is code."""
    for found in bounded(words).finditer(text):
        before, after = text[:found.start()][-1:], text[found.end():found.end() + 2]
        if not (before and before in "./`{<[$@#\\=|" or re.match(r"[`}/=>(|\]]|\.\w|:\S| =", after) or before in ("'", '"') and after[:1] == before):
            yield found


def slugs(text, words):
    """Each of these words in the anchor of a link, as (start, end, new). The heading it leads to changes too."""
    for link in re.finditer(r"(?<=[(\w])#([\w-]+)", text):
        for part in re.finditer(r"[^-]+", link[1]):
            if part[0] in words:
                yield link.start(1) + part.start(), link.start(1) + part.end(), words[part[0]][0].replace(" ", "-")


def spelt(code):
    """The tokens of a piece of Python. It can be no whole statement."""
    skip = (tokenize.NEWLINE, tokenize.NL, tokenize.ENDMARKER)
    found = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(code).readline):
            if token.type not in skip:
                found.append(token.string)
    except tokenize.TokenError:  # an open bracket, once every token is out
        pass
    return tuple(found)


def listed(value):
    return isinstance(value, list) and all(isinstance(one, str) for one in value)


def load(paths):
    """The tables as one, and each thing wrong with them. An entry is `old: (new, the owners or values it names)`."""
    tables = {section: {} for section in (*PLAIN, *EXTRA)} | {section: [] for section in LISTS} | {"modules": set(), "once": {}}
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
            if section == "once" and isinstance(entries, dict) and set(entries) == {"while", "words"} and isinstance(entries["while"], str) and isinstance(entries["words"], dict):
                tables["once"] = entries
                continue
            if section not in tables or section in ("modules", "once") or not isinstance(entries, dict):
                faults.append(f"{path.name}: unknown section `{section}`")
                continue
            for old, value in entries.items():
                key = f"{path.name}: unknown key or wrong value at `{section}.{old}`"
                if section in LISTS:
                    if old == LISTS[section] and listed(value):
                        tables[section] += value
                    else:
                        faults.append(key)
                    continue
                extra = EXTRA.get(section)
                entry = value if extra else {"to": value}
                if not (isinstance(entry, dict) and set(entry) <= {"to", extra} and isinstance(entry.get("to"), str) and listed(entry.get(extra, []))):
                    faults.append(key)
                    continue
                new, more = entry["to"], set(entry.get(extra, []))
                if section in ("code", "beside", "folders", "tests"):  # these go by what is around the word, so it can have another new word elsewhere
                    if tables[section].setdefault(old, (new, more)) != (new, more):
                        faults.append(f"`{old}` has two new words in `{section}`")
                    continue
                plain = re.sub("[_-]", " ", re.sub("(?<=[a-z])(?=[A-Z])", " ", new)).lower()
                form, table = first.setdefault((old, section == "strings"), (plain, path.name))  # a string is a name in code, so prose can say it another way
                had, others = tables[section].get(old, (new, set()))
                if form != plain or had != new:
                    faults.append(f"`{old}` has two new words, in {table} and {path.name}")
                tables[section][old] = (new, more | others)
                news.append((new, path.name))
    olds = bounded({old for old, _ in first})
    faults += [f"{table}: the new word `{new}` holds the old word `{found[0]}`, so a second run would change it again"
               for new, table in news if (found := olds.search(new))]
    return tables, faults


def in_test(name, tables):
    """The name of a test with each old word in it swapped, or "" for the name of a module."""
    either = "|".join(sorted(tables["tests"], key=len, reverse=True))
    if name in tables["modules"]:
        return ""
    return re.sub(rf"(?<=_)(?:{either})(?=_|$)", lambda found: tables["tests"][found[0]][0], name) if either else name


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
    if old.startswith("test_"):
        return in_test(old, tables)
    return tables["names"].get(old, ("",))[0]


def beside(tokens, tables):
    """By place, the strings to swap for each token of a statement that reads or sets an attribute of the tables."""
    found, start = {}, 0
    for at, token in enumerate(tokens):
        if token.type in (tokenize.NEWLINE, tokenize.ENDMARKER):
            if any(tokens[one].string in tables["attrs"] and tokens[one - 1].string == "." and tokens[one - 2].string not in tables["attrs"][tokens[one].string][1]
                   for one in range(start + 1, at)):
                found |= dict.fromkeys(range(start, at), tables["strings"] | tables["beside"])
            start = at + 1
    return found


def parameters(tokens, tables):
    """By place, the new name of each use of a parameter that a `code` entry renames with its default, as `status="running"`."""
    renames = {parts: spelt(new)[0] for old, (new, _) in tables["code"].items() if len(parts := spelt(old)) == 3 and parts[1] == "=" and parts[0] != spelt(new)[0]}
    found = {}
    for at, token in enumerate(tokens):
        if token.string != "def" or token.type != tokenize.NAME:
            continue
        end, deep = at, 0
        while tokens[end].type != tokenize.NEWLINE:
            end += 1
        olds = {parts[0]: new for one in range(at, end) if tokens[one - 1].string == "," and (parts := tuple(each.string for each in tokens[one:one + 3])) in renames and (new := renames[parts])}
        if olds and tokens[end + 1].type == tokenize.INDENT:
            for end in range(end + 1, len(tokens)):
                deep += {tokenize.INDENT: 1, tokenize.DEDENT: -1}.get(tokens[end].type, 0)
                if not deep:
                    break
        found |= {one: olds[tokens[one].string] for one in range(at, end) if olds and tokens[one].string in olds and tokens[one - 1].string != "."}
    return found


def python_edits(text, tables, odd):
    """The (start, end, new) of each name and whole string to swap, and a mask of where a word may not.

    It adds to `odd` the (line, word) of each name to edit by hand.
    """
    starts = [0, *(found.end() for found in re.finditer("\n", text))]
    tokens = [token for token in tokenize.generate_tokens(io.StringIO(text).readline) if token.type not in (tokenize.COMMENT, tokenize.NL)]
    edits, taken = [], bytearray(len(text))
    phrases = {}
    for old, (new, _) in tables["code"].items():
        parts = spelt(old)
        phrases.setdefault(parts[0], []).append((parts, new))
    done = 0  # the first token past the last phrase
    near, renames = beside(tokens, tables), parameters(tokens, tables)
    opened = []  # each open bracket, `def` for that of its parameters, and each `lambda` up to its `:`
    for at, token in enumerate(tokens):
        mark = token.string if token.type in (tokenize.OP, tokenize.NAME) else ""
        if mark in ("(", "[", "{", "lambda"):
            opened.append("def" if at > 1 and tokens[at - 2].string == "def" else "call" if mark == "(" and at and tokens[at - 1].string in tables["calls"] else mark)
        elif mark in (")", "]", "}") and opened or mark == ":" and opened[-1:] == ["lambda"]:
            opened.pop()
        if at < done:
            continue
        same = [one for one in phrases.get(token.string, ()) if tuple(each.string for each in tokens[at:at + len(one[0])]) == one[0]]
        if same:
            parts, new = max(same, key=lambda one: len(one[0]))
            last, done = tokens[at + len(parts) - 1], at + len(parts)
            start, end = starts[token.start[0] - 1] + token.start[1], starts[last.end[0] - 1] + last.end[1]
            taken[start:end] = b"\1" * (end - start)
            if parts[2:] == parts[:1] and at in renames:  # the value is the renamed parameter
                new = f"{renames[at]}={renames[at]}"
            edits.append((start, end, new))
            continue
        if token.type not in (tokenize.NAME, tokenize.STRING):
            continue
        start = starts[token.start[0] - 1] + token.start[1]
        end = start + len(token.string)
        if text[start:end] != token.string:
            raise SyntaxError(f"tokenize misplaced a token on line {token.start[0]}")
        if token.type == tokenize.NAME:
            new = renames.get(at) or renamed(tokens, at, tables, "".join(opened[-1:]).replace("call", "("))
            if new is None:
                odd.append((token.start[0], token.string))
        elif (found := QUOTED.match(token.string)) and found[3] in (olds := near.get(at) or (tables["strings"] | tables["beside"] if opened[-1:] == ["call"] and tokens[at - 1].string in "(," and tokens[at + 1].string in ",)" else tables["strings"])):
            new = olds[found[3]][0]
            start, end = start + found.start(3), start + found.end(3)
        elif found and re.fullmatch(r"test_\w+", found[3]) and (new := in_test(found[3], tables)):
            start, end = start + found.start(3), start + found.end(3)
        else:
            continue
        taken[start:end] = b"\1" * (end - start)
        if new:
            edits.append((start, end, new))
    return edits, taken


def swap(text, python, tables, odd=None, prose=True):
    edits, taken = python_edits(text, tables, [] if odd is None else odd) if python else ([], bytearray(len(text)))
    for phrase in tables["keep"]:
        for found in re.finditer(re.escape(phrase), text):
            taken[found.start():found.end()] = b"\1" * len(phrase)
    words = [(found.start(), found.end(), tables["words"][found[0]][0]) for found in bounded(tables["words"]).finditer(text)]
    prosed = [*((found.start(), found.end(), tables["prose"][found[0]][0]) for found in in_prose(text, tables["prose"])), *slugs(text, tables["prose"])] if prose else []
    for start, end, new in words + prosed:
        if not any(taken[start:end]):
            taken[start:end] = b"\1" * (end - start)
            edits.append((start, end, new))
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def git(root, *args, ok=(0,)):
    ran = subprocess.run(["git", "-C", str(root), *args], stdout=subprocess.PIPE)
    if ran.returncode not in ok:
        raise subprocess.CalledProcessError(ran.returncode, ran.args)
    return ran.stdout.decode("utf-8", "surrogateescape")


def with_once(root, names, tables):
    """The tables with the words of `[once]`, while the phrase it names is left in a file. One of its words is also the new word of another entry, so a second run must not see it."""
    once = tables["once"]
    if not once or not git(root, "grep", "-lIF", "--untracked", "-e", once["while"], "--", *names, ok=(0, 1)):
        return tables
    words = {old: (new, set()) for old, new in once["words"].items()}
    return tables | {"words": tables["words"] | words}


def plan(root, tables):
    """What to write as (name, old, new), what to rename as (name, to), and each file left as it is, with why."""
    writes, moves, left = [], [], []
    kept = (*KEPT, *tables["skip"])
    names = sorted(set(filter(None, git(root, "ls-files", "-z").split("\0"))))
    swapped = [name for name in names if not any(name == one or one.endswith("/") and name.startswith(one) for one in kept)]
    tables["modules"] = {PurePosixPath(name).stem for name in names if name.endswith(".py")}
    first = with_once(root, swapped, tables)
    for name in swapped:
        path = root / name
        if path.is_symlink() or not path.is_file():
            continue
        try:
            old = path.read_bytes().decode("utf-8")
            python = path.suffix == ".py" or bool(re.match("#!.*python", old))
            odd = []
            prose = path.suffix != ".json"  # the queries of a dashboard hold bare names
            new = swap(old, python, first, odd, prose)
            if swap(new, python, tables, None, prose) != new:  # the words beside a new one can spell another old one
                left.append(f"{name}: one swap leads to another, so edit it by hand")
                continue
        except (UnicodeDecodeError, SyntaxError, tokenize.TokenError) as error:
            left.append(f"{name}: {error}")
            continue
        left += [f"{name}:{line}: `{word}` in an unpacking or a `lambda`, so edit it by hand" for line, word in odd]
        if new != old:
            writes.append((name, old, new))
        to = PurePosixPath(*(tables["folders"].get(part, (part,))[0] for part in PurePosixPath(name).parent.parts), tables["files"].get(path.stem, (path.stem,))[0] + path.suffix)
        if str(to) != name:
            moves.append((name, str(to)))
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
            (root / to).parent.mkdir(parents=True, exist_ok=True)
            git(root, "mv", "--", name, to)
    done = "Changed" if args.apply else "Would change"
    print(f"{done} {lines} lines in {len(writes)} files, and {len(moves)} file names.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
