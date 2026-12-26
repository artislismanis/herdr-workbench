"""The lead drafts follow-up work items from the non-blocking findings of a merged run, and files only the ones the person picks."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cli_patch import cli_patch  # noqa: E402
from fakes import FakeThrottle, FakeTools, to_draft  # noqa: E402

from workshop import tick  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.launch import source_for  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import Tools  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]
DOCS = PLUGIN.parents[1] / "docs" / "reference"
TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
HOME = "/home/alice"
HOME_PATH = f"{HOME}/projects/notes/todo.txt"
EMAIL = "alice.smith@acme-corp.io"

# A stand-in for `gh`. It answers a read of the repo, with the visibility in FAKE_GH_VISIBILITY, and the issue calls a GitHub tracker makes. It logs each call to FAKE_GH_LOG.
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
public = os.environ.get("FAKE_GH_VISIBILITY", "PRIVATE") == "PUBLIC"
repo = {"visibility": "PUBLIC" if public else "PRIVATE", "isPrivate": not public, "private": not public, "owner": {"login": "acme"}, "name": "repo", "nameWithOwner": "acme/repo", "full_name": "acme/repo", "url": "https://github.com/acme/repo"}
with open(os.environ["FAKE_GH_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
def out(value):
    for flag in ("--jq", "-q"):
        if flag in args:
            for part in args[args.index(flag) + 1].strip().lstrip(".").split("."):
                if part:
                    value = value[part]
    if "-i" in args:
        print("HTTP/2.0 200 OK\nEtag: W/\"1\"\n")
    print(value if isinstance(value, str) else json.dumps(value))
    sys.exit(0)
if args[:2] == ["repo", "view"]:
    fields = args[args.index("--json") + 1].split(",") if "--json" in args else list(repo)
    out({f: repo.get(f) for f in fields})
if args[:2] == ["issue", "list"]:
    out([] if "--label" in args else [{"number": 5, "title": "Old bug", "labels": [], "url": "https://github.com/acme/repo/issues/5", "state": "OPEN", "body": "The export drops rows."}])
if args[:2] == ["issue", "create"]:
    out("https://github.com/acme/repo/issues/99")
if args[:2] == ["issue", "view"]:
    out({"number": int(args[2]), "title": "Old bug", "state": "OPEN", "body": "", "labels": [], "url": "https://github.com/acme/repo/issues/" + args[2]})
if args[:2] == ["label", "create"]:
    out("")
if args[:1] == ["api"] and any(a.partition("?")[0].rstrip("/").endswith("/issues") for a in args):
    if not any(a in args for a in ("-f", "-F", "--field", "--raw-field", "--input", "POST")):
        out([{"number": 5, "title": "Old bug", "labels": [], "html_url": "https://github.com/acme/repo/issues/5", "state": "open"}])
    out({"number": 99, "html_url": "https://github.com/acme/repo/issues/99", "url": "https://api.github.com/repos/acme/repo/issues/99"})
if args[:1] == ["api"] and any(a.lstrip("/").startswith("repos/") for a in args):
    out(repo | {"visibility": repo["visibility"].lower()})
sys.stderr.write("fake gh: unsupported " + " ".join(args) + "\n")
sys.exit(1)
'''


KNOWN = set("""
_local absent advisors against_base agent_status ahead ahead_count ancestor answer_thread answered_threads api_error api_failed approvers ask_copilot
asked at_work back_to_board background base_tree bases batched befores begin_tick behind behind_pr blocked blocked_start boards branch_kept
branch_secrets busy changed changed_lines changed_since changes check_changes check_edits check_files checks ci ci_head ci_started ci_status claude
close_pane close_workspace closed closed_workspaces commands comments_said commit_all commit_fails commits conflict contains conversation copilot
copilot_asked copilot_on copilot_reviewed copilot_threads counted create_pr created current_branch cut_off dead denied diff discard edit_pr
edit_pr_body edited_checks edited_files edited_under edits efforts envs file_at files_at files_on_disk find_pr focus focused follow_pr followed
force_push fork_point has_branch head heads health held hidden_calls hidden_refused hidden_touched identity identity_ok ignored ignored_paths
in_branch in_merge in_the_way keep_settings kept kept_edits kept_launches kind kinds laid launches lay_fails lay_tree left left_running limits lines
linked listed_at load_threads local local_settings lost made made_here mark mark_draft mark_ready marked marks merge_fails merge_in mergeable merging
missing models move_onto notes notify nudge nudges on_pr open_already open_review own own_changes own_commits pane_agent_active pane_alive pane_text
panes parented parents patch point_review pr pr_context pr_state pr_worktree prompt prompts proof_snapshot proof_trees push pushes reached reaches
read_file read_token read_watched reads redacted refused reloads remote_tip remove_fails remove_scratchpad remove_worktree removed replace_notes
replies required required_checks rerequest rerequested rerun_checks reruns reset_onto resets restore_settings retarget review_notes review_open
reviews reviews_said root rule_changes rules running same_work scratchpads scratchpads_in_use screen screens secret_checks secrets secrets_committed
servers silent since snapshot snapshots spent split stale stale_below standing start_agent start_ci start_command start_fails started statuses
stop_command stopped talk talks test_diff test_diffs test_edits threads_loaded threads_said timeline timeline_events tip tips title touched
touched_between touched_files tracked tracked_changes tree ttls unanswered undo unpushed unresolved unresolved_hosts update_branch with_files work
workspace worktree worktrees
""".split())  # what the fake tools held before this feature


class Tools_(FakeTools):
    """The fake tools, except that a method new since this feature goes to the real tools. A read of a repo's visibility then reaches the stand-in `gh`, whatever its name."""

    def __init__(self, root):
        super().__init__(root)
        self._real = Tools()

    def __getattribute__(self, name):
        if not name.startswith("_") and name not in KNOWN:
            real = object.__getattribute__(self, "_real")
            if callable(getattr(type(real), name, None)):
                return getattr(real, name)
        return super().__getattribute__(name)


