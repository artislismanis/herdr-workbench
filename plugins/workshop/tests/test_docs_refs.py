import isolation  # noqa: F401
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FILES = [
    ROOT / "claude/skills/workshop-config/SKILL.md",
    ROOT / "plugins/workshop/config.example.toml",
    ROOT / "plugins/workshop/pipelines/ticket.toml",
    ROOT / "plugins/workshop/profiles.toml",
]
CITE = re.compile(r"(docs/(?:how-to|reference)/[\w-]+\.md)`?, ([^.\n]+?)(?:[.,:)]| says|$| \|)")
PLACERS = sorted((ROOT / "claude/skills/workshop-config/evals").glob("*/place-files.sh"))


def headings(page):
    return {m[1].strip() for m in re.finditer(r"^#+ (.+)$", page.read_text(), re.MULTILINE)}


class DocsRefs(unittest.TestCase):
    def test_no_file_sends_a_moved_section_to_the_readme(self):
        for f in FILES:
            for n, line in enumerate(f.read_text().splitlines(), 1):
                if "README" in line:
                    self.assertRegex(line, r"README\.md|Set up", f"{f.name}:{n}")

    def test_each_cited_page_holds_the_cited_heading(self):
        found = 0
        for f in FILES:
            for n, line in enumerate(f.read_text().splitlines(), 1):
                for path, section in CITE.findall(line):
                    found += 1
                    page = ROOT / path
                    self.assertTrue(page.is_file(), f"{f.name}:{n} {path}")
                    self.assertIn(section.strip(), headings(page), f"{f.name}:{n} {path}")
        self.assertGreater(found, 15)

    def test_each_sandbox_with_the_readme_holds_the_docs_the_readme_links(self):
        copying = [p for p in PLACERS if "README.md" in p.read_text()]
        self.assertGreaterEqual(len(copying), 3)
        for script in copying:
            with self.subTest(case=script.parent.name), tempfile.TemporaryDirectory() as work:
                subprocess.run(["bash", str(script)], cwd=work, check=True, capture_output=True)
                link = Path(work) / "plugin" / "../../docs/reference/pipelines.md"
                self.assertTrue(link.is_file())
                self.assertTrue((Path(work) / "docs/how-to/change-a-pipeline.md").is_file())


if __name__ == "__main__":
    unittest.main()
