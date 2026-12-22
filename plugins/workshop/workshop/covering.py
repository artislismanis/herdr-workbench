"""Which test files `qa` runs for a change, where a repo leaves the full suite to CI: docs/how-to/write-a-qa-command.md."""

import re
import shlex
from pathlib import Path, PurePosixPath

MOST = 30  # test files run for changed code, on top of each changed test file


def commands(work: Path, touched: dict[str, str], found: dict[str, list[str]], changed: list[str]) -> list[str]:
    """What runs after the quick checks, from the test files found for each pattern. An item that starts with `#` runs nothing, and only tells the report."""
    tests = sorted({path for paths in found.values() for path in paths})
    edited = [path for path in tests if path in changed]
    near = _near(work, [path for path in tests if path not in edited], [path for path in changed if path not in tests])
    ran, left = [*edited, *near[:MOST]], near[MOST:]
    said = f"{len(edited)} changed test file{'' if len(edited) == 1 else 's'} and {len(ran) - len(edited)} of the {len(near)} that cover changed code run here. CI runs all {len(tests)}."
    said += f" Left to CI: {', '.join(left)}" if left else ""
    items = [_note(said)]
    for pattern, command in touched.items():
        files = [path for path in ran if path in found[pattern]]
        names = " ".join(shlex.quote(f"./{path}" if path.startswith("-") else path) for path in files)
        items.append(command.replace("{files}", names) if files else _note(f"No test file to run for {pattern}, so its command is skipped."))
    return items


def _note(text: str) -> str:
    return f"# {' '.join(text.split())}"  # one line, as a file's name can hold a newline, which would end the comment


def _near(work: Path, tests: list[str], code: list[str]) -> list[str]:
    """The tests that cover the code by name, closest first: one named after a changed file, then by how often each names one or imports it."""
    if not code:
        return []
    stems = {_plain(path) for path in code}
    names = "|".join(re.escape(PurePosixPath(path).name) for path in code)
    modules = "|".join(re.escape(PurePosixPath(path).stem) for path in code if path.endswith(".py")) or "(?!)"
    wanted = re.compile(rf"(?<![\w.-])(?:{names})(?![\w-])|^\s*(?:from|import)\b.*\b(?:{modules})\b", re.MULTILINE)
    ranked = []
    for path in tests:
        own = _plain(path).removeprefix("test_").removesuffix("_test")
        order = 0 if own in stems else 1 if any(own.startswith(f"{stem}_") for stem in stems) else 2
        hits = len(wanted.findall((work / path).read_text(encoding="utf-8", errors="replace")))
        if hits or order < 2:
            ranked.append((order, -hits, path))
    return [path for *_, path in sorted(ranked)]


def _plain(path: str) -> str:
    return PurePosixPath(path).stem.replace("-", "_")