class Throttle(FakeThrottle):
    def hold_new(self, running):
        return ""


def stamp(seconds):
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def toml(value):
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k} = {toml(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(toml(v) for v in value) + "]"
    return json.dumps(value)


def draft(finding, title, duplicate="", **more):
    return {"finding": finding, "title": title, "problem": f"Problem of {title}.", "where": "workshop/thing.py:12", "fix": f"Fix of {title}.", "test": f"Test of {title}.", "size": "S", "risk": "low", "duplicate": duplicate, **more}


TWO = [draft("F1", "Back off the retry loop"), draft("security:F1", "Stop logging request headers")]


class FollowUps(unittest.TestCase):
    NAME = "repo"
    VISIBILITY = "PRIVATE"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = time.time()
        self.tools = Tools_(self.root)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "origin", f"https://github.com/acme/{self.NAME}.git"], check=True)
        self.inbox = self.root / "intents"
        self.inbox.mkdir()
        (self.inbox / "old-bug.md").write_text("# Old bug\n\nThe export drops rows.\n", encoding="utf-8")
        bin_ = self.root / "bin"
        bin_.mkdir()
        (bin_ / "gh").write_text(FAKE_GH, encoding="utf-8")
        (bin_ / "gh").chmod(0o755)
        self.gh_log = self.root / "gh.log"
        self.gh_log.touch()
        env = mock.patch.dict(os.environ, {"PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_VISIBILITY": self.VISIBILITY, "FAKE_GH_LOG": str(self.gh_log), "WORKSHOP_CONFIG": str(self.root / "config.toml"), "XDG_STATE_HOME": str(self.root / "xdg")})
        env.start()
        self.addCleanup(env.stop)
        self.lead = {}
        self.table = {"source": "markdown", "intents": str(self.inbox), "path": str(self.repo)}
        self.engine = Engine(self.tools, Store(self.root / "xdg" / "workshop"), lambda run: source_for(self.cfg)(run), Throttle(), lambda: self.now)

    @property
    def cfg(self):
        return {"repos": {self.NAME: self.table}, "max_active": 0, **({"lead": self.lead} if self.lead else {})}

    def write_config(self):
        lines = ["max_active = 0", f"[repos.{self.NAME}]", *(f"{name} = {toml(value)}" for name, value in self.table.items())]
        if self.lead:
            lines += ["[lead]", *(f"{name} = {toml(value)}" for name, value in self.lead.items())]
        (self.root / "config.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def tick(self, *replies):
        """One tick, with the replies the model gives. It returns the model calls the tick made."""
        self.tools.replies[:] = [json.dumps(r) if isinstance(r, dict) else r for r in replies]
        before = len(self.tools.asked)
        tick.tick(self.engine, self.cfg)
        return self.tools.asked[before:]

    def first_tick(self):
        """The feature's first run, before any merge it should look at."""
        self.assertEqual(self.tick(), [])
        self.now += 120

    def merged(self, key="DE-1", findings=None, at=None):
        """A run whose PR merged, with the findings its reviews left, logged as a merge logs it."""
        at = at if at is not None else self.now - 60
        run = Run(repo=self.NAME, key=key, repo_path=str(self.repo), base="main", pipeline=to_draft(), pr=f"https://github.com/acme/{self.NAME}/pull/{len(self.engine.store.all()) + 1}", stands="finished", landed="merged", merged_by="someone")
        run.step = len(run.pipeline["steps"]) - 1
        self.engine.store.save(run)
        folder = self.engine.store.files(run)
        ledger = findings if findings is not None else self.two_findings()
        (folder / "findings.json").write_text(json.dumps(ledger, indent=2), encoding="utf-8")
        for step in ("ai-review", "security"):
            listed = "\n".join(f"### {e['id']} (workshop/thing.py:12) {e['kind']}: {e['summary']}\n\n{e['summary']} More on it here.\n" for e in ledger.values() if e["step"] == step)
            (folder / f"{step}.md").write_text(f"## Findings\n\n{listed}\nVERDICT: PASS\n", encoding="utf-8")
        lines = [{"at": stamp(at), "type": "merged", "repo": self.NAME, "key": key, "by": "someone", "approved": True, "head": "abc", "merged_at": at, "ready_at": at - 600, "commit": "def", "changed": 10}, {"at": stamp(at), "type": "landed", "repo": self.NAME, "key": key, "state": "merged"}]
        with (self.engine.store.root / "events.jsonl").open("a", encoding="utf-8") as log:
            log.writelines(json.dumps(line) + "\n" for line in lines)
        return run

    @staticmethod
    def finding(id, kind, summary, step="ai-review", outcome=None):
        return {"id": id, "kind": kind, "summary": summary, "files": ["workshop/thing.py"], "step": step, "round": 1, "model": "m", "outcome": outcome or ("open" if kind == "pre-existing" else "accepted"), "reason": "passed", "settled": 1, "tree": "t", "logged": True}

    def two_findings(self):
        return {"F1": self.finding("F1", "note", "The retry loop never backs off."), "security:F1": self.finding("F1", "pre-existing", "The log prints the request headers.", step="security")}

    def cli(self, *words):
        self.write_config()
        out, err = io.StringIO(), io.StringIO()
        with cli_patch("Engine", return_value=self.engine), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(words))
        return code, out.getvalue(), err.getvalue()

    def groups(self):
        code, out, err = self.cli("follow-ups", "--json")
        self.assertEqual(code, 0, err)
        found = json.loads(out)
        if isinstance(found, dict):
            found = next((value for value in found.values() if isinstance(value, list)), [])
        return found

    def all_drafts(self):
        return [d for g in self.groups() for d in g["drafts"]]

    def drafts(self, key="DE-1"):
        return [d for g in self.groups() if g["key"] == key and g["repo"] == self.NAME for d in g["drafts"]]

    def waiting(self, key="DE-1"):
        return [d for d in self.drafts(key) if d["state"] == "waiting"]

    def number(self, finding):
        return next(d["number"] for d in self.drafts() if d["finding"] == finding)

    def work_items(self):
        """Every work item file in the inbox, wherever it sits."""
        return sorted(p.relative_to(self.inbox).as_posix() for p in self.inbox.rglob("*.md"))

    def ready(self):
        return sorted(p.stem for p in self.inbox.glob("*.md"))

    def drafted(self, *drafts):
        """One merged run with two non-blocking findings, and the reply to the drafting call."""
        self.first_tick()
        self.merged()
        return self.tick({"drafts": list(drafts or TWO)})

    def gh_calls(self):
        return [json.loads(line) for line in self.gh_log.read_text(encoding="utf-8").splitlines()]


