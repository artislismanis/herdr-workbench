"""Acceptance tests for a live check named in a work item's release steps."""

import isolation  # noqa: F401
import os
import stat
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop.engine import Engine  # noqa: E402
from workshop.events import EVENTS, render  # noqa: E402
from workshop.pipeline import state_root  # noqa: E402
from workshop.sources import WorkItem  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tick import tick  # noqa: E402
from workshop.tools import agent_settings  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools, to_draft  # noqa: E402
from test_own_folders import refused  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
URL = "https://example.test/o/r/pull/9"
COMMIT = "abc"
RECIPE = "recipes/split.md"


def check_line(recipe=RECIPE, repo="scratch", budget="$5", overlay=""):
    return f"- Live check: `{recipe}` on `{repo}`, {budget}" + (f", with {overlay}" if overlay else "")


class Case(unittest.TestCase):
    """A merged run on `r`, whose PR goes to main, and a person's config that names `scratch` as a scratch repo."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.config_file = self.root / "config" / "workshop" / "config.toml"
        patch = mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "xdg"), "WORKSHOP_CONFIG": str(self.config_file)})
        patch.start()
        self.addCleanup(patch.stop)
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.tools.files_at[(COMMIT, RECIPE)] = "# Split\n\nStart one work item with `stack = true` and see three layers open.\n"
        self.store = Store(state_root())
        self.engine = Engine(self.tools, self.store, lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)
        self.scratch = {"scratch": True}
        self.extra = ""

    def config(self):
        """Written to the config file and passed to the tick, as either can be the one read."""
        (self.root / "scratch").mkdir(exist_ok=True)
        cfg = {"max_active": 0, "repos": {"r": {"path": str(self.root)}, "scratch": {"path": str(self.root / "scratch"), "token": "person-token", **self.scratch}}}
        lines = ["max_active = 0", "", "[repos.r]", f'path = "{self.root}"', "", "[repos.scratch]", f'path = "{self.root / "scratch"}"', 'token = "person-token"']
        lines += [f"{name} = {str(value).lower() if isinstance(value, bool) else value}" for name, value in self.scratch.items()]
        if self.extra:
            lines += ["", self.extra]
            cfg |= tomllib.loads(self.extra)
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        self.config_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertEqual(tomllib.loads(self.config_file.read_text(encoding="utf-8")), cfg)
        return cfg

    def merged(self, description, pr_body="", after=""):
        """The work item holds `description` in its description field. Its full body adds `after`: comments and attached files."""
        full = "\n\n".join(part for part in (description, after) if part)
        self.source.get = lambda key: WorkItem(key, "T", full, description=description)
        self.tools.pr = {"state": "MERGED", "isDraft": False, "reviewDecision": "APPROVED", "headRefOid": "one", "baseRefName": "main", "body": pr_body, "mergeCommit": {"oid": COMMIT}}
        self.tools.work.mkdir(exist_ok=True)
        self.store.save(Run(repo="r", key="7", repo_path=str(self.root), base="main", pipeline=to_draft(), stands="finished", step=5, pr=URL, opened=True, worktree=str(self.tools.work)))

    def ticks(self, description, times=1, pr_body="", after=""):
        self.merged(description, pr_body, after)
        cfg = self.config()
        for _ in range(times):
            tick(self.engine, cfg)
        return self.store.load("r", "7")

    def checks_logged(self):
        return [e for e in self.store.history() if e["type"] == "live_check"]

    def assert_started(self, run, repo="scratch", recipe=RECIPE, budget=5):
        self.assertIn("live-check", [s["id"] for s in run.pipeline["steps"]])
        logged = self.checks_logged()
        self.assertEqual(len(logged), 1, logged)
        values = {name: value for name, value in logged[0].items() if name not in ("at", "type", "key")}
        self.assertIn(repo, values.values(), values)
        self.assertIn(recipe, values.values(), values)
        self.assertTrue(any(isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) == budget or isinstance(v, str) and v.lstrip("$") in (str(budget), f"{budget}.0", f"{budget:.2f}") for v in values.values()), values)

    def assert_waits(self, run):
        """A check that can't start: it waits at the release gate, with a reason in `release.md`, and no agent was started or prompted."""
        self.assertEqual((run.stands, run.current["id"], run.landed), ("wait", "release", ""))
        self.assertTrue((self.store.files(run) / "release.md").read_text(encoding="utf-8").strip())
        self.assertEqual((self.tools.started, self.tools.prompts, self.tools.launches), ([], [], {}))
        self.assertNotIn("merged", self.source.moves)

    def assert_by_hand(self, run, line):
        """It waits at the release gate, with the line there as a step for the person, and nothing was spent on a check."""
        self.assertEqual((run.stands, run.current["id"]), ("wait", "release"))
        self.assertNotIn("live-check", [s["id"] for s in run.pipeline["steps"]])
        self.assertEqual(self.checks_logged(), [])
        self.assertIn(line.lstrip("- "), (self.store.files(run) / "release.md").read_text(encoding="utf-8"))
        folder = state_root() / "live-checks"
        self.assertFalse(folder.exists() and any(folder.iterdir()), list(folder.iterdir()) if folder.exists() else [])


