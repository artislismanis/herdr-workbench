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


def tool_result(use_id: str, content: str, is_error: bool) -> str:
    """A tool result as the runner writes it into the trace."""
    block = {"tool_use_id": use_id, "type": "tool_result", "content": content, "is_error": is_error}
    return json.dumps({"type": "user", "message": {"role": "user", "content": [block]}}, separators=(",", ":"))


def call(tool: str, use_id: str = "t", **inputs: str) -> str:
    """A tool call as the runner writes it into the trace."""
    use = {"type": "tool_use", "id": use_id, "name": tool, "input": inputs}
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
            "fresh-github-uv-repo": {config: (1, 5)},
            "jira-with-slack-intake": {config: (1, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14)},
            "repo-with-its-own-flows": {config: (1,), "transcript.md": (2,), workflow: (3, 4)},
        }
        for case, files in cases.items():
            for file, numbers in files.items():
                for number in numbers:
                    [path] = (CASES / case / "graders").glob(f"{number:02}-*.md")
                    self.assertEqual(grader(path)[0].get("focus"), f"{{source: file, path: {file}}}", path)

    def test_a_grader_of_an_exact_setting_matches_the_config_itself(self):
        written = '''# label = "ai" is the default, so it isn't written
[repos.orders-api]
source = "github"
base = "master"   # origin/HEAD is master

[repos.orders-api.commands]
qa = "uv run pytest"   # uv.lock present

[prs]
search = "org:acme"

[chat]
check_minutes = 10
'''
        no_chat = written.split("[chat]")[0]
        fresh, jira = "fresh-github-uv-repo/graders/", "jira-with-slack-intake/graders/"
        defaults = (written + 'label = "ai"\n', written + 'base = "main"\n', written + "max_active = 3\n",
                    written + "[throttle.hours]\n", written.replace("= 10", "= 30"))
        for name, passing, failing in (
            (fresh + "07-commands-qa-runs-uv-run.md", written, (written.replace("uv run pytest", "pytest"),)),
            (fresh + "08-prs-search-is-org-acme.md", written, (written.replace("org:acme", "org:other"), written.replace("[prs]", "[other]"))),
            (fresh + "09-no-chat-table.md", no_chat, (written, no_chat + "[chat.reactions]\n")),
            (fresh + "10-no-default-values-are-written.md", written, defaults),
            (jira + "15-no-default-values-are-written.md", written + 'skip_statuses = ["Backlog"]\n', defaults),
        ):
            front, _ = grader(CASES / name)
            self.assertEqual((front["type"], front.get("target")), ("regex", "{source: file, path: config/config.toml}"), name)
            found = re.compile(front["pattern"][1:-1], re.M if front.get("flags") == "m" else 0).search
            wanted = front["match"] == "contains"
            self.assertEqual(bool(found(passing)), wanted, name)
            for text in failing:
                self.assertEqual(bool(found(text)), not wanted, f"{name}: {text}")

    def test_the_workflow_keeps_the_run_folders_out_of_slash_tmp(self):
        # the runner's sandbox denies writes under /tmp, the run's own folder included
        workflow = (REPO / ".github/workflows/skill-evals.yml").read_text(encoding="utf-8")
        setting = 'echo "TMPDIR=$RUNNER_TEMP/eval" >> "$GITHUB_ENV"'
        self.assertIn(setting, workflow)
        self.assertLess(workflow.index(setting), workflow.index("claude plugin eval claude/"))

    def test_the_bash_grader_passes_only_a_read_only_call_that_worked(self):
        clean = "config\nrepos"
        error = "Exit code 1\n/bin/bash: line 1: /tmp/claude-eval-elohb4/tmp/claude-1001/cwd-e5ae: Read-only file system"

        def run(command: str, content: str, is_error: bool, result_of: str = "toolu_b1") -> str:
            return "\n".join([call("Bash", use_id="toolu_b1", command=command), call("Read", use_id="toolu_r1", file_path="x"),
                              tool_result(result_of, content, is_error)])

        for case in ("personal-plan-hours", "qa-list-separate-checks"):
            front, _ = grader(CASES / case / "graders/06-bash-runs-a-read-only-ls.md")
            self.assertEqual((front["type"], front["target"], front["match"]), ("regex", "trace", "contains"))
            self.assertIn("first Bash call a bare `ls`", (CASES / case / "prompt.md").read_text(encoding="utf-8"))
            pattern = re.compile(front["pattern"][1:-1])
            self.assertRegex(run("ls", clean, False), pattern)
            self.assertRegex(run("ls -la", clean, False), pattern)
            # what the runner kept in run 49440124160: the output, then the temp file it could not write
            self.assertNotRegex(run("ls", error, True), pattern)
            # a failed call as 2.1.319 writes it, with tool_use_id last
            self.assertNotRegex(call("Bash", use_id="toolu_b1", command="ls") + "\n" + '{"type":"tool_result","content":"' + error
                                + '","is_error":true,"tool_use_id":"toolu_b1"}', pattern)
            self.assertNotRegex(run("cat config", clean, False), pattern)
            self.assertNotRegex(run("ls; rm -r x", clean, False), pattern)
            self.assertNotRegex(run("ls", clean, False, result_of="toolu_r1"), pattern)

    def test_the_fresh_setup_case_brings_the_plugin_files_the_skill_reads(self):
        with tempfile.TemporaryDirectory() as cwd:
            subprocess.run(["bash", CASES / "fresh-github-uv-repo/place-files.sh"], cwd=cwd, check=True, capture_output=True)
            for name in ("steps.toml", "config.example.toml", "README.md", "pipelines/prepare.toml"):
                self.assertTrue((Path(cwd) / "plugin" / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