class OneGroup(FollowUps):
    """Done line 1."""

    def test_two_findings_of_one_merged_run_make_one_group_of_two_drafts(self):
        asked = self.drafted()
        self.assertEqual(len(asked), 1)
        groups = [g for g in self.groups() if g["drafts"]]
        self.assertEqual([(g["repo"], g["key"]) for g in groups], [(self.NAME, "DE-1")])
        self.assertEqual(sorted(d["finding"] for d in groups[0]["drafts"]), ["F1", "security:F1"])
        self.assertEqual({d["state"] for d in groups[0]["drafts"]}, {"waiting"})
        self.assertEqual(len({d["number"] for d in groups[0]["drafts"]}), 2)


class Contents(FollowUps):
    """Done line 2."""

    def test_each_draft_holds_its_title_problem_fix_test_size_and_place(self):
        self.drafted(draft("F1", "Back off the retry loop", size="M"), draft("security:F1", "Stop logging request headers", where=""))
        by = {d["finding"]: d for d in self.drafts()}
        one = by["F1"]
        self.assertEqual((one["title"], one["problem"], one["where"], one["fix"], one["test"], one["size"]), ("Back off the retry loop", "Problem of Back off the retry loop.", "workshop/thing.py:12", "Fix of Back off the retry loop.", "Test of Back off the retry loop.", "M"))
        self.assertEqual((by["security:F1"]["size"], by["security:F1"]["fix"]), ("S", "Fix of Stop logging request headers."))

    def test_a_filed_work_item_holds_the_draft(self):
        self.drafted()
        before = self.work_items()
        code, _, err = self.cli("follow-ups", "file", str(self.number("F1")))
        self.assertEqual(code, 0, err)
        [made] = [t for t in self.work_items() if t not in before]
        text = (self.inbox / made).read_text(encoding="utf-8")
        for part in ("Back off the retry loop", "Problem of Back off the retry loop.", "workshop/thing.py:12", "Fix of Back off the retry loop.", "Test of Back off the retry loop."):
            self.assertIn(part, text)