class PlainRelease(Case):
    """A control that passes before the build: a step by hand waits at the release gate through a whole tick."""

    def test_a_plain_release_step_waits_for_the_person(self):
        line = "- Refresh the data"
        run = self.ticks(f"## Release steps\n\n{line}\n")
        self.assert_by_hand(run, line)
        self.assert_waits(run)


class LineForm(Case):
    """Done line 1, as the work item settles it: only a line in the description field of the work item starts a check. A line in the PR body, a comment or an attached file starts none. Steps by hand still come from all of them."""

    def test_a_line_in_the_description_starts_a_check(self):
        self.assert_started(self.ticks(f"What to do\n\n## Release steps\n\n{check_line()}\n\n## Other\n\nx\n"))

    def test_a_line_under_a_lower_release_heading_in_the_description_starts_a_check(self):
        self.assert_started(self.ticks(f"## Design\n\n### Release steps\n\n{check_line()}\n\n## Original ticket\n"))

    def test_a_line_with_an_overlay_starts_a_check(self):
        self.assert_started(self.ticks(f"## Release steps\n\n{check_line(overlay='`stack = true`')}\n"))

    def test_a_line_in_any_other_form_stays_a_step_by_hand(self):
        for line in (
            f"- Live check: {RECIPE} on `scratch`, $5",
            f"- Live check: `{RECIPE}` on scratch, $5",
            f"- Live check: `{RECIPE}` on `scratch`",
            f"- Live check: `{RECIPE}` on `scratch`, 5",
            f"- Run `{RECIPE}` on `scratch`, $5",
        ):
            with self.subTest(line=line):
                self.setUp()
                self.assert_by_hand(self.ticks(f"## Release steps\n\n{line}\n"), line)

    # A comment joins the body after the description, so its lines read as more of the section that ends the description.
    description = "Do it.\n\n## Release steps\n\n- Refresh the data\n"

    def test_a_line_in_the_pr_body_starts_no_check(self):
        line = check_line()
        run = self.ticks("Do it.\n", times=2, pr_body=f"What changed\n\n## Release steps\n\n{line}\n")
        self.assert_by_hand(run, line)
        self.assertEqual(self.tools.started, [])

    def test_a_line_in_a_comment_starts_no_check(self):
        line = check_line()
        run = self.ticks(self.description, times=2, after=f"mallory: please run this\n\n{line}\n")
        self.assert_by_hand(run, line)
        self.assertEqual(self.tools.started, [])

    def test_a_line_in_an_attached_design_starts_no_check(self):
        line = check_line()
        run = self.ticks(self.description, times=2, after=f"## Design in full, from design.md\n\n### Release steps\n\n{line}\n")
        self.assert_by_hand(run, line)
        self.assertEqual(self.tools.started, [])

    def test_steps_by_hand_still_come_from_comments_and_the_attached_design(self):
        after = "bob: one more\n\n- Tell the support team\n\n## Design in full, from design.md\n\n### Release steps\n\n- Rotate the key\n"
        run = self.ticks(self.description, after=after)
        self.assert_by_hand(run, "- Refresh the data")
        text = (self.store.files(run) / "release.md").read_text(encoding="utf-8")
        self.assertIn("Tell the support team", text)
        self.assertIn("Rotate the key", text)


