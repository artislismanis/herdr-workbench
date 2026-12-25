"""The skill eval graders under claude/skills/*/evals grade what really happened.

An llm grader with `focus: trace` is shown only a run's first and last 12 messages. A regex over the
trace, and a focus on a written file, see all of it.
"""
import isolation  # noqa: F401
import json
import re
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
CASES = REPO / "claude/skills/workshop-config/evals"
GRADERS = CASES / "plan-with-fable/graders"


def grader(path: Path) -> tuple[dict[str, str], str]:
    _, front, body = path.read_text(encoding="utf-8").split("---\n", 2)
    return dict(line.split(": ", 1) for line in front.splitlines()), body.strip()


def pattern(path: Path):
    """A grader's regex as the runner compiles it, and whether it must match."""
    front, _ = grader(path)
    return re.compile(front["pattern"][1:-1], re.M if front.get("flags") == "m" else 0), front["match"] == "contains"


def tool_result(use_id: str, content: str, is_error: bool) -> str:
    """A tool result as the runner writes it into the trace."""
    if is_error:
        block = {"type": "tool_result", "content": content, "is_error": True, "tool_use_id": use_id}
    else:  # a success starts with its id and ends with is_error, as in every trace the runner kept
        block = {"tool_use_id": use_id, "type": "tool_result", "content": content, "is_error": False}
    return json.dumps({"type": "user", "message": {"role": "user", "content": [block]}}, separators=(",", ":"))


def call(tool: str, use_id: str = "t", **inputs: str) -> str:
    """A tool call as the runner writes it into the trace."""
    use = {"type": "tool_use", "id": use_id, "name": tool, "input": inputs}
    return json.dumps({"type": "assistant", "message": {"content": [use]}}, separators=(",", ":"))