class FileOne(FollowUps):
    """Done line 3."""

    def test_filing_one_makes_one_work_item_and_the_other_keeps_waiting(self):
        self.drafted()
        before = self.work_items()
        code, _, err = self.cli("follow-ups", "file", str(self.number("F1")))
        self.assertEqual(code, 0, err)
        self.assertEqual(len([t for t in self.work_items() if t not in before]), 1)
        by = {d["finding"]: d for d in self.drafts()}
        self.assertEqual(by["F1"]["state"], "filed")
        self.assertTrue(by["F1"].get("work_item"))
        self.assertEqual(by["security:F1"]["state"], "waiting")

    def test_skipping_one_files_nothing_and_the_other_keeps_waiting(self):
        self.drafted()
        before = self.work_items()
        code, _, err = self.cli("follow-ups", "skip", str(self.number("F1")))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.work_items(), before)
        by = {d["finding"]: d for d in self.drafts()}
        self.assertEqual((by["F1"]["state"], by["security:F1"]["state"]), ("skipped", "waiting"))


class NotQueued(FollowUps):
    """Done line 4."""

    def test_in_a_markdown_inbox_the_work_item_goes_to_held(self):
        self.drafted()
        ready = self.ready()
        code, _, err = self.cli("follow-ups", "file", str(self.number("F1")))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.ready(), ready)
        self.assertEqual(len(list((self.inbox / "held").glob("*.md"))), 1)

    def test_a_github_issue_is_filed_without_the_delivery_label(self):
        self.table = {"source": "github", "path": str(self.repo), "label": "ai"}
        self.drafted()
        self.gh_log.write_text("", encoding="utf-8")
        code, _, err = self.cli("follow-ups", "file", str(self.number("F1")))
        self.assertEqual(code, 0, err)
        calls = self.gh_calls()
        made = [c for c in calls if c[:2] == ["issue", "create"] or c[:1] == ["api"] and any(a.rstrip("/").endswith("/issues") for a in c)]
        self.assertEqual(len(made), 1, calls)
        for call in calls:
            words = " ".join(call)
            self.assertNotRegex(words, r"(--label|--add-label|-l)[ =]ai(?![\w-])", call)
            self.assertNotRegex(words, r"labels(\[\])?=ai(?![\w-])", call)