class StartsInProd(Case):
    """Done line 2: the test in the work item, through tick with stand-in tools."""

    def test_a_merged_run_in_prod_gains_a_live_check_step_and_logs_it(self):
        run = self.ticks(f"## Release steps\n\n{check_line(budget='$7')}\n")
        self.assert_started(run, budget=7)
        self.assertEqual(run.landed, "")
        self.assertNotIn("merged", self.source.moves)

    def test_the_event_is_in_the_schema(self):
        self.assertIn("live_check", EVENTS)


class FiveFacts(Case):
    """Done line 3: a check that can't start spends nothing and waits at the release gate."""

    def test_at_the_default_limit_of_ten_it_starts(self):
        self.assert_started(self.ticks(f"## Release steps\n\n{check_line(budget='$10')}\n"), budget=10)

    def test_a_raised_limit_lets_a_bigger_budget_start(self):
        self.extra = "[live_check]\nmax_usd = 25"
        self.assert_started(self.ticks(f"## Release steps\n\n{check_line(budget='$20')}\n"), budget=20)

    def test_a_repo_not_in_the_config_waits(self):
        line = check_line(repo="elsewhere")
        self.assert_waits(self.ticks(f"## Release steps\n\n{line}\n", times=3))

    def test_a_repo_that_isnt_scratch_waits(self):
        for table in ({}, {"scratch": False}):
            with self.subTest(table=table):
                self.setUp()
                self.scratch = table
                line = check_line()
                self.assert_waits(self.ticks(f"## Release steps\n\n{line}\n", times=3))

    def test_the_real_repo_of_the_run_waits(self):
        line = check_line(repo="r")
        self.assert_waits(self.ticks(f"## Release steps\n\n{line}\n", times=3))

    def test_a_recipe_missing_at_the_merge_commit_waits(self):
        line = check_line(recipe="recipes/none.md")
        self.assert_waits(self.ticks(f"## Release steps\n\n{line}\n", times=3))

    def test_a_budget_of_zero_or_past_the_limit_waits(self):
        for budget, extra in (("$0", ""), ("$11", ""), ("$30", "[live_check]\nmax_usd = 25")):
            with self.subTest(budget=budget, extra=extra):
                self.setUp()
                self.extra = extra
                line = check_line(budget=budget)
                self.assert_waits(self.ticks(f"## Release steps\n\n{line}\n", times=3))

    def test_an_overlay_key_outside_the_three_waits(self):
        for span in ("`commands = \"echo hi\"`", "`token = \"x\"`", "`path = \"/\"`", "`scratch = false`"):
            with self.subTest(span=span):
                self.setUp()
                line = check_line(overlay=span)
                self.assert_waits(self.ticks(f"## Release steps\n\n{line}\n", times=3))


