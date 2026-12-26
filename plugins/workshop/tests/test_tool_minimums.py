"""Acceptance tests for the oldest herdr, wt, hunk and gh that workshop takes, checked by install.sh and workshop doctor."""

import isolation  # noqa: F401
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import doctor  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ("herdr", "wt", "hunk", "gh")
NAMED = {"herdr": r"\bherdr\b", "wt": r"\bwt\b|worktrunk", "hunk": r"\bhunk\b", "gh": r"\bgh\b"}
PARTS = {"herdr": {"HERDR"}, "wt": {"WT", "WORKTRUNK"}, "hunk": {"HUNK"}, "gh": {"GH", "GITHUB"}}
VERSION = r"v?(\d+(?:\.\d+)+)"
SAID_MISSING = re.compile(r"missing|not found|not installed|not on path|isn't installed|is not|absent|none", re.I)
HIGH, LOW = "999.0.0", "0.0.1"


def version_line(tool, version):
    """What the tool prints for its version, in the shape the plan gives for each."""
    return {
        "herdr": f"herdr {version}",
        "wt": f"wt v{version}",
        "hunk": version,
        "gh": f"gh version {version} (2026-12-16)\nhttps://github.com/cli/cli/releases/tag/v{version}",
    }[tool]


def minimums(text):
    """Each tool's minimum in a pins file, with the index of its line."""
    found = {}
    for index, line in enumerate(text.splitlines()):
        if line.lstrip().startswith("#"):
            continue
        assigned = re.match(r"\s*(?:export\s+)?([A-Za-z0-9_]+)=[\"']?" + VERSION + r"[\"']?\s*(?:#.*)?$", line)
        if assigned:
            words = set(assigned.group(1).upper().split("_"))
            for tool in TOOLS:
                if words & PARTS[tool] and tool not in found:
                    found[tool] = (index, assigned.group(2))
            continue
        for tool in TOOLS:
            named = re.search(rf"(?:{NAMED[tool]})\W{{1,3}}{VERSION}", line, re.I)
            if named and tool not in found:
                found[tool] = (index, named.group(1))
    return found


def pinned(root=ROOT):
    return {tool: version for tool, (_, version) in minimums((root / "pins").read_text()).items()}


def set_minimum(root, tool, version):
    path = root / "pins"
    lines = path.read_text().splitlines()
    index, old = minimums(path.read_text())[tool]
    lines[index] = lines[index].replace(old, version, 1)
    path.write_text("\n".join(lines) + "\n")


def real_home():
    return pwd.getpwuid(os.getuid()).pw_dir.rstrip("/") + "/"


def shadow_path(folder):
    """A folder of links to every command on PATH but the four tools and systemctl, so a tool can be missing."""
    folder.mkdir(parents=True, exist_ok=True)
    skip = {*TOOLS, "systemctl", "mise"}
    for entry in isolation.REAL_ENV.get("PATH", os.defpath).split(":"):
        if not entry or (entry + "/").startswith(real_home()) or not os.path.isdir(entry):
            continue
        for name in os.listdir(entry):
            target = os.path.join(entry, name)
            if name in skip or (folder / name).exists() or not (os.path.isfile(target) and os.access(target, os.X_OK)):
                continue
            (folder / name).symlink_to(target)
    return folder


HERDR = r"""#!/bin/sh
case "$1" in --version|-V|-v|version) printf '%s\n' '@@VERSION@@'; exit 0 ;; esac
case "$1 ${2:-}" in
  "--skill ") printf -- '---\nname: herdr\n---\nstub skill\n' ;;
  "config check") : ;;
  "integration status")
    if [ -f "$HOME/.claude-integration" ]; then echo "claude: current (v11) (x)"; else echo "claude: not installed (x)"; fi
    echo "codex: not installed (x)" ;;
  "integration install") touch "$HOME/.claude-integration" ;;
  "integration uninstall") rm -f "$HOME/.claude-integration" ;;
  "plugin list") cat "$HOME/.plugin" 2>/dev/null || echo "No plugins installed." ;;
  "plugin install")
    echo "- enabled [github:$3@$5]" >>"$HOME/.plugin"
    case "$3" in */herdr-annotate)
      d="$HOME/.config/herdr/plugins/github-installations/annotate-1/2-0/checkout/bin"; mkdir -p "$d"; touch "$d/plannotator-tui.exe" ;;
    esac ;;
  "plugin uninstall") rm -f "$HOME/.plugin" ;;
  "plugin link") echo "- workshop (Workshop) enabled [local:$(cd "$3" && pwd -P)]" >>"$HOME/.plugin" ;;
esac
"""