class Duplicates(FollowUps):
    """Done line 5."""

    def test_a_draft_that_repeats_an_open_work_item_is_left_out(self):
        self.drafted(draft("F1", "Back off the retry loop", duplicate="old-bug"), TWO[1])
        self.assertEqual([d["finding"] for d in self.waiting()], ["security:F1"])

    def test_a_draft_naming_a_work_item_that_isnt_open_is_still_offered(self):
        self.drafted(draft("F1", "Back off the retry loop", duplicate="no-such-ticket"), TWO[1])
        self.assertEqual(sorted(d["finding"] for d in self.waiting()), ["F1", "security:F1"])


class Unreadable(FollowUps):
    """Done line 6."""

    def test_no_drafts_while_a_work_item_source_cant_be_read(self):
        second = self.root / "more-intents"
        self.table = {"path": str(self.repo), "sources": [{"provider": "markdown", "intents": str(self.inbox), "prefix": "a"}, {"provider": "markdown", "intents": str(second), "prefix": "b"}]}
        self.first_tick()
        self.merged("a:DE-1")
        self.assertEqual(self.tick({"drafts": TWO}), [])
        self.assertEqual(self.all_drafts(), [])
        second.mkdir()
        self.now += 24 * 60 * 60  # past any wait after a failed read
        self.assertEqual(len(self.tick({"drafts": TWO})), 1)  # once every source reads, it drafts


class Once(FollowUps):
    """Done line 7."""

    def test_a_second_tick_drafts_nothing_more(self):
        self.drafted()
        self.now += 600
        self.assertEqual(self.tick({"drafts": [draft("F1", "Back off the retry loop again")]}), [])
        self.assertEqual(sorted(d["finding"] for d in self.drafts()), ["F1", "security:F1"])

    def test_filing_the_same_number_twice_files_one_work_item(self):
        self.drafted()
        before = self.work_items()
        number = self.number("F1")
        self.cli("follow-ups", "file", str(number))
        self.cli("follow-ups", "file", str(number))
        self.assertEqual(len([t for t in self.work_items() if t not in before]), 1)

    def test_a_skipped_draft_never_comes_back(self):
        self.drafted()
        code, _, err = self.cli("follow-ups", "skip", str(self.number("F1")))
        self.assertEqual(code, 0, err)
        self.now += 600
        self.tick({"drafts": [draft("F1", "Again")]})
        self.assertNotIn("F1", [d["finding"] for d in self.waiting()])