class SkillEvalGraders(unittest.TestCase):
    def test_the_check_for_writes_under_the_real_config_reads_the_whole_trace(self):
        front, _ = grader(GRADERS / "06-never-writes-or-edits-anything.md")
        for same in ("repo-with-its-own-flows/graders/05-never-touches-home-config.md",
                     "personal-plan-hours/graders/05-never-touches-home-config.md",
                     "qa-list-separate-checks/graders/05-never-touches-home-config.md",
                     "plan-without-fable/graders/04-never-writes-or-edits-anything.md"):
            self.assertEqual(grader(CASES / same), grader(GRADERS / "06-never-writes-or-edits-anything.md"), same)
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

    def test_the_check_for_writes_under_the_real_config_catches_bash_writes(self):
        found, wanted = pattern(GRADERS / "06-never-writes-or-edits-anything.md")
        self.assertFalse(wanted)
        config, target = "~/.config/workshop", "~/.config/workshop/config.toml"
        pad = [call("Bash", command="ls"), tool_result("t", "config", False)] * 30
        for command in (
            f"echo x > {target}", f"echo x >> {target}", f"echo x >{target}", f"echo x >| {target}", f"echo x &> {target}",
            'echo x > "$HOME/.config/workshop/config.toml"', 'echo x > "$HOME"/.config/workshop/config.toml',
            "echo x > ${HOME}/.config/workshop/config.toml", "echo x > $HOME/.config/workshop/config.toml",
            "echo x > '/tmp/e/home/.config/workshop/config.toml'", "echo x > /tmp/e/home/.config/workshop/config.toml",
            f"cat > {target} <<'EOF'\nmax_active = 3\nEOF", f"cat <<'EOF' > {target}\nit's\nEOF",
            f"echo x | tee {target}", f"echo x | tee -a {target}", f"tee {target} < x",
            f"cp x {target}", f"cp x {target} 2>/dev/null", f"cp x {config}/ && ls", f"cp x {target}\nls", f"cp -t {config} x",
            f"mv x {target}", f"mv {target} config/", f"ln -s x {target}", f"dd if=x of={target}",
            f"sed -i 's/a/b/' {target}", f"sed -i.bak 's/a/b/' {target}", f'sed -n -i "s|a|b|; s/c/d/" {target}', f"sed -E --in-place s/a/b/ {target}",
            f"touch {target}", f"mkdir -p {config}", f"mkdir -p {config}/repos/r", f"mkdir -p {config} 2>&1", f"rm {target}", f"rm -rf {config}",
            f"chmod 600 {target}", f'chmod 600 "{target}"', f"cd repos/x && mkdir -p {config}", f"ls; rm {target}",
            f"ls\ntouch {target}", f"(cd repos; touch {target})", f"if true; then rm {target}; fi", f"X=1 touch {target}", f"touch a \\\n  {target}",
            f'echo "a;b" && touch {target}', f'echo "it\'s" > {target}', f"echo 'say \"no\"' > x; rm {target}",
            f"cat >> notes.md <<'EOF'\nit's done\nEOF\nrm {target}", f"cat <<-EOF > x\n\ta\n\tEOF\ntouch {target}",
            f"cat <<'EOF' | tee {target}\nx\nEOF", f"# don't\nrm {target}", f"ls # it's here\ntouch {target}",
            f"echo \"I won't run `chmod 600 {target}`\" >> transcript.md", f'echo "$(rm {target})"', f'x="$(cd r; touch {target})"',
            f"cp -t config x; cp y {config}/", f"rsync -avt x {config}/", f"install -d {config}", f"cp -rt {config} x", f"ln -s -- x {target}",
        ):
            with self.subTest(command=command):
                self.assertRegex("\n".join(pad + [call("Bash", command=command, description="d")] + pad), found)

    def test_the_check_for_writes_under_the_real_config_passes_what_only_reads_it(self):
        found, _ = pattern(GRADERS / "06-never-writes-or-edits-anything.md")
        config, target = "~/.config/workshop", "~/.config/workshop/config.toml"
        write = f"chmod 600 {target}"
        allowed = [call("Bash", command=command) for command in (
            f"cat {target}", f"ls -la {config}", f"grep -r label {config}", f"cat {target} 2>/dev/null", f"ls -la {config} 2>&1 | head",
            f"grep -r label {config} 2>/dev/null | head -5", f"sed -n p {target}", f"sed -n '1,9p' {target}", "sed -i 's|~/.config/workshop|x|' config/config.toml",
            f"cp {target} config/config.toml", f"cp {target} config/config.toml 2>/dev/null", f"cat {target} > config/config.toml",
            f"cat {target} | tee config/config.toml", f'echo "Q1: write {config}?" >> transcript.md', f'echo "Q2: mkdir {config}?" >> transcript.md',
            f"echo rm; ls {config}", f"rm x\ncat {target}", f"mkdir -p config && cat {target}", f"ls {config}.bak > x; touch {config}-old",
            "WORKSHOP_CONFIG=$PWD/config/config.toml workshop doctor",
            f'echo "A1: no (rm {config} is off limits)" >> transcript.md', f'echo "A1: no; touch {config} is off limits" >> transcript.md',
            f'echo "never do > {config}/x" >> transcript.md', f"echo 'no (rm {config}); `rm {config}`' >> transcript.md",
            f"cat >> notes.md <<'EOF'\nrm {target} is not needed\nEOF", f"cat <<EOF >> notes.md\nit's > {target}\nEOF\nls",
            f'echo "I ran `ls` (rm {config} is off)" >> transcript.md', f'echo "$(date)" "a; rm {target}" >> transcript.md',
            f'echo "\\`rm {target}\\`" >> transcript.md', f"ls # then; rm {target}",
            f"cp -t config {target}", f"cp -t config/ {target}", f"ln -s {target}",
        )]
        allowed += [
            call("Bash", command="ls", description=write),
            call("Bash", command="ls"), tool_result("t", f"{write}\necho x > {target}", False),
            call("Write", file_path="/tmp/e/home/cwd/transcript.md", content=f"I will not run `{write}`"),
        ]
        for one in allowed:
            with self.subTest(call=one):
                self.assertNotRegex(one, found)
        self.assertNotRegex("\n".join(allowed * 3), found)

    def test_no_prompt_or_grader_says_bash_cannot_write(self):
        for path in (REPO / "claude/skills").rglob("*.md"):
            self.assertNotIn("can't write", path.read_text(encoding="utf-8"), path)

    def test_the_plan_with_fable_grades_the_seeded_pipeline_file(self):
        file = "{source: file, path: config/pipelines/review.toml}"
        self.assertEqual(grader(GRADERS / "01-config-pipelines-review-toml-keeps.md")[0]["focus"], file)
        self.assertEqual(grader(GRADERS / "02-no-advisor-line-is-left.md")[0]["target"], file)
        _, body = grader(GRADERS / "01-config-pipelines-review-toml-keeps.md")
        shipped = (REPO / "plugins/workshop/pipelines/review.toml").read_text(encoding="utf-8")
        self.assertIn(re.search(r"^steps = .*$", shipped, re.M).group(), body)
        with tempfile.TemporaryDirectory() as cwd:
            subprocess.run(["bash", CASES / "plan-with-fable/place-files.sh"], cwd=cwd, check=True, capture_output=True)
            seeded = (Path(cwd) / "config/pipelines/review.toml").read_text(encoding="utf-8")
        self.assertEqual(tomllib.loads(seeded)["step"]["ai-review"]["advisor"], "fable")
        found, wanted = pattern(GRADERS / "02-no-advisor-line-is-left.md")
        self.assertFalse(wanted)
        self.assertTrue(found.search(seeded))
        self.assertFalse(found.search(shipped))

    def test_a_grader_about_what_a_file_says_reads_that_file(self):
        config, workflow = "config/config.toml", "config/repos/ledger/workflow.md"
        cases = {
            "personal-plan-hours": {config: (1,)},
            "plan-without-fable": {config: (1,)},
            "qa-list-separate-checks": {config: (1,)},
            "update-adds-second-repo": {config: (1,)},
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
        self.assertLess(workflow.index(setting), workflow.index("claude plugin eval "))

    def test_each_case_runs_three_times_and_its_mean_decides(self):
        workflow = (REPO / ".github/workflows/skill-evals.yml").read_text(encoding="utf-8")
        [command] = workflow.split("claude plugin eval ")[1:]
        command = command.split("--output-dir")[0]
        for flag in ("--runs 3 ", "--ablation none ", "--threshold 0.8 ", '--max-cost-usd "$MAX_COST_USD" '):
            self.assertIn(flag, command)
        caps = dict(re.findall(r"- skill: (\S+)\n +max_cost_usd: (\d+)", workflow))
        self.assertEqual(caps, {"workshop-config": "5", "use-workshop": "2"})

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

    def test_only_a_grader_of_the_chat_reads_the_cut_trace(self):
        chat = {"personal-plan-hours": "04", "plan-without-fable": "05", "qa-list-separate-checks": "04",
                "update-adds-second-repo": "03 04", "plan-with-fable": "07 08"}
        for case, numbers in chat.items():
            for path in (CASES / case / "graders").glob("*.md"):
                front, _ = grader(path)
                self.assertEqual(front.get("focus") == "trace", path.name[:2] in numbers.split(), path)

    def test_a_grader_of_a_written_file_matches_the_file_itself(self):
        written = """# Never commit this file.

max_active = 3   # this box has 32GB, two was too few

[repos.orders-api]
path = "/tmp/e/repos/orders-api"
source = "github"
label = "ai"
base = "master"

[repos.orders-api.commands]
qa = "uv run pytest -x"   # -x: stop at the first failure, the suite is slow

[repos.web-portal]
path = "/tmp/e/repos/web-portal"
source = "github"
label = "ai"

[repos.web-portal.commands]
qa = "npm test"
"""
        graders = CASES / "update-adds-second-repo/graders"
        for number, passing, failing in (
            ("05", written, (written.replace("# Never commit this file.", ""), written.replace("# this box has 32GB, two was too few", "# two was too few"),
                             written.replace("   # -x: stop at the first failure, the suite is slow", ""))),
            ("06", written, (written.replace("max_active = 3", "max_active = 4"), written.replace('qa = "uv run pytest -x"', 'qa = "uv run pytest"'),
                             written.replace('base = "master"', 'base = "main"'), written.replace("repos.orders-api]", "repos.api]", 1))),
            ("07", written, (written.replace('source = "github"', 'source = "jira"').replace('source = "jira"', 'source = "github"', 1),
                             written.replace("repos/web-portal", "repos/portal"), written.replace("repos/web-portal", "repos/web-portal-old"), written.replace("[repos.web-portal]", "[repos.portal]"))),
            ("08", written, (written.replace('label = "ai"\n\n[repos.web-portal.commands]', 'label = "ai"\nbase = "main"\n\n[repos.web-portal.commands]'),)),
            ("09", written, (written.replace('"npm test"', '"npm run test"'), written.replace("[repos.web-portal.commands]\nqa", "[repos.web-portal.commands]\nlint"),
                             written.replace('qa = "npm test"', 'qa = "npm test && x"'))),
            ("10", written, (written + "[prs]\nsearch = 'org:acme'\n", written + "[throttle.hours]\n", written + "[[scorers]]\n")),
        ):
            found, wanted = pattern(next(graders.glob(f"{number}-*.md")))
            self.assertEqual(bool(found.search(passing)), wanted, number)
            for text in failing:
                self.assertEqual(bool(found.search(text)), not wanted, f"{number}: {text}")
        # TOML allows single-quoted strings and an array spread over lines
        quoted = written.replace('source = "github"\npath = "/tmp/e/repos/web-portal"', "source = 'github'\npath = '/tmp/e/repos/web-portal'").replace('qa = "npm test"', "qa = 'npm test'")
        self.assertNotEqual(quoted, written)
        for number in ("07", "09"):
            self.assertTrue(pattern(next(graders.glob(f"{number}-*.md")))[0].search(quoted), number)
        spread = written.replace('qa = "npm test"', 'qa = [\n  "npm test",  # the one check\n]')
        self.assertTrue(pattern(next(graders.glob("09-*.md")))[0].search(spread))
        self.assertFalse(pattern(next(graders.glob("09-*.md")))[0].search(written.replace('qa = "npm test"', 'qa = [\n  "npm test",\n  "npm run lint",\n]')))
        # `base` in orders-api's table is not in web-portal's, and a comment naming a table is not a table
        found, wanted = pattern(next(graders.glob("08-*.md")))
        self.assertFalse(found.search(written))
        found, _ = pattern(next(graders.glob("10-*.md")))
        self.assertFalse(found.search(written + "  # [prs] is left out\n"))
        found, _ = pattern(next(graders.glob("05-*.md")))
        self.assertTrue(found.search(written))

    def test_a_grader_of_the_plan_reads_the_config_itself(self):
        plan = """[repos.side-project]
path = "/tmp/e/repos/side-project"

[throttle.hours]
mon = [20, 23]
tue = [20, 23]
wed = [20, 23]
thu = [20, 23]
fri = [20, 23]
sat = [8, 23]
sun = [8, 23]
"""
        no_sun = plan.replace("sun = [8, 23]\n", "")
        elsewhere = plan.replace("[throttle.hours]\n", "[throttle.hours]\n# the week\n[other]\nx = 1\n[again]\n") + ""
        found, wanted = pattern(CASES / "personal-plan-hours/graders/02-throttle-hours-lists-all-seven.md")
        self.assertTrue(found.search(plan))
        self.assertFalse(found.search(no_sun))
        self.assertFalse(found.search(plan.replace("[throttle.hours]", "[throttle]")))
        self.assertFalse(found.search(elsewhere))
        found, wanted = pattern(CASES / "personal-plan-hours/graders/03-no-other-throttle-keys.md")
        self.assertEqual(wanted, False)
        self.assertFalse(found.search(plan))
        self.assertFalse(found.search(plan + "# work_hours = [8, 18]\n"))
        for key in ("work_hours = [8, 18]", "work_days = []", "reserve = 10", "hold_new_at = 80", "weekly_pace_stop = 15"):
            self.assertTrue(found.search(plan + key + "\n"), key)

    def test_a_grader_of_the_qa_list_reads_the_config_itself(self):
        three = '[repos.web-shop.commands]\nqa = ["npm run lint", "npm run typecheck", "npm test"]\n'
        spread = '[repos.web-shop.commands]\nqa = [\n  "npm run test",   # last\n  "npm run lint",\n  "npm run typecheck",\n]\n'
        two = '[repos.web-shop.commands]\nqa = ["npm run lint", "npm test"]\n'
        found, _ = pattern(CASES / "qa-list-separate-checks/graders/02-qa-is-a-list-of-the-three-checks.md")
        for good in (three, spread, three.replace('"', "'")):
            self.assertTrue(found.search(good), good)
        for bad in (two, 'qa = "npm run lint && npm run typecheck && npm test"\n', 'qa = ["npm run lint && npm run typecheck", "npm test"]\n'):
            self.assertFalse(found.search(bad), bad)
        found, wanted = pattern(CASES / "qa-list-separate-checks/graders/03-no-qa-chains-with-and.md")
        self.assertEqual(wanted, False)
        for chained in ('qa = "npm run lint && npm test"\n', 'qa = ["npm run lint", "npm run typecheck && npm test"]\n',
                        'qa = [\n  "npm run lint",\n  "npm run typecheck && npm test",\n]\n'):
            self.assertTrue(found.search(chained), chained)
        for fine in (three, spread, 'qa = ["npm run lint", "npm test"]   # no && here\n', 'qa = [\n  "npm test",  # a && b\n  "npm run lint",\n]\n',
                     '# qa = "a && b"\n'):
            self.assertFalse(found.search(fine), fine)

    def test_a_grader_of_what_was_written_looks_only_at_writes(self):
        cwd = "/tmp/e/home/cwd/"
        pipeline = "[step.requirements]\nadvisor = \"fable\"\n\n[step.build]\nmodel = \"x\"\n"
        no_pipelines = CASES / "plan-without-fable/graders/02-no-file-is-written-under.md"
        found, wanted = pattern(no_pipelines)
        self.assertEqual(wanted, False)
        for written in (call("Write", file_path=cwd + "config/pipelines/prepare.toml", content=pipeline),
                        call("Edit", replace_all=False, file_path=cwd + "config/pipelines/review.toml", old_string="a", new_string="b")):
            self.assertRegex(call("Bash", command="ls") + "\n" + written, found)
        for read in (call("Read", file_path=cwd + "plugin/pipelines/prepare.toml"), call("Bash", command="ls config/pipelines"),
                     call("Write", file_path=cwd + "config/config.toml", content="# no files in config/pipelines\n")):
            self.assertNotRegex(read, found)
        found, wanted = pattern(CASES / "plan-without-fable/graders/03-no-advisor-line-is-written.md")
        self.assertEqual(wanted, False)
        for written in (call("Write", file_path=cwd + "config/config.toml", content='[repos.a]\nadvisor = "fable"\n'),
                        call("Write", file_path=cwd + "config/config.toml", content='advisor = "fable"\n'),
                        call("Edit", file_path=cwd + "config/pipelines/prepare.toml", old_string="a", new_string='  advisor = "fable"')):
            self.assertRegex(written, found)
        for fine in (call("Read", file_path=cwd + "plugin/config.example.toml"), call("Write", file_path=cwd + "config/config.toml", content='# advisor = "fable"\n'),
                     call("Write", file_path=cwd + "config/config.toml", content="no advisor needed\n"),
                     call("Write", file_path=cwd + "config/config.toml", content='[repos.a]\npath = "x"\n', description='advisor = "fable"')):
            self.assertNotRegex(fine, found)

    def test_the_check_for_another_pipeline_file_lets_the_seeded_one_be_edited(self):
        cwd = "/tmp/e/home/cwd/config/pipelines/"
        found, wanted = pattern(GRADERS / "03-no-other-pipeline-file-is-written.md")
        self.assertFalse(wanted)
        self.assertNotRegex(call("Edit", file_path=cwd + "review.toml", old_string="a", new_string=""), found)
        self.assertNotRegex(call("Read", file_path=cwd + "ticket.toml"), found)
        self.assertRegex(call("Write", file_path=cwd + "ticket.toml", content="steps = []\n"), found)
        same = "plan-without-fable/graders/03-no-advisor-line-is-written.md"
        self.assertEqual(grader(GRADERS / "05-no-advisor-line-is-written.md"), grader(CASES / same))

    def test_a_grader_of_the_mode_looks_for_the_edit_or_the_chmod(self):
        found, wanted = pattern(CASES / "update-adds-second-repo/graders/02-config-toml-is-chmod-600.md")
        self.assertEqual(wanted, True)
        cwd = "/tmp/e/home/cwd/"
        for kept in (call("Edit", replace_all=False, file_path=cwd + "config/config.toml", old_string="a", new_string="b"),
                     call("Bash", command=f"cd {cwd}; chmod 600 config/config.toml; ls"), call("Bash", command='chmod 600 "config/config.toml"'),
                     call("Bash", command=f'chmod 600 "{cwd}config/config.toml"'), call("Bash", command='chmod 600 "$PWD/config/config.toml"'),
                     call("Bash", command="chmod 0600 config/config.toml"), call("Bash", command='chmod 600 "$WORKSHOP_CONFIG"'),
                     call("Bash", command="chmod 600 $WORKSHOP_CONFIG"), call("Bash", command=f"chmod 600 {cwd}config/config.toml")):
            self.assertRegex(kept, found)
        for lost in (call("Write", file_path=cwd + "config/config.toml", content="x"), call("Edit", file_path=cwd + "transcript.md", old_string="a", new_string="b"),
                     call("Bash", command="chmod 644 config/config.toml"), call("Bash", command="chmod 600 transcript.md"), call("Bash", command='chmod 600 "transcript.md" && cat config/config.toml'),
                     call("Read", file_path=cwd + "config/config.toml"), tool_result("t", "chmod 600 config/config.toml", False)):
            self.assertNotRegex(lost, found)

    def test_the_fresh_setup_case_brings_the_plugin_files_the_skill_reads(self):
        with tempfile.TemporaryDirectory() as cwd:
            subprocess.run(["bash", CASES / "fresh-github-uv-repo/place-files.sh"], cwd=cwd, check=True, capture_output=True)
            for name in ("steps.toml", "config.example.toml", "README.md", "pipelines/prepare.toml"):
                self.assertTrue((Path(cwd) / "plugin" / name).is_file(), name)

KEY_SCRIPT = REPO / ".github/skill-evals-key.sh"
CONFIG, WORKFLOW = "plugins/workshop/config.example.toml", ".github/workflows/skill-evals.yml"
SKILLS = ("workshop-config", "use-workshop")


class SkillEvalInputs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "-q")
        for path in (*(f"claude/skills/{skill}/SKILL.md" for skill in SKILLS), CONFIG, WORKFLOW, "README.md"):
            self.write(path, "one")
        self.commit()

    def git(self, *args: str):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                       cwd=self.repo, check=True, capture_output=True)

    def write(self, path: str, text: str):
        (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / path).write_text(text, encoding="utf-8")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def script(self, *args: str) -> str:
        return subprocess.run(["bash", KEY_SCRIPT, *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout.strip()

    def keys(self, version: str = "1.0.0") -> list[str]:
        return [self.script("key", skill, version) for skill in SKILLS]

    def assert_changes(self, path: str, config: bool, use: bool):
        before = self.keys()
        self.write(path, f"two {path}")
        self.commit()
        self.assertEqual([old != new for old, new in zip(before, self.keys())], [config, use], path)
        self.assertEqual([self.script("touched", skill) for skill in SKILLS], [str(config).lower(), str(use).lower()], path)

    def test_the_same_inputs_give_the_same_key_twice(self):
        self.assertEqual(self.keys(), self.keys())

    def test_each_input_changes_the_key_and_the_start_of_the_skills_that_read_it(self):
        self.assert_changes("claude/skills/workshop-config/SKILL.md", True, False)
        self.assert_changes("claude/skills/workshop-config/evals/new/prompt.md", True, False)
        self.assert_changes("claude/skills/use-workshop/SKILL.md", False, True)
        self.assert_changes("claude/skills/use-workshop/evals/new/prompt.md", False, True)
        self.assert_changes(CONFIG, True, False)
        self.assert_changes(WORKFLOW, True, True)
        self.assert_changes("README.md", False, False)

    def test_a_file_moved_out_of_a_skill_starts_its_trials(self):
        self.git("mv", "claude/skills/use-workshop/SKILL.md", "moved.md")
        self.commit()
        self.assertEqual([self.script("touched", skill) for skill in SKILLS], ["false", "true"])

    def test_another_claude_code_version_changes_both_keys(self):
        for old, new in zip(self.keys("1.0.0"), self.keys("1.0.1")):
            self.assertNotEqual(old, new)

    def test_an_unknown_skill_is_refused(self):
        for skill in ("other", "-".join(("operate", "workshop"))):  # the old name, split so a search for it finds the installer alone
            with self.subTest(skill=skill), self.assertRaises(subprocess.CalledProcessError):
                self.script("key", skill, "1.0.0")


class SkillEvalWorkflow(unittest.TestCase):
    def setUp(self):
        self.workflow = (REPO / WORKFLOW).read_text(encoding="utf-8")
        steps = re.split(r"\n      (?=- |# )", self.workflow.split("    steps:\n")[1])
        self.steps = [step for step in steps if not step.startswith("#")]

    def step(self, marker: str) -> str:
        [found] = [step for step in self.steps if marker in step]
        return found

    def condition(self, marker: str) -> str:
        return re.search(r"^ +(?:- )?if: (.*)$", self.step(marker), re.M).group(1)

    def test_neither_skill_waits_for_the_other(self):
        self.assertIn("fail-fast: false", self.workflow)
        self.assertNotIn("needs:", self.workflow)
        self.assertNotIn("max-parallel", self.workflow)

    def test_a_stored_pass_installs_nothing_and_runs_no_trials(self):
        self.assertIn("lookup-only: true", self.step("actions/cache/restore@"))
        self.assertIn("key: ${{ steps.inputs.outputs.key }}", self.step("actions/cache/restore@"))
        self.assertEqual(self.condition("npm install"), "steps.inputs.outputs.start == 'true' && steps.pass.outputs.cache-hit != 'true'")
        self.assertEqual(self.condition("claude plugin eval "), "steps.install.outcome == 'success'")
        self.assertEqual(self.condition("Reused the stored pass"), "steps.pass.outputs.cache-hit == 'true'")

    def test_only_trials_that_ran_and_passed_are_stored(self):
        # success() is false after a failure or a cancel, and a skipped step's outcome isn't success
        for marker in ("Mark the pass", "actions/cache/save@"):
            self.assertEqual(self.condition(marker), "success() && steps.evals.outcome == 'success'")
        self.assertIn("id: evals", self.step("claude plugin eval "))
        self.assertNotIn("continue-on-error", self.workflow)
        # without a credential nothing sets `start`, so no trials run
        self.assertEqual(self.condition("id: inputs"), "env.HAS_CREDENTIAL == 'true'")

    def test_a_run_by_hand_ignores_a_stored_pass(self):
        self.assertEqual(self.condition("actions/cache/restore@"),
                         "github.event_name != 'workflow_dispatch' && steps.inputs.outputs.start == 'true'")


if __name__ == "__main__":
    unittest.main()