HUNK = r"""#!/bin/sh
case "$1" in --version|-V|-v|version) printf '%s\n' '@@VERSION@@'; exit 0 ;; esac
[ "$1 $2 $3" = "skill path hunk-review" ] && echo "$HOME/../hunk-skill.md"
exit 0
"""

PLAIN = r"""#!/bin/sh
case "$1" in --version|-V|-v|version) printf '%s\n' '@@VERSION@@'; exit 0 ;; esac
exit 0
"""


class Bench(unittest.TestCase):
    """A throwaway HOME, stub tools and a PATH that holds nothing else of the four."""

    @classmethod
    def setUpClass(cls):
        cls.shadow = shadow_path(Path(tempfile.mkdtemp()) / "shadow")
        cls.minimum = pinned()
        missing = [tool for tool in TOOLS if tool not in cls.minimum]
        if missing:
            raise AssertionError(f"pins holds no minimum for {', '.join(missing)}")

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.home = self.base / "home"
        self.home.mkdir()
        (self.base / "hunk-skill.md").write_text("stub hunk skill\n")
        self.stubs = self.base / "stubs"
        self.stubs.mkdir()
        systemctl = self.base / "sys" / "systemctl"
        systemctl.parent.mkdir()
        systemctl.write_text("#!/bin/sh\nexit 0\n")
        systemctl.chmod(0o755)

    def stub(self, outputs, stubs=None):
        """One stub per tool given, printing its version output with no command from PATH. A tool left out is missing."""
        stubs = stubs or self.stubs
        for tool in TOOLS:
            (stubs / tool).unlink(missing_ok=True)
        for tool, output in outputs.items():
            body = {"herdr": HERDR, "hunk": HUNK}.get(tool, PLAIN).replace("@@VERSION@@", output)
            (stubs / tool).write_text(body)
            (stubs / tool).chmod(0o755)

    def all_at(self, version_of, **outputs):
        """Every tool at the version this gives it, then any output given by name in its place."""
        return {**{tool: version_line(tool, version_of(tool)) for tool in TOOLS}, **outputs}

    def env(self):
        return {
            "PATH": f"{self.stubs}:{self.base / 'sys'}:{self.shadow}",
            "HOME": str(self.home),
            "TMPDIR": str(self.base),
            "LANG": "C.UTF-8",
            "GIT_CONFIG_NOSYSTEM": "1",
        }

    def install(self, *args, root=ROOT):
        done = subprocess.run([str(root / "install.sh"), *args], env=self.env(), capture_output=True, text=True, timeout=300)
        return done.returncode, re.sub(r"\x1b\[[0-9;]*m", "", done.stdout + done.stderr)

    def home_files(self):
        return sorted(str(path.relative_to(self.home)) for path in self.home.rglob("*"))

    def assert_refused(self, code, said, tool, found):
        self.assertNotEqual(code, 0, said)
        self.assertEqual(self.home_files(), [], f"install.sh wrote to HOME before it stopped:\n{said}")
        self.assertRegex(said, re.compile(NAMED[tool], re.I))
        self.assertIn(found, said)
        self.assertIn(self.minimum[tool], said)
        self.assertRegex(said, r"https?://\S+")

    def doctor_results(self, path=None):
        with mock.patch.dict(os.environ, {"PATH": f"{path or self.stubs}:{self.shadow}"}):
            return doctor._tools()

    def result_for(self, results, tool):
        mine = [r for r in results if re.search(NAMED[tool], r.name, re.I)]
        self.assertTrue(mine, f"workshop doctor gave {tool} no line: {[r.name for r in results]}")
        return mine[0]

    @staticmethod
    def text(result):
        return " ".join((result.name, result.detail, result.note))