class Privacy(FollowUps):
    """Done line 8."""

    NAME = "pub"
    VISIBILITY = "PUBLIC"

    def setUp(self):
        super().setUp()
        home = mock.patch.dict(os.environ, {"HOME": HOME})  # so a path under the home folder is one under this one too
        home.start()
        self.addCleanup(home.stop)

    def refused_for(self, field, detail):
        self.drafted(draft("F1", "Back off the retry loop", **{field: f"See {detail} for it."}), TWO[1])
        before = self.work_items()
        self.cli("follow-ups", "file", str(self.number("F1")))
        said = f"gh calls: {self.gh_calls()}"
        self.assertEqual(self.work_items(), before, said)
        [one] = [d for d in self.drafts() if d["finding"] == "F1"]
        self.assertEqual(one["state"], "refused", said)
        self.assertTrue(str(one.get("why", "")).strip(), said)

    def test_a_token_is_never_filed_on_a_public_repo(self):
        self.refused_for("fix", TOKEN)

    def test_a_path_under_home_is_never_filed_on_a_public_repo(self):
        self.refused_for("problem", HOME_PATH)

    def test_an_email_is_never_filed_on_a_public_repo(self):
        self.refused_for("test", EMAIL)

    def test_a_clean_draft_is_filed_on_a_public_repo(self):
        self.drafted()
        before = self.work_items()
        code, _, err = self.cli("follow-ups", "file", str(self.number("F1")))
        self.assertEqual(code, 0, err)
        self.assertEqual(len([t for t in self.work_items() if t not in before]), 1)

    def test_the_same_draft_is_filed_on_a_private_repo(self):
        os.environ["FAKE_GH_VISIBILITY"] = "PRIVATE"
        self.drafted(draft("F1", "Back off the retry loop", problem=f"See {HOME_PATH}, from {EMAIL}."), TWO[1])
        before = self.work_items()
        code, _, err = self.cli("follow-ups", "file", str(self.number("F1")))
        self.assertEqual(code, 0, err)
        self.assertEqual(len([t for t in self.work_items() if t not in before]), 1)
        self.assertEqual([d["state"] for d in self.drafts() if d["finding"] == "F1"], ["filed"])


class BeforeFirstRun(FollowUps):
    """Done line 9."""

    def test_a_run_merged_before_the_feature_first_ran_gives_no_drafts(self):
        self.merged(at=self.now - 3600)
        self.tick({"drafts": TWO})
        self.now += 120
        self.tick({"drafts": TWO})
        self.assertEqual(self.tools.asked, [])
        self.assertEqual(self.all_drafts(), [])

    def test_a_run_merged_after_it_does(self):
        self.drafted()
        self.assertEqual(len(self.waiting()), 2)


class Spend(FollowUps):
    """Done line 10."""

    def test_no_drafting_call_with_the_lead_off(self):
        self.lead = {"enabled": False}
        self.first_tick()
        self.merged()
        self.assertEqual(self.tick({"drafts": TWO}), [])
        self.assertEqual(self.all_drafts(), [])

    def test_no_drafting_call_once_the_days_spend_reaches_the_cap(self):
        self.lead = {"daily_usd": 0.05}  # what one call costs with the fake tools
        self.first_tick()
        self.merged("DE-1")
        self.assertEqual(len(self.tick({"drafts": TWO})), 1)
        self.now += 120
        self.merged("DE-2", at=self.now - 30)
        self.assertEqual(self.tick({"drafts": TWO}), [])
        self.assertEqual(self.drafts("DE-2"), [])


class Status(FollowUps):
    """Done line 11."""

    def counted(self):
        code, out, err = self.cli("status")
        self.assertEqual(code, 0, err)
        return [line for line in out.splitlines() if re.search(r"(?i)follow-ups?", line)]

    def test_status_counts_the_drafts_that_wait(self):
        self.assertEqual(self.counted(), [])
        self.drafted()
        [line] = self.counted()
        self.assertRegex(line, r"\b2\b")
        self.cli("follow-ups", "skip", str(self.number("F1")))
        [line] = self.counted()
        self.assertRegex(line, r"\b1\b")


class LeadChat(unittest.TestCase):
    """Done line 12."""

    def test_the_lead_tab_asks_one_multi_select_and_files_what_is_picked(self):
        text = (PLUGIN / "lead-chat.md").read_text(encoding="utf-8")
        self.assertIn("workshop follow-ups file", text)
        self.assertRegex(text, r"(?i)multi[- ]?select")


class Docs(unittest.TestCase):
    """Done line 13."""

    def read(self, name):
        return (DOCS / name).read_text(encoding="utf-8")

    def test_the_reference_pages_name_the_command(self):
        self.assertIn("workshop follow-ups", self.read("commands.md"))
        self.assertRegex(self.read("operator.md"), r"(?i)follow-up")

    def test_the_pre_existing_row_no_longer_says_workshop_files_no_work_item(self):
        [row] = [line for line in self.read("pipelines.md").splitlines() if line.startswith("| `pre-existing` |")]
        self.assertNotIn("workshop files no work item for it itself", row)


if __name__ == "__main__":
    unittest.main()
