"""Every relative link and #anchor in the docs, the feature pages and the READMEs that point into them resolves."""

import isolation  # noqa: F401
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features.plan_check import sections  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
FILES = [*sorted((ROOT / "docs").rglob("*.md")), *sorted((ROOT / "plugins/workshop/workshop/features").glob("*.md")), *(ROOT / name for name in ("README.md", "CONTRIBUTING.md", "AGENTS.md", "REVIEW.md", "plugins/workshop/README.md", "plugins/workshop/evals/README.md"))]
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def outside_fences(path):
    fenced = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced:
            yield line


def anchors(path):
    """The anchors GitHub gives the headings of a file."""
    return {name for *_, name in sections(path.read_text(encoding="utf-8").splitlines())}


def broken(path):
    faults = []
    for line in outside_fences(path):
        for target in LINK.findall(re.sub(r"`[^`]*`", "", line)):
            if re.match(r"[a-z]+:", target):
                continue
            name, _, anchor = target.partition("#")
            where = path if not name else (path.parent / name).resolve()
            if not where.exists():
                faults.append(f"{path.name}: {target} is no file")
            elif anchor and where.suffix == ".md" and anchor not in anchors(where):
                faults.append(f"{path.name}: {target} has no such heading")
    return faults


class DocLinks(unittest.TestCase):
    def test_every_link_in_the_docs_resolves(self):
        self.assertEqual([fault for path in FILES for fault in broken(path)], [])

    def test_a_missing_file_and_a_missing_anchor_are_found(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "b.md").write_text("## Real\n", encoding="utf-8")
            page = Path(folder) / "a.md"
            page.write_text("[ok](b.md#real) [file](gone.md) [anchor](b.md#gone) [self](#nope)\n", encoding="utf-8")
            self.assertEqual(len(broken(page)), 3)


if __name__ == "__main__":
    unittest.main()