class PinsHoldMinimums(Bench):
    """Done line 1."""

    def test_pins_names_a_minimum_for_each_tool(self):
        self.assertEqual(sorted(pinned()), sorted(TOOLS))

    def test_pins_is_still_valid_bash_and_sources_silently(self):
        self.assertEqual(subprocess.run(["bash", "-n", str(ROOT / "pins")]).returncode, 0)
        done = subprocess.run(["bash", "-c", 'set -eu; source "$1"', "_", str(ROOT / "pins")], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_bump_plugins_moves_every_plugin_and_keeps_the_minimums(self):
        copy = self.base / "pins"
        shutil.copy(ROOT / "pins", copy)
        before = copy.read_text()
        self.stubs.joinpath("gh").write_text("#!/bin/sh\necho " + "f" * 40 + "\n")
        self.stubs.joinpath("gh").chmod(0o755)
        done = subprocess.run([str(ROOT / ".github" / "bump-plugins.sh"), str(copy)], env=self.env(), capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        after = copy.read_text()
        commits = [line for line in after.splitlines() if re.match(r"[A-Z_]+_PLUGIN_COMMIT=", line)]
        self.assertTrue(commits)
        self.assertTrue(all(line.endswith("=" + "f" * 40) for line in commits), after)
        self.assertEqual(minimums(after), minimums(before))
        self.assertEqual(len(after.splitlines()), len(before.splitlines()))

    def test_the_bats_file_for_bump_plugins_passes(self):
        if not shutil.which("bats"):
            self.skipTest("bats is not installed")
        done = subprocess.run(["bats", "tests/bump-plugins.bats"], cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class InstallGoesOnAtTheMinimum(Bench):
    """Done line 2."""

    def test_every_tool_at_its_minimum_installs_as_today(self):
        self.stub(self.all_at(lambda tool: self.minimum[tool]))
        code, said = self.install()
        self.assertEqual(code, 0, said)
        self.assertTrue(os.access(self.home / ".config/worktrunk/hooks/worktree-setup", os.X_OK))
        self.assertIn("stub skill", (self.home / ".claude/skills/herdr/SKILL.md").read_text())
        self.assertIn("stub hunk skill", (self.home / ".claude/skills/hunk-review/SKILL.md").read_text())
        self.assertTrue((self.home / ".local/bin/workshop").is_symlink())
        code, said = self.install("--check")
        self.assertEqual(code, 0, said)

    def test_every_tool_above_its_minimum_installs(self):
        self.stub(self.all_at(lambda tool: HIGH))
        code, said = self.install()
        self.assertEqual(code, 0, said)

    def test_the_same_bench_with_one_tool_far_too_old_is_refused(self):
        self.stub(self.all_at(lambda tool: self.minimum[tool], herdr=version_line("herdr", LOW)))
        code, said = self.install()
        self.assertNotEqual(code, 0, said)


class InstallStopsOnAnOldTool(Bench):
    """Done line 3."""

    def test_each_old_tool_stops_the_install_before_it_writes(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.stub(self.all_at(lambda t: HIGH, **{tool: version_line(tool, LOW)}))
                code, said = self.install()
                self.assert_refused(code, said, tool, LOW)


class CheckFailsOnAnOldTool(Bench):
    """Done line 4."""

    def test_check_passes_then_fails_on_each_old_tool(self):
        self.stub(self.all_at(lambda t: HIGH))
        code, said = self.install()
        self.assertEqual(code, 0, said)
        code, said = self.install("--check")
        self.assertEqual(code, 0, said)
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.stub(self.all_at(lambda t: HIGH, **{tool: version_line(tool, LOW)}))
                code, said = self.install("--check")
                self.assertNotEqual(code, 0, said)
                self.assertRegex(said, re.compile(NAMED[tool], re.I))
                self.assertIn(LOW, said)
                self.assertIn(self.minimum[tool], said)
                self.assertRegex(said, r"https?://\S+")


class CheckListsEachTool(Bench):
    """Done line 5."""

    def test_check_lists_path_version_and_minimum(self):
        self.stub(self.all_at(lambda t: HIGH))
        self.assertEqual(self.install()[0], 0)
        code, said = self.install("--check")
        self.assertEqual(code, 0, said)
        for tool in TOOLS:
            with self.subTest(tool=tool):
                lines = [line for line in said.splitlines() if str(self.stubs / tool) in line and HIGH in line and self.minimum[tool] in line]
                self.assertTrue(lines, f"no line of --check holds {self.stubs / tool}, {HIGH} and {self.minimum[tool]}:\n{said}")

    def test_a_missing_tool_is_named_and_does_not_fail(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                shutil.rmtree(self.home)
                self.home.mkdir()
                self.stub({t: version_line(t, HIGH) for t in TOOLS if t != tool})
                code, said = self.install()
                self.assertEqual(code, 0, said)
                code, said = self.install("--check")
                self.assertEqual(code, 0, said)
                lines = [line for line in said.splitlines() if re.search(NAMED[tool], line, re.I) and SAID_MISSING.search(line)]
                self.assertTrue(lines, f"--check doesn't say {tool} is missing:\n{said}")


class UnreadVersionWarns(Bench):
    """Done line 6. A line with no number in it can't be read."""

    ODD = "build-unknown-xyz"

    def odd(self, tool):
        return f"{tool} {self.ODD}"

    def test_install_and_check_warn_show_the_line_and_go_on(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                shutil.rmtree(self.home)
                self.home.mkdir()
                self.stub(self.all_at(lambda t: HIGH, **{tool: self.odd(tool)}))
                code, said = self.install()
                self.assertEqual(code, 0, said)
                self.assertIn(self.ODD, said)
                self.assertTrue((self.home / ".local/bin/workshop").is_symlink(), said)
                code, said = self.install("--check")
                self.assertEqual(code, 0, said)
                self.assertIn(self.ODD, said)

    def test_doctor_passes_and_shows_the_line(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.stub(self.all_at(lambda t: HIGH, **{tool: self.odd(tool)}))
                result = self.result_for(self.doctor_results(), tool)
                self.assertTrue(result.ok, self.text(result))
                self.assertIn(self.ODD, self.text(result))

    def test_an_old_tool_still_stops_beside_an_unread_one(self):
        self.stub(self.all_at(lambda t: HIGH, herdr=self.odd("herdr"), gh=version_line("gh", LOW)))
        code, said = self.install()
        self.assert_refused(code, said, "gh", LOW)
        results = self.doctor_results()
        self.assertFalse(self.result_for(results, "gh").ok)
        self.assertTrue(self.result_for(results, "herdr").ok, self.text(self.result_for(results, "herdr")))


class RepoCopy(Bench):
    """A copy of the repo whose pins can change, and the doctor run against it."""

    def setUp(self):
        super().setUp()
        self.copy = self.base / "repo"
        shutil.copytree(ROOT, self.copy, symlinks=True, ignore=shutil.ignore_patterns(".git", "__pycache__", ".venv", "node_modules"))

    def set_minimums(self, **versions):
        for tool, version in versions.items():
            set_minimum(self.copy, tool, version)
        self.minimum = pinned(self.copy)

    def doctor_in_copy(self):
        script = "import json, os, sys; sys.path.insert(0, sys.argv[1]); from workshop import doctor; os.environ['PATH'] = sys.argv[2]; print(json.dumps([vars(r) for r in doctor._tools()]))"
        env = {**self.env(), "PATH": isolation.REAL_ENV.get("PATH", os.defpath)}
        done = subprocess.run([sys.executable, "-c", script, str(self.copy / "plugins" / "workshop"), f"{self.stubs}:{self.shadow}"], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return [doctor.Result(**r) for r in json.loads(done.stdout)]

    def check(self, tool, output, accepted, found):
        """Install and doctor in the copy, with one tool printing this output and the rest far above their minimums."""
        shutil.rmtree(self.home)
        self.home.mkdir()
        self.stub(self.all_at(lambda t: HIGH, **{tool: output}))
        code, said = self.install(root=self.copy)
        if accepted:
            self.assertEqual(code, 0, said)
        else:
            self.assert_refused(code, said, tool, found)
        result = self.result_for(self.doctor_in_copy(), tool)
        self.assertEqual(result.ok, accepted, self.text(result))


class ReadsEachVersionLine(RepoCopy):
    """Done line 7. The number after the tool name wins, else the first x.y.z, and x.y reads as x.y.0."""

    PLAN = {"herdr": "herdr 0.9.5", "wt": "wt v0.85.1", "hunk": "0.26.0", "gh": "gh version 2.108.0 (2026-12-16)\nhttps://github.com/cli/cli/releases/tag/v2.108.0"}
    FOUND = {"herdr": "0.9.5", "wt": "0.85.1", "hunk": "0.26.0", "gh": "2.108.0"}

    def test_install_reads_each_shape(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                shutil.rmtree(self.home)
                self.home.mkdir()
                self.stub(self.all_at(lambda t: HIGH, **{tool: version_line(tool, "123.45.6")}))
                code, said = self.install()
                self.assertEqual(code, 0, said)
                code, said = self.install("--check")
                self.assertEqual(code, 0, said)
                self.assertIn("123.45.6", said)

    def test_install_reads_the_lines_the_plan_gives(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.stub(self.all_at(lambda t: HIGH, **{tool: self.PLAN[tool]}))
                code, said = self.install("--check")
                self.assertIn(self.FOUND[tool], said)

    def test_doctor_reads_each_shape(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.stub(self.all_at(lambda t: HIGH, **{tool: version_line(tool, "123.45.6")}))
                result = self.result_for(self.doctor_results(), tool)
                self.assertTrue(result.ok, self.text(result))
                self.assertIn("123.45.6", self.text(result))
                self.stub(self.all_at(lambda t: HIGH, **{tool: self.PLAN[tool]}))
                self.assertIn(self.FOUND[tool], self.text(self.result_for(self.doctor_results(), tool)))

    NAMED_TOOLS = ("herdr", "wt", "gh")
    NOISE = "warning: cache {} is stale"

    def test_the_number_after_the_tool_name_beats_an_earlier_number(self):
        for tool in self.NAMED_TOOLS:
            with self.subTest(tool=tool, wins="named"):
                self.check(tool, self.NOISE.format(LOW) + "\n" + version_line(tool, HIGH), True, HIGH)
            with self.subTest(tool=tool, wins="named, low"):
                self.check(tool, self.NOISE.format(HIGH) + "\n" + version_line(tool, LOW), False, LOW)

    def test_with_no_tool_name_the_first_number_counts(self):
        for tool in TOOLS:
            with self.subTest(tool=tool, version="high"):
                self.check(tool, f"{HIGH} (stable)\nbuilt with lib 0.0.1", True, HIGH)
            with self.subTest(tool=tool, version="low"):
                self.check(tool, f"{LOW} (stable)\nbuilt with lib 999.0.0", False, LOW)

    def test_two_parts_read_as_a_third_part_of_zero(self):
        self.set_minimums(herdr="1.2.0")
        self.check("herdr", "herdr 1.1", False, "1.1")
        self.check("herdr", "herdr 1.2", True, "1.2")
        self.check("herdr", "herdr 1.10", True, "1.10")
        self.check("hunk", "0.0", False, "0.0")


class ComparesByNumber(RepoCopy):
    """Done line 8. A copy of the repo has its pins set to the plan's minimums for herdr and gh."""

    def setUp(self):
        super().setUp()
        self.set_minimums(herdr="0.9.5", gh="2.48.0")

    def test_herdr_0_10_0_beats_0_9_5(self):
        self.check("herdr", version_line("herdr", "0.10.0"), True, "0.10.0")
        self.check("herdr", version_line("herdr", "0.9.4"), False, "0.9.4")

    def test_gh_2_108_0_beats_2_48_0(self):
        self.check("gh", version_line("gh", "2.108.0"), True, "2.108.0")
        self.check("gh", version_line("gh", "2.9.0"), False, "2.9.0")


class DoctorShowsEachTool(Bench):
    """Done line 9."""

    def test_each_tool_has_a_line_with_path_version_and_minimum(self):
        self.stub(self.all_at(lambda t: HIGH))
        results = self.doctor_results()
        for tool in TOOLS:
            with self.subTest(tool=tool):
                result = self.result_for(results, tool)
                self.assertTrue(result.ok, self.text(result))
                for part in (str(self.stubs / tool), HIGH, self.minimum[tool]):
                    self.assertIn(part, self.text(result))

    def test_a_tool_below_its_minimum_fails_its_line(self):
        for tool in TOOLS:
            with self.subTest(tool=tool):
                self.stub(self.all_at(lambda t: HIGH, **{tool: version_line(tool, LOW)}))
                results = self.doctor_results()
                self.assertFalse(self.result_for(results, tool).ok)
                others = [self.result_for(results, t) for t in TOOLS if t != tool]
                self.assertTrue(all(r.ok for r in others), [self.text(r) for r in others])


class MissingTool(Bench):
    """Done line 10, with the work item's settled rule: a missing hunk warns that reviews cannot open, in doctor and install."""

    def test_doctor_names_each_missing_tool(self):
        for tool in ("herdr", "wt", "gh"):
            with self.subTest(tool=tool):
                self.stub({t: version_line(t, HIGH) for t in TOOLS if t != tool})
                result = self.result_for(self.doctor_results(), tool)
                self.assertRegex(self.text(result), SAID_MISSING)

    def test_doctor_passes_a_missing_hunk_with_a_warning_on_reviews(self):
        self.stub({t: version_line(t, HIGH) for t in TOOLS if t != "hunk"})
        result = self.result_for(self.doctor_results(), "hunk")
        self.assertTrue(result.ok, self.text(result))
        self.assertRegex(self.text(result), re.compile(r"review", re.I))

    def test_install_warns_on_a_missing_hunk_and_goes_on(self):
        self.stub({t: version_line(t, HIGH) for t in TOOLS if t != "hunk"})
        code, said = self.install()
        self.assertEqual(code, 0, said)
        warned = [line for line in said.splitlines() if re.search(r"\bhunk\b", line, re.I) and re.search(r"review", line, re.I) and re.search(r"cannot|can't|can not|won't|unable", line, re.I)]
        self.assertTrue(warned, f"the install gave no warning that reviews cannot open:\n{said}")
        code, said = self.install("--check")
        self.assertEqual(code, 0, said)


class DocsAskForTheMinimums(unittest.TestCase):
    """Done line 11, the parts a test can read. A person judges the wording."""

    def test_install_page_lists_each_tool_at_its_minimum(self):
        text = (ROOT / "docs/reference/install.md").read_text()
        tools = text.partition("\n## Tools\n")[2].partition("\n## ")[0]
        self.assertNotIn("as pinned binaries in `~/.local/bin`", tools)
        for word in ("herdr", "hunk", "gh", "PATH", "git", "jq", "Python 3.11"):
            self.assertRegex(tools, rf"\b{word}\b")
        self.assertRegex(tools, r"worktrunk|\bwt\b")
        self.assertRegex(tools, re.compile(r"minimum|oldest|or newer|or later|or above", re.I))
        rows = [line for line in tools.splitlines() if line.startswith("|")]
        for tool, version in pinned().items():
            self.assertTrue(any(re.search(NAMED[tool], row) and f"| {version} |" in row for row in rows), f"no row gives {tool} the minimum {version} from pins")

    def test_doctor_row_in_commands_names_the_version_check(self):
        row = next(line for line in (ROOT / "docs/reference/commands.md").read_text().splitlines() if line.startswith("`workshop doctor"))
        self.assertRegex(row, re.compile(r"version", re.I))


if __name__ == "__main__":
    unittest.main()
