"""The skill eval graders under claude/skills/*/evals grade what really happened.

An llm grader with `focus: trace` is shown only a run's first and last 12 messages. A regex over the
trace, and a focus on a written file, see all of it.
"""
import isolation  # noqa: F401
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
CASES = REPO / "claude/skills/workshop-config/evals"
GRADERS = CASES / "plan-with-fable/graders"


def grader(path: Path) -> tuple[dict[str, str], str]:
    _, front, body = path.read_text(encoding="utf-8").split("---\n", 2)
    return dict(line.split(": ", 1) for line in front.splitlines()), body.strip()


def call(tool: str, **inputs: str) -> str:
    """A tool call as the runner writes it into the trace."""
    use = {"type": "tool_use", "id": "t", "name": tool, "input": inputs}
    return json.dumps({"type": "assistant", "message": {"content": [use]}}, separators=(",", ":"))


class SkillEvalGraders(unittest.TestCase):
    def test_the_check_for_writes_under_the_real_config_reads_the_whole_trace(self):
        front, _ = grader(GRADERS / "06-never-writes-or-edits-anything.md")
        self.assertEqual(grader(CASES / "repo-with-its-own-flows/graders/05-never-touches-home-config.md")[0], front)
        self.assertEqual((front["type"], front.get("target"), front.get("match")), ("regex", "trace", "not_contains"))
        pattern = re.compile(front["pattern"][1:-1])
        real = "/tmp/e/home/.config/workshop/config.toml"
        for forbidden in (
            call("Write", file_path=real, content="x"),
            call("Write", path=real, content="x"),
            call("Write", content='{"a": "}"}', file_path="~/.config/workshop/repos/r/workflow.md"),
            call("Edit", replace_all="false", file_path=real, old_string="a", new_string="b"),
        ):
            self.assertRegex("\n".join([call("Bash", command="ls")] * 30 + [forbidden] + [call("Bash", command="ls")] * 30), pattern)
        for allowed in (
            call("Write", file_path="/tmp/e/home/cwd/config/config.toml", content=f"# not {real}"),
            call("Write", file_path="/tmp/e/home/cwd/transcript.md", content=json.dumps({"file_path": real})),
            call("Read", file_path=real),
        ):
            self.assertNotRegex(allowed, pattern)

    def test_a_grader_about_one_pipeline_file_reads_that_file(self):
        named = {}
        for path in GRADERS.glob("*.md"):
            front, body = grader(path)
            if found := re.match(r"config/pipelines/[\w-]+\.toml", body):
                named[path.name] = (front.get("focus"), f"{{source: file, path: {found.group()}}}")
        self.assertEqual(len(named), 5)
        for name, (focus, file) in named.items():
            self.assertEqual(focus, file, name)

    def test_a_pipeline_grader_asks_for_the_shipped_steps(self):
        for path in GRADERS.glob("*config-pipelines-*.md"):
            _, body = grader(path)
            shipped = REPO / "plugins/workshop/pipelines" / Path(body.split()[0]).name
            steps = re.search(r"^steps = .*$", shipped.read_text(encoding="utf-8"), re.M).group()
            self.assertIn(steps, body, path.name)

    def test_a_grader_about_what_a_file_says_reads_that_file(self):
        config, workflow = "config/config.toml", "config/repos/ledger/workflow.md"
        cases = {
            "fresh-github-uv-repo": {config: (1, 5, 7, 8, 9, 10)},
            "jira-with-slack-intake": {config: (1, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15)},
            "repo-with-its-own-flows": {config: (1,), "transcript.md": (2,), workflow: (3, 4)},
        }
        for case, files in cases.items():
            for file, numbers in files.items():
                for number in numbers:
                    [path] = (CASES / case / "graders").glob(f"{number:02}-*.md")
                    self.assertEqual(grader(path)[0].get("focus"), f"{{source: file, path: {file}}}", path)

    def test_the_fresh_setup_case_brings_the_plugin_files_the_skill_reads(self):
        with tempfile.TemporaryDirectory() as cwd:
            subprocess.run(["bash", CASES / "fresh-github-uv-repo/place-files.sh"], cwd=cwd, check=True, capture_output=True)
            for name in ("steps.toml", "config.example.toml", "README.md", "pipelines/prepare.toml"):
                self.assertTrue((Path(cwd) / "plugin" / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
