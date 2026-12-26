import isolation  # noqa: F401
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.__main__ import advance_all  # noqa: E402
from workshop.engine import Engine, Park, commit_rules, hooks_of  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import Comment  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import Case, FakeWorkItems, HOOKS, to_draft  # noqa: E402


class Budget(Case):
    """Each step costs `price`, against a $20 budget."""

    def setUp(self):
        self.limit, self.price, self.stops = 20, 25.0, True
        super().setUp()
        spent = self.tools.spent
        self.tools.spent = lambda *window: {**spent(*window), "usd": self.price}

    def fresh_engine(self):
        return Engine(self.tools, Store(self.root / "state"), lambda run: self.source, self.throttle, lambda: self.now, budget_for=lambda run: self.limit, budget_stops=lambda run: self.stops)

    def stopped(self):
        return self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def two_steps(self, **first):
        steps = [{"id": "tasks", "kind": "agent", "prompt": "tasks.md", **first}, {"id": "build", "kind": "agent", "prompt": "build.md"}]
        return self.engine.start("repo", "DE-1", self.root, "main", {"name": "x", "steps": steps}, self.source)

    def events(self, run, kind):
        return [e for e in self.engine.store.events(run) if e.get("held_as", e["type"]) == kind]

    def test_over_budget_it_stops_before_the_next_step_and_says_where_it_went(self):
        self.price = 11.0
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        prompted = len(self.tools.prompts)
        run = self.finish_agent(run, run.step_agent, "build")
        self.assertEqual((run.stands, run.current["id"], run.over_budget), ("wait", "build", True))
        self.assertEqual(run.reason, "It has spent $22.00 of its $20.00 budget: tasks $11.00, build $11.00.")
        self.assertEqual((len(self.tools.prompts), self.source.moves[-1]), (prompted, "blocked"))
        self.assertIn(f"[ai] Workshop is waiting: {run.reason}", self.source.reports)
        advance_all(self.fresh_engine())
        run = self.engine.store.load("repo", "DE-1")
        self.assertEqual((run.stands, len(self.tools.prompts)), ("wait", prompted))

    def test_past_80_percent_it_says_so_once_and_carries_on(self):
        self.price = 8.5
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertNotIn("Workshop: DE-1 past 80% of its budget", self.tools.notes)
        run = self.finish_agent(run, run.step_agent, "build")
        self.assertEqual(self.tools.bodies[-1], "tasks $8.50, build $8.50")
        self.price = 1.0
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: CHANGES_NEEDED\n")
        self.assertEqual((run.stands, run.over_budget), ("working", False))
        self.assertEqual(self.tools.notes.count("Workshop: DE-1 past 80% of its budget"), 1)
        self.assertEqual(len(self.events(run, "budget")), 1)

    def test_a_jump_past_the_budget_only_stops(self):
        self.stopped()
        self.assertNotIn("Workshop: DE-1 past 80% of its budget", self.tools.notes)

    def test_a_budget_that_only_warns_says_so_at_80_and_100_percent_once_each(self):
        self.stops, self.price = False, 8.5
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        self.price = 5.0
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: CHANGES_NEEDED\n")
        run = self.finish_agent(run, run.step_agent, "build")
        self.assertEqual((run.stands, run.over_budget), ("working", False))
        self.assertEqual((self.tools.notes.count("Workshop: DE-1 past 80% of its budget"), self.tools.notes.count("Workshop: DE-1 past its budget")), (1, 1))
        self.assertEqual([e["spent"] for e in self.events(run, "budget")], [17.0, 22.0])

    def test_a_jump_past_a_budget_that_only_warns_gets_one_notice(self):
        self.stops = False
        run = self.stopped()
        self.assertEqual((run.stands, run.current["id"]), ("working", "build"))
        self.assertNotIn("Workshop: DE-1 past 80% of its budget", self.tools.notes)
        self.assertEqual(self.tools.notes.count("Workshop: DE-1 past its budget"), 1)

    def test_the_sidebar_shows_the_spend_once_there_is_some(self):
        self.limit = 0
        run = self.start()
        self.assertEqual(self.tools.marked[run.pane], "working")
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(self.tools.marked[run.pane], "working $25.00")

    def test_no_budget_means_no_notice_and_no_stop(self):
        self.limit = 0
        run = self.stopped()
        self.assertEqual((run.stands, run.current["id"]), ("working", "build"))
        self.assertEqual(self.events(run, "budget"), [])

    def test_pass_follows_the_verdict_and_buys_another_budget(self):
        self.price = 1.0
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        self.price = 25.0
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: CHANGES_NEEDED\n")
        self.assertEqual((run.stands, run.current["id"]), ("wait", "ai-review"))
        self.assertEqual(self.engine.choices(run), ([("Carry on, with another $20.00", "override", ""), ("Run the step again", "retry", "")], "Say what to change first", "retry"))
        run = self.engine.accept(run, "Worth it")
        self.assertEqual((run.stands, run.current["id"], run.over_budget, run.budget_from), ("working", "build", False, 27.0))
        self.assertEqual(self.source.moves[-1], "working")
        self.assertIn("A: Worth it", (self.kept() / "answers.md").read_text(encoding="utf-8"))
        self.assertEqual((self.events(run, "overridden"), self.events(run, "budget")[-1]["passed"]), ([], True))
        self.price = 19.0
        self.assertEqual(self.finish_agent(run, run.step_agent, "build").stands, "working")

    def test_it_stops_again_once_the_next_budget_is_spent(self):
        run = self.engine.accept(self.stopped())
        run = self.finish_agent(run, run.step_agent, "build")
        self.assertEqual(run.reason, "It has spent $50.00 of its $45.00 budget: tasks $25.00, build $25.00.")

    def test_pass_still_publishes_a_report_for_the_work_item(self):
        run = self.finish_agent(self.two_steps(publish="ticket"), "ws-fd420d-de-1", "tasks", "The plan.")
        self.assertFalse(any("The plan." in text for text in self.source.reports))
        self.engine.accept(run)
        self.assertTrue(any("The plan." in text for text in self.source.reports))

    def test_a_stop_after_a_pass_resumes_by_running_the_step_again(self):
        run = self.two_steps(verdict=["FAILED"], then={"FAILED": {"park": "No good."}})
        run = self.engine.accept(self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: FAILED\n"))
        self.assertEqual((run.stands, run.phase), ("stop", ""))

    def test_retry_runs_the_step_again(self):
        for note in ("", "Be brief"):
            with self.subTest(note=note):
                self.setUp()
                run = self.engine.retry(self.stopped(), note)
                self.assertEqual((run.stands, run.current["id"], run.phase, run.over_budget, run.budget_from), ("working", "tasks", "prompted", False, 25.0))
                self.assertIn("prompt-tasks-2.md", self.tools.lines[-1])
                self.assertIn(f"[ai] Retrying tasks. {note}".strip(), self.source.reports)
                self.assertFalse([r for r in self.source.reports if "No longer needed" in r])  # a budget stop is no question
                if note:
                    self.assertIn("A: Be brief", (self.kept() / "answers.md").read_text(encoding="utf-8"))

    def test_drop_ends_it(self):
        run = self.engine.drop(self.stopped())
        self.assertEqual((run.stands, run.landed), ("finished", "dropped"))

    def test_my_work_item_comments_answer_it(self):
        for said, step in (("/ai override", "build"), ("Keep it small", "tasks")):
            with self.subTest(said=said):
                self.setUp()
                run = self.stopped()
                self.source.said = [Comment(run.blocked_at + 1, True, "me", said)]
                run = self.engine.advance(self.engine.unblock(run))
                self.assertEqual((run.stands, run.current["id"], run.over_budget), ("working", step, False))

    def test_a_quiet_pane_doesnt_answer_it(self):
        run = self.engine.answered_in_pane(self.stopped())
        self.assertEqual(run.stands, "wait")

    def test_nothing_stops_after_the_last_step(self):
        pipeline = {"name": "x", "steps": [{"id": "tasks", "kind": "agent", "prompt": "tasks.md"}]}
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source, preparing=True)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks")
        self.assertEqual((run.stands, run.over_budget), ("finished", False))

    def test_a_talk_isnt_stopped_but_still_gets_the_notice(self):
        run = self.finish_agent(self.two_steps(interactive=True, verdict=["AGREED"]), "ws-fd420d-de-1", "tasks", "VERDICT: AGREED\n")
        self.assertEqual((run.stands, run.current["id"]), ("working", "build"))
        self.assertIn("Workshop: DE-1 past 80% of its budget", self.tools.notes)
        self.assertEqual(self.finish_agent(run, "ws-fd420d-de-1", "build").stands, "finished")

    def test_a_question_keeps_its_own_stop(self):
        run = self.start()
        (self.kept() / "ask.md").write_text("Ask: Which?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.reason.split("\n")[0], run.over_budget), ("tasks asks: Ask: Which?", False))

    def test_spend_from_before_this_claim_doesnt_count(self):
        self.price = 1.0
        old = Run(repo="repo", key="DE-1", repo_path=str(self.root), base="main", pipeline=to_draft())
        self.engine.store.event(old, "spent", step="tasks", usd=100.0, turns=1, model="m", tokens_in=1, tokens_out=1, minutes=1.0)
        self.assertEqual(self.stopped().stands, "working")

def short(settings):
    return hashlib.sha256(hooks_of(settings).encode()).hexdigest()[:32]

CHANGED_SINCE = "The hooks changed since the last stop."

class RealCommit(unittest.TestCase):
    """Workshop's commit and push, on real git with a bare remote."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work, remote = Path(tmp.name) / "work", Path(tmp.name) / "remote.git"
        self.git("init", "-q", "--bare", str(remote), cwd=tmp.name)
        self.git("init", "-q", "-b", "main", str(self.work), cwd=tmp.name)
        for name, value in (("user.name", "t"), ("user.email", "t@example.test"), ("core.hooksPath", "/dev/null")):
            self.git("config", name, value)
        self.write("CLAUDE.md", "rules")
        self.write("app.py", "one")
        self.git("add", "-A")
        self.git("commit", "-qm", "start")
        self.git("remote", "add", "origin", str(remote))
        self.git("push", "-q", "origin", "main")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.work, capture_output=True, text=True, check=True).stdout

    def write(self, path, text):
        (self.work / path).parent.mkdir(parents=True, exist_ok=True)
        (self.work / path).write_text(text, encoding="utf-8")

    def test_rule_files_are_committed_and_pushed_like_any_file(self):
        for path in ("CLAUDE.md", ".github/x.yml", "app.py"):
            self.write(path, "two")
        Tools().commit_all(self.work, "Change")
        Tools().push(self.work, "main")
        self.assertEqual(sorted(self.git("show", "--name-only", "--format=", "origin/main").split()), [".github/x.yml", "CLAUDE.md", "app.py"])

    def test_a_merge_keeps_the_rule_files_the_base_brings(self):
        self.git("checkout", "-qb", "work")
        self.write("app.py", "ours")
        self.git("commit", "-qam", "ours")
        self.git("checkout", "-q", "main")
        self.write("app.py", "theirs")
        self.write("CLAUDE.md", "new rules")
        self.git("commit", "-qam", "theirs")
        self.git("checkout", "-q", "work")
        self.assertEqual(subprocess.run(["git", "merge", "main"], cwd=self.work, capture_output=True).returncode, 1)
        self.write("app.py", "both")
        self.git("add", "app.py")
        Tools().commit_all(self.work, "Merge")
        self.assertEqual(len(self.git("rev-list", "--parents", "-1", "HEAD").split()), 3)
        self.assertEqual(self.git("diff", "main", "HEAD", "--", "CLAUDE.md"), "")

    def test_a_merge_left_unfinished_is_seen_until_its_committed_or_aborted(self):
        self.branch()
        self.write("app.py", "ours")
        self.git("commit", "-qam", "ours")
        self.git("checkout", "-q", "main")
        self.write("app.py", "theirs")
        self.git("commit", "-qam", "theirs")
        self.git("checkout", "-q", "work")
        self.assertFalse(Tools().merging(self.work))
        subprocess.run(["git", "merge", "main"], cwd=self.work, capture_output=True)
        self.assertTrue(Tools().merging(self.work))
        self.git("merge", "--abort")
        self.assertFalse(Tools().merging(self.work))

    def test_undo_reverts_each_commit_newest_first_and_a_merge_by_its_first_parent(self):
        self.branch()
        old = self.head()
        self.git("checkout", "-q", "main")
        self.write("base.py", "theirs")
        self.git("add", "-A")
        self.git("commit", "-qm", "theirs")
        self.git("checkout", "-q", "work")
        self.git("merge", "-q", "--no-ff", "--no-edit", "main")
        merge = self.head()
        self.write("app.py", "fix")
        self.git("commit", "-qam", "fix")
        fix = self.head()
        commands = Tools().undo(self.work, old)
        self.assertEqual(commands, [f"git revert {fix[:12]}", f"git revert -m 1 {merge[:12]}"])
        for command in commands:
            self.git(*command.split()[1:], "--no-edit")
        self.assertEqual(self.git("diff", old, "HEAD"), "")

    def branch(self):
        self.git("checkout", "-qb", "work")

    def head(self):
        return self.git("rev-parse", "HEAD").strip()

    def committed(self):
        return sorted(self.git("diff", "--name-only", "origin/main...HEAD").split())

    def test_an_agents_own_commit_stays_with_the_leftovers_on_top(self):
        self.branch()
        self.write("app.py", "two")
        self.git("commit", "-qam", "the agent's")
        self.write("left.py", "over")
        self.assertEqual(Tools().commit_all(self.work, "Change"), [])
        Tools().push(self.work, "work")
        self.assertEqual(self.git("log", "--format=%s", "origin/work").split("\n")[:3], ["Change", "the agent's", "start"])

    def test_rule_files_are_listed_whoever_committed_them(self):
        self.branch()
        self.git("rm", "-q", "CLAUDE.md")
        self.write(".github/workflows/ci.yml", "x")
        self.write("docs/Agents.md", "x")
        self.git("add", "-A")
        self.git("commit", "-qm", "the agent's")
        for path in (".workshop/workflow.md", ".husky/pre-commit", "sub/.claude/skills/a.md", "sub/lefthook.yml", "app.py", "docs/claude.md.txt", ".github.md"):
            self.write(path, "two")
        Tools().commit_all(self.work, "Change")
        self.assertEqual(Tools().rule_changes(self.work, "main"), [".github/workflows/ci.yml", ".husky/pre-commit", ".workshop/workflow.md", "CLAUDE.md", "docs/Agents.md", "sub/.claude/skills/a.md", "sub/lefthook.yml"])

    def test_changed_lines_count_each_file_and_both_ends_of_a_rename(self):
        self.write("old name.py", "a\nb\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "on the base")
        self.git("push", "-q", "origin", "HEAD:main")
        self.branch()
        self.git("mv", "old name.py", "new.py")
        (self.work / "logo.bin").write_bytes(b"\0\1\2")
        self.write("app.py", "two\nthree\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "change")
        found = {path: (added, deleted) for path, added, deleted in Tools().changed_lines(self.work, "main")}
        self.assertEqual((found["old name.py"], found["new.py"], found["logo.bin"], found["app.py"][0]), ((0, 2), (2, 0), (None, None), 2))
        with self.assertRaises(ToolError):
            Tools().changed_lines(self.work, "nowhere")

    def test_secret_looking_files_stay_out_of_the_commit_and_are_named(self):
        self.branch()
        secrets = [".env", "api/.env.local", "certs/Server.PEM", "id_rsa"]
        fine = ["id_map.py", ".env.example", "id_rsa.pub", "environment.py"]
        for path in secrets + fine:
            self.write(path, "x")
        self.git("add", ".env")  # an agent staged it
        self.assertEqual(sorted(Tools().commit_all(self.work, "Change")), sorted(secrets))
        self.assertEqual(self.committed(), sorted(fine))
        self.assertEqual((self.work / ".env").read_text(), "x")

    def test_a_secret_alone_commits_nothing(self):
        self.branch()
        before = self.head()
        self.write(".env", "x")
        self.assertEqual(Tools().commit_all(self.work, "Change"), [".env"])
        self.assertEqual(self.head(), before)

    def test_a_deleted_secret_looking_file_is_committed(self):
        self.write("key.pem", "x")
        self.git("add", "-A")
        self.git("commit", "-qm", "had one")
        (self.work / "key.pem").unlink()
        self.assertEqual(Tools().commit_all(self.work, "Remove it"), [])
        self.assertEqual(self.git("ls-files", "key.pem"), "")

    def merge_with_the_bases_pem(self):
        self.branch()
        self.write("app.py", "ours")
        self.git("commit", "-qam", "ours")
        self.git("checkout", "-q", "main")
        self.write("app.py", "theirs")
        self.write("ca.pem", "the base's")
        self.git("add", "-A")
        self.git("commit", "-qm", "theirs")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "work")
        since = self.head()
        self.assertEqual(subprocess.run(["git", "merge", "main"], cwd=self.work, capture_output=True).returncode, 1)
        self.write("app.py", "both")
        self.git("add", "app.py")
        return since

    def test_a_merge_keeps_the_secret_looking_file_the_base_brings(self):
        since = self.merge_with_the_bases_pem()
        self.write(".env", "x")
        self.assertEqual(Tools().commit_all(self.work, "Merge"), [".env"])
        self.assertEqual(len(self.git("rev-list", "--parents", "-1", "HEAD").split()), 3)
        self.assertEqual(self.git("show", "HEAD:ca.pem"), "the base's")
        self.assertEqual(Tools().secrets_committed(self.work, since, "main"), [])

    def test_a_secret_added_while_merging_is_found(self):
        since = self.merge_with_the_bases_pem()
        self.write(".env", "x")
        self.git("add", "-A")
        self.git("commit", "-qm", "merged, and more")
        self.assertEqual(Tools().secrets_committed(self.work, since, "main"), [".env"])

    def test_a_secret_in_any_commit_since_the_step_began_is_found_even_once_removed(self):
        self.branch()
        self.write("old.pem", "x")
        self.git("add", "-A")
        self.git("commit", "-qm", "before this step")
        since = self.head()
        self.write("id_ed25519", "x")
        self.git("add", "-A")
        self.git("commit", "-qm", "add")
        self.git("rm", "-q", "id_ed25519", "old.pem")
        self.git("commit", "-qm", "remove")
        self.assertEqual(Tools().secrets_committed(self.work, since, "main"), ["id_ed25519"])

    def test_a_secret_in_the_branchs_commits_is_listed_but_not_the_bases(self):
        self.branch()
        self.write(".env", "x")
        self.git("add", "-A")
        self.git("commit", "-qm", "add")
        self.git("rm", "-q", ".env")
        self.git("commit", "-qm", "remove")
        self.assertEqual(Tools().branch_secrets(self.work, "main"), [".env"])
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertEqual(Tools().branch_secrets(self.work, "main"), [])

    def test_local_settings_an_agent_commits_itself_count_as_a_secret_with_a_token(self):
        self.branch()
        since = self.head()
        (self.work / ".claude").mkdir()
        self.write(".claude/settings.local.json", "tok")
        self.write(".gitignore", "!.claude/settings.local.json\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "the agent's own")
        for tools, found in ((Tools("tok"), [".claude/settings.local.json"]), (Tools(), [])):
            with self.subTest(found=found):
                self.assertEqual(tools.secrets_committed(self.work, since, "main"), found)
                self.assertEqual(tools.branch_secrets(self.work, "main"), found)

    TOKEN = "ghp_" + "a1B2c3D4e5F6" * 3  # joined here, so no line of this file looks like one

    def test_a_token_in_an_ordinary_file_is_held_by_its_line(self):
        self.branch()
        self.write("app.py", f"one\nkey = '{self.TOKEN}'\n")
        self.write("odd name é.py", f"{self.TOKEN}\n")
        self.write("fine.py", "x")
        held = Tools().commit_all(self.work, "Change")
        self.assertEqual(sorted(held), ["app.py:2", "odd name é.py:1"])
        self.assertEqual(self.committed(), ["fine.py"])
        self.assertNotIn(self.TOKEN, str(held))

    def test_a_token_in_an_agents_own_commit_is_found_even_once_removed(self):
        self.branch()
        since = self.head()
        self.write("odd name é.py", f"one\n++ {self.TOKEN}\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "add")
        self.git("rm", "-q", "odd name é.py")
        self.git("commit", "-qm", "remove")
        for found in (Tools().secrets_committed(self.work, since, "main"), Tools().branch_secrets(self.work, "main")):
            self.assertEqual(found, ["odd name é.py:2"])

    def merge_with_the_bases_token(self):
        """The base adds a token both to a file only it changed and to the one that conflicts."""
        self.branch()
        self.write("app.py", "ours")
        self.git("commit", "-qam", "ours")
        self.git("checkout", "-q", "main")
        self.write("app.py", f"theirs\n{self.TOKEN}\n")
        self.write("base.py", f"{self.TOKEN}\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "theirs")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "work")
        since = self.head()
        self.assertEqual(subprocess.run(["git", "merge", "main"], cwd=self.work, capture_output=True).returncode, 1)
        self.write("app.py", f"both\n{self.TOKEN}\n")
        return since

    def test_a_merge_keeps_the_token_lines_the_base_brings(self):
        since = self.merge_with_the_bases_token()
        self.assertEqual(Tools().commit_all(self.work, "Merge"), [])
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(Tools().secrets_committed(self.work, since, "main"), [])

    def test_a_token_added_while_merging_is_held_and_the_bases_changes_stay(self):
        since = self.merge_with_the_bases_token()
        mine = "ghp_" + "z9Y8x7W6v5U4" * 3
        self.write("app.py", f"both\n{self.TOKEN}\n{mine}\n")
        self.assertEqual(Tools().commit_all(self.work, "Merge"), ["app.py:3"])
        self.assertEqual(self.git("show", "HEAD:app.py"), self.git("show", "main:app.py"))
        self.assertIn(mine, (self.work / "app.py").read_text(encoding="utf-8"))
        self.git("commit", "-qam", "the agent's own")
        self.assertEqual(Tools().secrets_committed(self.work, since, "main"), ["app.py:3"])

    def test_a_token_in_a_merge_commit_is_found(self):
        since = self.merge_with_the_bases_token()
        mine = "ghp_" + "z9Y8x7W6v5U4" * 3
        self.write("app.py", f"both\n{self.TOKEN}\n{mine}\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "merged, and more")
        self.assertEqual(Tools().secrets_committed(self.work, since, "main"), ["app.py:3"])

    def test_a_tip_made_here_is_told_from_someone_elses(self):
        self.branch()
        self.assertEqual(Tools().remote_tip(self.work, "work"), "")
        self.write("app.py", "two")
        self.git("commit", "-qam", "mine")
        mine = self.head()
        self.git("push", "-q", "origin", "work")
        self.git("commit", "-q", "--amend", "-m", "mine, reworded")
        self.assertEqual(Tools().remote_tip(self.work, "work"), mine)
        self.assertTrue(Tools().made_here(self.work, mine))
        other = self.work.parent / "other"
        self.git("clone", "-q", str(self.work.parent / "remote.git"), str(other), cwd=self.work.parent)
        for args in (("checkout", "-q", "work"), ("-c", "user.name=o", "-c", "user.email=o@example.test", "commit", "-q", "--allow-empty", "-m", "theirs"), ("push", "-q", "origin", "work")):
            self.git(*args, cwd=other)
        theirs = Tools().remote_tip(self.work, "work")
        self.assertFalse(Tools().made_here(self.work, theirs))
        engine, run = Engine(Tools(), mock.Mock(**{"stacked_on.return_value": []}), None, None), Run(repo="r", key="1", repo_path=str(self.work), base="main", pipeline={}, branch="work")
        with self.assertRaisesRegex(Park, "Someone else pushed"):
            engine._push(run, self.work)

    def test_discard_puts_back_only_the_files_named(self):
        self.write("app.py", "changed")
        self.write("new.txt", "the step's")
        self.write("keep.txt", "yours")
        Tools().discard(self.work, ["app.py", "new.txt"])
        self.assertEqual((Tools().changes(self.work), (self.work / "app.py").read_text()), (["?? keep.txt"], "one"))

    def test_discard_reads_the_quotes_git_puts_round_an_odd_name(self):
        self.write("old name.py", "old")
        self.git("add", "-A")
        self.git("commit", "-qm", "an odd name")
        for quoted in ("true", "false"):  # core.quotePath, which spells an accent out or leaves it
            with self.subTest(quoted):
                self.git("config", "core.quotePath", quoted)
                self.git("mv", "old name.py", "é -> b.py")
                for name in ("café.py", "my notes.py", "a -> b.py", 'q"\\\t\n.py'):
                    self.write(name, "the step's")
                self.git("init", "-q", "a repo")
                Tools().discard(self.work, [line[3:] for line in Tools().changes(self.work)])
                self.assertEqual((Tools().changes(self.work), (self.work / "old name.py").read_text()), (['?? "a repo/"'], "old"))

    def test_an_agents_push_then_a_rebase_is_replaced(self):
        self.branch()
        self.write("app.py", "two")
        self.git("commit", "-qam", "mine")
        self.git("push", "-q", "origin", "work")
        self.git("commit", "-q", "--amend", "-m", "mine, reworded")
        run = Run(repo="r", key="1", repo_path=str(self.work), base="main", pipeline={}, branch="work")
        Engine(Tools(), mock.Mock(**{"stacked_on.return_value": [], "events.return_value": [], "all.return_value": []}), None, None)._push(run, self.work)
        self.assertEqual((Tools().remote_tip(self.work, "work"), run.pushed), (self.head(), self.head()))

    def hooked(self, command):
        return json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": command}]}]}})

    def guard(self, **fields):
        repo = self.work.parent / "main-checkout"
        repo.mkdir(exist_ok=True)
        run = Run(repo="r", key="1", repo_path=str(repo), base="main", pipeline={}, worktree=str(self.work), branch="work", **fields)
        Engine(Tools(), mock.Mock(), None, None)._guard_hooks(run)

    def test_hooks_in_an_ignored_settings_file_stop(self):
        self.branch()
        self.write(".gitignore", ".claude/\n")
        self.write(".claude/settings.json", self.hooked("x"))
        self.assertEqual(self.git("status", "--porcelain", ".claude"), "")
        with self.assertRaisesRegex(Park, ".claude/settings.json adds or changes hooks"):
            self.guard()

    def test_committed_hooks_stop_though_the_file_was_put_back(self):
        self.branch()
        self.write(".claude/settings.json", self.hooked("x"))
        self.git("add", "-A")
        self.git("commit", "-qm", "hooks")
        (self.work / ".claude" / "settings.json").unlink()
        with self.assertRaisesRegex(Park, "settings.json in HEAD adds or changes hooks"):
            self.guard()

    def test_two_places_each_give_their_own_hash(self):
        self.branch()
        self.write(".claude/settings.json", self.hooked("x"))
        self.git("add", "-A")
        self.git("commit", "-qm", "hooks")
        self.write(".claude/settings.json", self.hooked("y"))
        with self.assertRaises(Park) as stop:
            self.guard()
        self.assertIn(f"Short hash: {short(self.hooked('y'))} for .claude/settings.json; {short(self.hooked('x'))} for .claude/settings.json in HEAD.", str(stop.exception))

    def test_a_file_that_cant_be_read_stops(self):
        self.write(".claude/settings.json", "{half")
        with self.assertRaisesRegex(Park, "adds or changes hooks"):
            self.guard()

    def test_settings_without_hooks_dont_stop(self):
        self.write(".claude/settings.json", '{"hooks": {}, "model": "opus"}')
        self.guard()

    def test_the_bases_hooks_dont_stop_however_theyre_laid_out(self):
        self.write(".claude/settings.json", self.hooked("x"))
        self.git("add", "-A")
        self.git("commit", "-qm", "the team's hooks")
        self.git("push", "-q", "origin", "main")
        self.branch()
        self.write(".claude/settings.json", json.dumps(json.loads(self.hooked("x")) | {"model": "opus"}, indent=4))
        self.guard()
        self.write(".claude/settings.json", self.hooked("y"))
        with self.assertRaises(Park):
            self.guard()

    def test_hooks_the_base_has_gained_since_the_branch_dont_stop(self):
        self.branch()
        self.git("checkout", "-q", "main")
        self.write(".claude/settings.json", self.hooked("new"))
        self.git("add", "-A")
        self.git("commit", "-qm", "new hooks")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "work")
        self.write(".claude/settings.json", self.hooked("new"))
        self.guard()

    def test_the_main_checkouts_hooks_dont_stop(self):
        self.write(".claude/settings.json", self.hooked("mine"))
        (self.work.parent / "main-checkout" / ".claude").mkdir(parents=True)
        (self.work.parent / "main-checkout" / ".claude" / "settings.json").write_text(self.hooked("mine"))
        self.guard()

    def test_a_prs_own_hooks_dont_stop_a_run_on_it(self):
        self.branch()
        self.write(".claude/settings.json", self.hooked("theirs"))
        self.git("add", "-A")
        self.git("commit", "-qm", "the PR's")
        self.git("push", "-q", "origin", "work")
        self.guard(replying=True)
        with self.assertRaises(Park):
            self.guard()

    def test_restoring_never_writes_through_a_link(self):
        (self.work / ".claude").mkdir()
        (self.work / ".claude" / "settings.local.json").symlink_to(self.work / "app.py")
        Tools().restore_settings(self.work, "{}")
        self.assertEqual((self.work / "app.py").read_text(), "one")

class RealChangedSince(unittest.TestCase):
    """What a merged PR changed since its handover, on real git with a bare remote."""

    URL = "https://example.test/o/r/pull/9"
    git, write = RealCommit.git, RealCommit.write

    def setUp(self):
        RealCommit.setUp(self)
        self.write("app.py", "".join(f"{n}\n" for n in range(20)))
        self.commit("lines")
        self.git("push", "-q", "origin", "main")
        self.fork = self.rev()
        self.git("switch", "-qc", "feature")
        self.edit(0, "mine")
        self.handed = self.commit("mine")

    def rev(self, name="HEAD"):
        return self.git("rev-parse", name).strip()

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.rev()

    def edit(self, line, text, path="app.py"):
        lines = (self.work / path).read_text().splitlines()
        lines[line] = text
        self.write(path, "\n".join(lines) + "\n")

    def base_moves(self, line=19, text="theirs"):
        self.git("switch", "-q", "main")
        self.edit(line, text)
        self.commit("theirs")
        self.git("switch", "-q", "feature")

    def since(self, method="--squash", fork="", pusher=None):
        """Merges the feature branch and measures from the work clone. A pusher is another clone the head and the merge come from."""
        head = self.git("rev-parse", "HEAD", cwd=pusher).strip()
        self.git("push", "-qf", "origin", "HEAD:refs/pull/9/head", cwd=pusher)
        measured, self.work = self.work, pusher or self.work
        self.git("switch", "-q", "main")
        if method == "--squash":
            self.git("merge", "-q", "--squash", "feature")
            merged = self.commit("squashed")
        else:
            self.git("merge", "-q", "--no-ff", "-m", "merged", "feature")
            merged = self.rev()
        self.git("push", "-q", "origin", "main")
        self.work = measured
        return Tools().changed_since(self.work, self.URL, "main", fork or self.fork, self.handed, merged, head)

    def test_a_head_merged_as_handed_over_is_unchanged_however_it_merged(self):
        self.assertEqual(self.since(), 0)
        self.setUp()
        self.assertEqual(self.since("--no-ff"), 0)

    def test_a_later_commit_counts_its_lines_added_and_deleted(self):
        self.edit(1, "fixed")
        self.write("new.py", "a\nb\n")
        self.commit("later")
        self.assertEqual(self.since(), 4)

    def test_a_later_commit_still_counts_after_a_true_merge(self):
        self.write("new.py", "a\nb\nc\nd\ne\n")
        self.commit("later")
        self.assertEqual(self.since("--no-ff"), 5)

    def test_a_head_pushed_from_another_clone_is_fetched(self):
        self.git("push", "-q", "origin", "feature")
        other = self.work.parent / "other"
        self.git("clone", "-q", "-b", "feature", str(self.work.parent / "remote.git"), str(other))
        for name, value in (("user.name", "t"), ("user.email", "t@example.test"), ("core.hooksPath", "/dev/null")):
            self.git("config", name, value, cwd=other)
        (other / "new.py").write_text("a\nb\n")
        self.git("add", "-A", cwd=other)
        self.git("commit", "-qm", "later", cwd=other)
        self.assertEqual(self.since(pusher=other), 2)

    def test_a_rebase_onto_a_moved_base_changes_nothing(self):
        self.base_moves()
        self.git("rebase", "-q", "main")
        self.assertEqual(self.since(), 0)

    def test_a_merge_of_the_base_changes_nothing(self):
        self.base_moves()
        self.git("merge", "-q", "--no-edit", "main")
        self.assertEqual(self.since("--no-ff"), 0)

    def test_a_handover_that_conflicts_with_the_moved_base_isnt_measured(self):
        self.base_moves(0)
        self.git("merge", "-q", "-X", "ours", "--no-edit", "main")
        self.assertIsNone(self.since())

    def test_a_layer_merged_with_the_one_below_it_counts_only_what_came_after(self):
        below = self.handed
        self.write("top.py", "top\n")
        self.handed = self.commit("top")
        self.write("top.py", "top\nmore\n")
        self.commit("later")
        self.assertEqual(self.since(fork=below), 1)

    def test_the_bases_log_has_each_commit_since_with_its_whole_message(self):
        self.git("switch", "-q", "main")
        self.write("new.py", "a")
        self.git("add", "-A")
        self.git("commit", "-qm", "Revert it", "-m", "This reverts commit x.\nAnd more.")
        self.git("push", "-q", "origin", "main")
        since = int(self.git("log", "-1", "--format=%ct"))
        [first, *_] = found = Tools().base_log(self.work, "main", since)
        self.assertEqual((first[0], first[1], first[2].strip()), (self.rev(), since, "Revert it\n\nThis reverts commit x.\nAnd more."))
        self.assertEqual(Tools().base_log(self.work, "main", since + 3600), [])
        self.assertTrue(all(at >= since for _, at, _ in found))

    def test_a_binary_file_counts_as_one_line(self):
        (self.work / "a.bin").write_bytes(b"\0\1")
        self.commit("binary")
        self.assertEqual(self.since(), 1)

OTHER_HOOKS = '{"hooks": {"Stop": ["y"]}}'

class HooksGuard(Case):
    def held(self):
        self.tools.files_on_disk[self.tools.work / ".claude" / "settings.json"] = HOOKS
        run = self.start()
        self.assertEqual((run.stands, self.tools.started, self.tools.prompts), ("stop", [], []))
        self.assertIn("retry as it is to accept these hooks. Only the person's own retry accepts them, on the board or in their own terminal. The Principal must ask them to retry.", run.reason)
        return run

    def change(self, text):
        self.tools.files_on_disk[self.tools.work / ".claude" / "settings.json"] = text

    def test_it_stops_before_any_agent_starts_and_your_retry_accepts_them(self):
        run = self.engine.retry(self.held(), accept_hooks=True)
        self.assertEqual((run.stands, self.tools.started, run.hooks_pending), ("working", ["ws-fd420d-de-1"], []))
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.stands, "working")

    def test_a_retry_with_a_note_accepts_them_too(self):
        run = self.engine.retry(self.held(), "They're fine", accept_hooks=True)
        self.assertEqual((run.stands, self.tools.started), ("working", ["ws-fd420d-de-1"]))

    def test_different_hooks_stop_again(self):
        run = self.engine.retry(self.held(), accept_hooks=True)
        self.change(OTHER_HOOKS)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.stands, run.current["id"]), ("stop", "build"))
        self.assertNotIn(CHANGED_SINCE, run.reason)

    def test_hooks_changed_since_the_stop_arent_accepted_with_it(self):
        for note in ("", "They're fine"):
            with self.subTest(note=note):
                self.setUp()
                run = self.held()
                self.assertIn(f"Short hash: {short(HOOKS)} for .claude/settings.json.", run.reason)
                self.assertNotIn(CHANGED_SINCE, run.reason)
                self.change(OTHER_HOOKS)
                run = self.engine.retry(run, note, accept_hooks=True)
                self.assertEqual((run.stands, run.hooks_accepted, self.tools.started), ("stop", [], []))
                self.assertIn(f"{CHANGED_SINCE} Short hash: {short(OTHER_HOOKS)} for .claude/settings.json.", run.reason)
                run = self.engine.retry(run, accept_hooks=True)
                self.assertEqual((run.stands, self.tools.started), ("working", ["ws-fd420d-de-1"]))

    def test_the_stop_shows_32_characters_of_the_hash(self):
        self.assertRegex(self.held().reason, r"Short hash: [0-9a-f]{32} for ")

    def test_hooks_you_accept_are_in_the_decision_log(self):
        run = self.held()
        self.engine.person, self.engine.via = True, "board"
        self.engine.retry(run, accept_hooks=True)
        logged = [json.loads(line) for line in (self.engine.store.root / "audit.jsonl").read_text().splitlines()]
        self.assertEqual([e["by"] for e in logged if e["type"] == "hooks_accepted"], ["board"])

    def test_hooks_swapped_during_your_retry_give_a_stop_that_says_they_changed(self):
        for before in (HOOKS, "{}"):
            with self.subTest(before=before):
                self.setUp()
                run, accept = self.held(), self.engine._accept_hooks
                self.change(before)

                def then_swap(run):
                    accept(run)
                    self.change(OTHER_HOOKS)

                with mock.patch.object(self.engine, "_accept_hooks", then_swap):
                    run = self.engine.retry(run, accept_hooks=True)
                self.assertEqual((run.stands, self.tools.started), ("stop", []))
                self.assertIn(f"{CHANGED_SINCE} Short hash: {short(OTHER_HOOKS)}", run.reason)

    def test_the_stop_says_they_changed_through_retries_that_accept_nothing(self):
        run = self.held()
        self.change(OTHER_HOOKS)
        for again in (lambda run: self.engine.retry(run, person=False), self.engine.resume, lambda run: self.engine.retry(run, person=False)):
            run = again(run)
            self.assertIn(f"{CHANGED_SINCE} Short hash: {short(OTHER_HOOKS)}", run.reason)

    def test_unchanged_hooks_arent_said_to_have_changed(self):
        run = self.held()
        said = run.reason
        self.assertEqual(self.engine.retry(run, person=False).reason, said)

    def test_restoring_the_file_forgets_that_they_changed(self):
        run = self.held()
        self.change(OTHER_HOOKS)
        run = self.engine.resume(run)
        self.change("{}")
        run = self.engine.resume(run)
        self.change(HOOKS)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.stands, "stop")
        self.assertNotIn(CHANGED_SINCE, run.reason)

    def test_your_retry_accepts_the_place_that_stayed_and_says_the_other_changed(self):
        self.tools.files_at[("HEAD", ".claude/settings.json")] = HOOKS
        self.change(OTHER_HOOKS)
        run = self.start()
        self.change('{"hooks": {"Stop": ["z"]}}')
        run = self.engine.retry(run, accept_hooks=True)
        self.assertEqual((run.stands, run.hooks_accepted), ("stop", [hashlib.sha256(hooks_of(HOOKS).encode()).hexdigest()]))
        self.assertIn(CHANGED_SINCE, run.reason)

    def test_restoring_the_file_accepts_nothing(self):
        run = self.held()
        self.change("{}")
        run = self.engine.retry(run, accept_hooks=True)
        self.assertEqual((run.stands, run.hooks_accepted, run.hooks_pending), ("working", [], []))

    def test_resume_doesnt_accept_them(self):
        self.assertEqual(self.engine.resume(self.held()).stands, "stop")

    def test_the_lead_agents_retry_doesnt_accept_them(self):
        self.assertEqual(self.engine.retry(self.held(), "The Operator: try again").stands, "stop")

    def test_a_work_item_comment_doesnt_accept_them(self):
        for words in ("carry on", "/ai retry", "/ai retry they're fine"):
            with self.subTest(words=words):
                self.setUp()
                run = self.held()
                self.source.said = [Comment(run.blocked_at + 1, True, "me", words)]
                run = self.engine.unblock(run)
                self.assertEqual((run.stands, self.tools.started, run.hooks_accepted), ("stop", [], []))

    def test_a_talk_opens_in_the_main_checkout_while_theyre_in_doubt(self):
        self.tools.split = mock.Mock(return_value="p2")
        self.engine.talk(self.held())
        self.assertEqual(self.tools.split.call_args.args[1], self.root)

    def test_a_talk_goes_to_the_worktree_once_theyre_accepted(self):
        run = self.engine.retry(self.held(), accept_hooks=True)
        self.engine._park(run, "Stopped for something else", "broken")
        self.tools.split = mock.Mock(return_value="p2")
        self.engine.talk(run)
        self.assertEqual(self.tools.split.call_args.args[1], self.tools.work)

    def test_the_lead_agent_waits_and_nothing_says_ready_until_theyre_accepted(self):
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.stands, "finished")
        self.setUp()
        run = self.to_verify()
        self.change(HOOKS)
        self.tools.statuses["ws-fd420d-de-1"] = "gone"
        prompted = len(self.tools.prompts)
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.stands, run.current, len(self.tools.prompts), self.source.finished), ("stop", None, prompted, []))
        self.assertFalse([r for r in self.source.reports if "Draft PR ready" in r])
        with self.assertRaises(KeyError):
            self.engine.accept(run)
        run = self.engine.retry(run, accept_hooks=True)
        self.assertEqual((run.stands, self.source.finished, self.tools.prompts[-1][0]), ("finished", ["DE-1"], "ws-fd420d-de-1"))

class AgentCommits(Case):
    def to_build(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def test_a_secret_in_an_agents_commit_stops_the_step_once(self):
        run = self.to_build()
        self.tools.secrets = [".env"]
        run = self.finish_agent(run, run.step_agent, "build")
        self.assertEqual((run.stands, run.current["id"]), ("stop", "build"))
        self.assertIn("committed what looks like a secret: .env", run.reason)
        self.assertEqual(self.tools.secret_checks, [("one", "main")])
        run = self.engine.accept(run)
        self.assertEqual((run.stands, run.current["id"], len(self.tools.secret_checks)), ("working", "ai-review", 1))

    def test_a_step_that_stopped_partway_is_checked_from_where_it_began(self):
        run = self.park_gone(self.to_build())
        self.tools.heads = ["later"]
        run = self.engine.retry(run)
        run = self.finish_agent(run, run.step_agent, "build")
        self.assertEqual(self.tools.secret_checks, [("one", "main")])

    def test_passing_a_stopped_step_still_checks_what_it_committed(self):
        run = self.park_gone(self.to_build())
        self.tools.secrets = ["id_rsa"]
        run = self.engine.accept(run)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "build"))
        self.assertEqual(self.engine.accept(run).stands, "working")

    def test_a_read_only_step_that_commits_stops(self):
        run = self.start()
        self.tools.heads = ["its own commit"]
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.stands, "stop")
        self.assertIn("read-only but changed files", run.reason)
        self.assertEqual(self.tools.secret_checks, [])

    def test_the_handover_lists_rule_files_and_what_was_held_back(self):
        self.tools.rules, self.tools.held = [".github/x.yml", "CLAUDE.md"], [".env"]
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "## Handover\n\n- Built it.\n\nVERDICT: PASS\n")
        lines = ["- Sets rules: .github/x.yml, CLAUDE.md", "- Not committed, looks like a secret: .env"]
        self.assertEqual(self.engine.handover(run).splitlines()[-2:], lines)
        self.assertIn("\n".join(lines), next(r for r in self.source.reports if "Draft PR ready" in r))

    def test_the_handover_lists_secrets_the_branchs_commits_hold(self):
        self.tools.in_branch = ["id_rsa"]
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "## Handover\n\n- Built it.\n\nVERDICT: PASS\n")
        self.assertEqual(self.engine.handover(run).splitlines()[-1], "- In the branch's commits, looks like a secret: id_rsa")
        # A run noted before this was listed has no such field.
        older = {"type": "committed", "repo": run.repo, "key": run.key, "rules": [], "held": []}
        with (self.engine.store.root / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(older) + "\n")  # written as it was, since the store now refuses it
        self.assertEqual(self.engine.handover(run), "- Built it.")

    def test_a_branch_with_neither_adds_nothing(self):
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "## Handover\n\n- Built it.\n\nVERDICT: PASS\n")
        self.assertEqual(self.engine.handover(run), "- Built it.")

    def test_an_agents_push_before_the_pr_exists_then_a_rebase_reaches_the_pr(self):
        run = self.to_verify()
        self.tools.tips, self.tools.made, self.tools.ancestor = {run.branch: "agents"}, ["agents"], False
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.stands, self.tools.leases, self.tools.pushes, self.tools.created), ("finished", ["agents"], 0, 1))

    def test_a_delivery_may_push_and_a_read_only_step_neither(self):
        run = self.start()
        self.assertNotIn("git push", self.tools.prompts[-1][1])
        self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertIn(f"`git push -u origin {run.branch}`", self.tools.prompts[-1][1])
        self.assertIn("Commit your work", self.tools.prompts[-1][1])

    def test_a_review_of_committed_work_starts_from_the_fork_point(self):
        self.to_verify()
        self.assertIn("`git diff abc123`", self.tools.prompts[-1][1])

    def test_a_step_of_your_own_gets_the_same_rule(self):
        run = Run(repo="r", key="1", repo_path="", base="main", pipeline={"name": "x", "steps": []})
        self.assertIn("{commits} Don't post anything", self.engine._rules(run, {"id": "mine"}))
        self.assertEqual(commit_rules(run, {"read_only": True}), "Commit and push nothing.")
        self.assertIn("git push", commit_rules(run, {}))
        for fields in ({"preparing": True}, {"sweeping": "deps"}, {"merged_by": "x"}, {"deployed": "preprod"}):
            self.assertEqual(commit_rules(replace(run, **fields), {}), "Commit and push nothing.")
        for fields in ({"replying": True}, {"fixing": True}):
            said = commit_rules(replace(run, **fields), {})
            self.assertIn("Commit your work", said)
            self.assertIn("Don't push", said)
        self.assertEqual(commit_rules(replace(run, reviewing=True), {}), "Commit and push nothing.")

class LocalSettings(Case):
    def to_build(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def test_an_edit_is_put_back_and_the_handover_says_so(self):
        run = self.to_build()
        self.tools.local = '{"hooks": {}}'
        run = self.finish_agent(run, run.step_agent, "build", "## Handover\n\n- Built it.\n")
        self.assertEqual(self.tools.local, '{"by": "workshop"}')
        handover = self.engine.handover(run)
        self.assertIn("- Built it.", handover)
        self.assertIn("settings.local.changed.json", handover)
        self.assertEqual((self.engine.store.files(run) / "settings.local.changed.json").read_text(), '{"hooks": {}}')
        # Either can hold the agent token.
        for path in (self.engine.store.files(run) / "settings.local.changed.json", self.engine.store.root / "local-settings.json"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600, path.name)

    def test_a_deleted_file_is_in_the_handover(self):
        run = self.to_build()
        self.tools.local = None
        self.engine._restore_settings(run)
        self.assertIn("The changed one: deleted", self.engine.handover(run))

    def test_the_next_agent_is_written_from_before_the_first_and_told_the_base(self):
        self.tools.local = '{"mine": 1}'
        run = self.to_build()
        self.tools.local = '{"hooks": {}}'
        self.finish_agent(run, run.step_agent, "build")
        self.assertEqual(self.tools.befores, ['{"mine": 1}'] * 3)
        self.assertEqual(self.tools.bases["ws-fd420d-de-1"], "main")
        self.assertEqual([e["type"] for e in self.engine.store.events(run)].count("settings_restored"), 1)

    def test_a_failed_start_keeps_what_was_there_before_any_agent(self):
        self.tools.local, self.tools.start_fails = '{"mine": 1}', True
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source)
        self.assertEqual(run.stands, "stop")
        kept = self.engine.store.read("local-settings.json")[run.worktree]
        self.assertEqual(kept, {"before": '{"mine": 1}', "wrote": '{"by": "workshop"}'})
        self.tools.start_fails = False
        run = self.engine.resume(run)
        self.assertEqual((run.stands, self.tools.befores), ("working", ['{"mine": 1}', '{"mine": 1}']))
        self.assertNotIn("settings_restored", [e["type"] for e in self.engine.store.events(run)])

    def test_a_fresh_steps_servers_reach_its_agent(self):
        pipeline = to_draft()
        next(s for s in pipeline["steps"] if s["id"] == "ai-review")["mcp"] = ["local"]
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.finish_agent(run, run.step_agent, "build")
        self.assertEqual((self.tools.servers["ws-fd420d-de-1"], self.tools.servers["ws-fd420d-de-1-ai-review-1"]), ([], ["local"]))


class Quarantine(Case):
    """A work item quarantined after three failed runs in a row."""

    def setUp(self):
        self.limit = 3
        super().setUp()
        self.source = FakeWorkItems()
        self.source.label, self.source.labelled = "ai", self.source.tags

    def fresh_engine(self):
        return Engine(self.tools, Store(self.root / "state"), lambda run: self.source, self.throttle, lambda: self.now, quarantine_after=lambda run: self.limit)

    def fail(self, restart=True):
        steps = [{"id": "tasks", "kind": "agent", "prompt": "tasks.md"}]
        run = self.engine.start("repo", "DE-1", self.root, "main", {"name": "x", "steps": steps}, self.source, restart=restart)
        return self.park_gone(run)

    def park_again(self, run):
        return self.park_gone(self.engine.resume(run))

    def events(self, kind):
        return [e for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def notices(self):
        return self.tools.notes.count("Workshop: DE-1 quarantined")

    def test_the_third_failure_in_a_row_labels_the_work_item_and_tells_you_once(self):
        self.fail(restart=False)
        self.fail()
        self.assertEqual((self.source.tags, self.notices()), ([], 0))
        run = self.fail()
        self.assertEqual((self.source.tags, self.notices()), (["ai-quarantined"], 1))
        [event] = self.events("quarantined")
        self.assertEqual((event["runs"], len(event["reasons"])), (3, 3))
        self.assertIn("Remove the ai-quarantined label", self.tools.bodies[self.tools.notes.index("Workshop: DE-1 quarantined")])
        self.park_again(run)
        self.assertEqual((len(self.events("quarantined")), self.notices()), (1, 1))

    def test_dropping_the_run_that_tripped_it_lifts_it_and_the_earlier_failures_still_count(self):
        self.fail(restart=False)
        self.fail()
        self.engine.drop(self.fail())
        self.assertEqual(self.source.tags, [])
        self.assertEqual([e["reason"] for e in self.events("released")], ["You dropped the run."])
        self.fail()
        self.assertEqual(self.source.tags, ["ai-quarantined"])

    def test_a_run_that_finishes_after_all_lifts_it(self):
        self.fail(restart=False)
        self.fail()
        run = self.engine.resume(self.fail())
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks")
        self.assertEqual((run.stands, self.source.tags), ("finished", []))
        self.assertEqual([e["reason"] for e in self.events("released")], ["The run finished."])

    def test_once_you_take_the_label_off_the_count_starts_again(self):
        self.fail(restart=False)
        self.fail()
        run = self.fail()
        self.source.tags.clear()
        self.engine.drop(run)
        self.fail()
        self.assertEqual((self.source.tags, self.events("released"), len(self.events("quarantined"))), ([], [], 1))

    def test_a_work_item_workshop_drops_as_closed_counts(self):
        self.limit = 1
        self.source.is_closed = True
        steps = [{"id": "tasks", "kind": "agent", "prompt": "tasks.md"}]
        self.engine.start("repo", "DE-1", self.root, "main", {"name": "x", "steps": steps}, self.source)
        self.assertEqual(self.source.tags, ["ai-quarantined"])

    def reject(self, restart=True):
        steps = [{"id": "approve", "kind": "gate", "report": "approve"}]
        run = self.engine.start("repo", "DE-1", self.root, "main", {"name": "x", "steps": steps}, self.source, restart=restart)
        return self.engine.reject(run, "no")

    def test_your_reject_at_a_gate_with_nowhere_to_go_doesnt_count(self):
        self.limit = 1
        self.assertEqual(self.reject(restart=False).stands, "stop")
        self.assertEqual((self.source.tags, self.events("quarantined")), ([], []))

    def test_your_reject_in_the_run_that_tripped_it_leaves_it_quarantined(self):
        self.limit = 1
        steps = [{"id": "tasks", "kind": "agent", "prompt": "tasks.md"}, {"id": "approve", "kind": "gate", "report": "approve"}]
        run = self.engine.start("repo", "DE-1", self.root, "main", {"name": "x", "steps": steps}, self.source)
        run = self.engine.resume(self.park_gone(run))
        run = self.engine.reject(self.finish_agent(run, run.step_agent or run.agent, "tasks"), "no")
        self.assertEqual((run.stands, self.source.tags, self.events("released")), ("stop", ["ai-quarantined"], []))

    def test_a_label_that_cant_be_added_is_tried_again_at_the_next_stop(self):
        self.limit = 1
        with mock.patch.object(self.source, "tag", side_effect=ToolError("no answer")):
            run = self.fail(restart=False)
        self.assertEqual((run.stands, self.events("quarantined"), self.notices()), ("stop", [], 0))
        self.assertEqual([e["reason"] for e in self.events("check_failed")], ["quarantine: no answer"])
        self.park_again(run)
        self.assertEqual(self.source.tags, ["ai-quarantined"])

    def test_0_never_quarantines(self):
        self.limit = 0
        for restart in (False, True, True, True):
            self.fail(restart=restart)
        self.assertEqual((self.source.tags, self.events("quarantined")), ([], []))

if __name__ == "__main__":
    unittest.main()