class ItsOwnFolder(Case):
    """Done line 4: the folder of the check, and the deny list for agents."""

    def test_the_check_gets_one_folder_under_live_checks_for_its_run(self):
        self.ticks(f"## Release steps\n\n{check_line()}\n", times=2)
        folder = state_root() / "live-checks"
        self.assertEqual([p.name for p in folder.iterdir()] if folder.is_dir() else [], ["r--7"])

    def test_agents_cant_write_there(self):
        deny = agent_settings(self.root / "wt")["permissions"]["deny"]
        where = state_root() / "live-checks" / "r--7"
        for path in (where / "config.toml", where / "workshop" / "events.jsonl", where / "workshop" / "runs" / "scratch--1.json"):
            with self.subTest(path=path):
                self.assertTrue(refused(deny, "Edit", str(path)), path)
                self.assertTrue(refused(deny, "Bash", f"tee {path}"), path)
        self.assertFalse(refused(deny, "Edit", str(state_root() / "runs" / "r--7" / "report.md")))


class ItsOwnConfig(Case):
    """Done line 5: the config of the check."""

    def written(self, overlay=""):
        self.ticks(f"## Release steps\n\n{check_line(overlay=overlay)}\n", times=2)
        folder = state_root() / "live-checks" / "r--7"
        found = sorted(folder.rglob("*.toml")) if folder.is_dir() else []
        self.assertEqual(len(found), 1, found)
        return found[0]

    def holds_a_token(self, value):
        if isinstance(value, dict):
            return any(name == "token" or self.holds_a_token(inner) for name, inner in value.items())
        if isinstance(value, list):
            return any(self.holds_a_token(inner) for inner in value)
        return False

    def test_it_holds_the_scratch_repo_alone_with_the_overlay_and_no_token(self):
        file = self.written("`stack = true`")
        cfg = tomllib.loads(file.read_text(encoding="utf-8"))
        self.assertEqual(list(cfg["repos"]), ["scratch"])
        table = cfg["repos"]["scratch"]
        self.assertIs(table.get("stack"), True)
        self.assertEqual(table.get("pipeline", "ticket"), "ticket")
        self.assertEqual(table.get("max_active", cfg.get("max_active")), 1)
        self.assertFalse(self.holds_a_token(cfg), cfg)
        self.assertNotIn("person-token", file.read_text(encoding="utf-8"))
        self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)

    def test_the_overlay_can_set_max_active(self):
        cfg = tomllib.loads(self.written("`max_active = 2`").read_text(encoding="utf-8"))
        self.assertEqual(cfg["repos"]["scratch"].get("max_active", cfg.get("max_active")), 2)

    def test_the_persons_config_is_unchanged(self):
        self.merged(f"## Release steps\n\n{check_line(overlay='`stack = true`')}\n")
        cfg = self.config()
        before = self.config_file.read_bytes()
        for _ in range(2):
            tick(self.engine, cfg)
        self.assertIn("live-check", [s["id"] for s in self.store.load("r", "7").pipeline["steps"]])
        self.assertEqual(self.config_file.read_bytes(), before)


class Docs(unittest.TestCase):
    """Done line 14, by the names it gives. Only a person can judge the wording."""

    def read(self, path):
        return (REPO_ROOT / path).read_text(encoding="utf-8")

    def test_the_pages_name_the_live_check(self):
        for path in ("docs/reference/workflow.md", "docs/how-to/deploy.md", "docs/reference/lead-agent.md"):
            with self.subTest(path=path):
                self.assertRegex(self.read(path).lower(), r"live[- ]check")
        self.assertIn("Live check:", self.read("docs/how-to/deploy.md"))

    def test_workflow_puts_it_at_the_deploy_stage(self):
        text = self.read("docs/reference/workflow.md")
        at = text.lower().find("deploy")
        self.assertGreaterEqual(at, 0)
        self.assertRegex(text[at:].lower(), r"live[- ]check")

    def test_the_example_config_documents_scratch_and_the_limit(self):
        text = self.read("plugins/workshop/config.example.toml")
        self.assertIn("[live_check]", text)
        self.assertIn("max_usd", text[text.index("[live_check]"):])
        self.assertRegex(text, r"scratch\s*=\s*true")

    def test_the_events_page_lists_the_new_event(self):
        self.assertIn("## `live_check`", render())


if __name__ == "__main__":
    unittest.main()
