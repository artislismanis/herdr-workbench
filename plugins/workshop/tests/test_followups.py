import isolation  # noqa: F401
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case, to_draft  # noqa: E402

from workshop import findings, followups, sources  # noqa: E402
from workshop.__main__ import show_status  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import GitHubSource, Item, MarkdownSource  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tick import ask_lead, consult_lead  # noqa: E402

CFG = {"repos": {"repo": {"source": "github", "path": "."}}}


def draft(finding, **more):
    return {"finding": finding, "title": f"Fix {finding}", "problem": "It breaks.", "where": "a.py:3", "fix": "Change it.", "test": "test_it", "size": "S", "duplicate": ""} | more


TWO = {"drafts": [draft("1"), draft("2")]}


class Tracker:
    def __init__(self, open_=()):
        self.open, self.filed, self.failed = list(open_), [], {}

    def __call__(self, name, repo, jira):
        return self

    def backlog(self):
        return [Item(key, f"Ticket {key}", [], False, "") for key in self.open]

    def hand_on_new(self, origin, repo, title, what, drop, **fields):
        self.filed.append((origin, title, what, drop, fields))
        return f"DE-{100 + len(self.filed)}"


class Followups(Case):
    def setUp(self):
        super().setUp()
        self.store = self.engine.store
        self.tracker = Tracker()
        for patch in (mock.patch.object(followups, "make_source", self.tracker), mock.patch.object(followups, "run_json", lambda *a, **k: {"visibility": "PRIVATE"})):
            patch.start()
            self.addCleanup(patch.stop)
        self.store.write(followups.STATE, {"since": "2000-01-01T00:00:00Z"})

    def merged(self, key="DE-1", ledger=None):
        run = Run(repo="repo", key=key, repo_path=str(self.root), base="main", pipeline=to_draft(), merged_by="someone")
        self.store.save(run)
        found = ledger or {"1": ("note", "accepted"), "2": ("pre-existing", "open")}
        findings.save(self.store.files(run) / findings.FILE, {k: {"id": k, "kind": kind, "summary": f"Finding {k}", "files": [], "step": "ai-review", "round": 1, "model": "", "outcome": out, "reason": "", "settled": 1, "tree": "", "logged": True} for k, (kind, out) in found.items()})
        self.store.event(run, "merged", by="someone", approved=True)
        return run

    def tick(self, *replies, cfg=CFG):
        self.tools.replies.extend(json.dumps(r) for r in replies)
        done = consult_lead(self.engine, cfg)
        ask_lead(self.engine, cfg, done)
        return done

    def listing(self):
        out = io.StringIO()
        with redirect_stdout(out):
            print(followups.show(self.engine, True))
        return json.loads(out.getvalue())

    def test_two_findings_of_a_merged_run_make_one_group_of_two_drafts(self):
        self.merged()
        self.tick(TWO)
        (group,) = self.listing()
        self.assertEqual((group["repo"], group["key"], [d["number"] for d in group["drafts"]]), ("repo", "DE-1", [1, 2]))
        first = group["drafts"][0]
        self.assertEqual({k: first[k] for k in ("finding", "title", "problem", "where", "fix", "test", "size", "state", "source")}, {"finding": "1", "title": "Fix 1", "problem": "It breaks.", "where": "a.py:3", "fix": "Change it.", "test": "test_it", "size": "S", "state": "waiting", "source": "ai-review"})
        self.assertEqual(self.tools.asked[0]["tags"], {"repo": "repo", "ticket": "DE-1", "step": "follow-ups"})

    def test_filing_one_files_one_unqueued_ticket_and_the_other_waits(self):
        self.merged()
        self.tick(TWO)
        said = followups.decide(self.engine, CFG, "file", ["1"])
        self.assertEqual(len(self.tracker.filed), 1)
        origin, title, what, drop, fields = self.tracker.filed[0]
        self.assertEqual((origin, title), ("DE-1", "Fix 1"))
        self.assertIn("a.py:3", what)
        self.assertIn("Change it.", what)
        self.assertIn("test_it", what)
        self.assertIn("filed as DE-101", said)
        self.assertEqual([d["state"] for d in self.listing()[0]["drafts"]], ["filed", "waiting"])
        followups.decide(self.engine, CFG, "file", ["1"])
        self.assertEqual(len(self.tracker.filed), 1)

    def test_a_skipped_draft_never_comes_back_and_a_second_tick_drafts_nothing_new(self):
        self.merged()
        self.tick(TWO)
        followups.decide(self.engine, CFG, "skip", ["2"])
        self.tick(TWO)
        self.assertEqual(len(self.tools.asked), 1)
        self.assertEqual([d["state"] for d in self.listing()[0]["drafts"]], ["waiting", "skipped"])
        self.assertIn("skipped", followups.decide(self.engine, CFG, "file", ["2"]))
        self.assertEqual(self.tracker.filed, [])

    def test_a_draft_that_repeats_an_open_ticket_is_left_out_but_an_unknown_key_is_offered(self):
        self.tracker.open = ["DE-9"]
        self.merged()
        self.tick({"drafts": [draft("1", duplicate="DE-9"), draft("2", duplicate="DE-77")]})
        self.assertEqual([d["finding"] for d in self.listing()[0]["drafts"]], ["2"])
        self.assertIn("DE-9", self.tools.asked[0]["prompt"])

    def test_a_finding_gets_one_draft_whatever_the_reply_says(self):
        self.merged()
        self.tick({"drafts": [draft("1"), draft("1", title="Again"), draft("9")]})
        self.assertEqual([d["title"] for d in self.listing()[0]["drafts"]], ["Fix 1"])

    def test_only_accepted_notes_and_open_pre_existing_findings_count(self):
        self.merged(ledger={"1": ("note", "fixed"), "2": ("blocking", "accepted"), "3": ("note", "accepted")})
        self.tick({"drafts": [draft("1"), draft("2"), draft("3")]})
        self.assertEqual([d["finding"] for d in self.listing()[0]["drafts"]], ["3"])

    def test_a_source_that_cant_be_read_costs_nothing_and_is_looked_at_again(self):
        self.merged()
        self.tracker.backlog = mock.Mock(side_effect=ToolError("gh is down"))
        self.tick(TWO)
        self.assertEqual((self.tools.asked, self.listing()), ([], []))
        self.tracker.backlog = Tracker().backlog
        self.tick(TWO)
        self.assertEqual(len(self.listing()[0]["drafts"]), 2)

    def test_a_run_that_merged_before_the_first_tick_gives_no_drafts(self):
        self.store.write(followups.STATE, {})
        self.merged()
        self.assertEqual([f for f in self.tick() if f[2] == "follow-ups"], [])
        self.assertIn("since", followups.read_state(self.engine))
        self.tick(TWO)
        self.assertEqual((self.tools.asked, self.listing()), ([], []))

    def test_no_call_is_made_when_the_lead_is_off_or_its_day_is_spent(self):
        self.merged()
        self.tick(TWO, cfg=CFG | {"lead": {"enabled": False}})
        self.assertEqual(self.tools.asked, [])
        self.tick(TWO, cfg=CFG | {"lead": {"daily_usd": 0}})
        self.assertEqual(self.tools.asked, [])
        self.tick(TWO)
        self.assertEqual(len(self.tools.asked), 1)

    def test_the_spend_counts_towards_the_lead_agents_day(self):
        self.merged()
        self.tick(TWO)
        spent = [e for e in self.store.history() if e["type"] == "spent"]
        self.assertEqual([e["step"] for e in spent], ["lead"])

    def test_a_public_repo_refuses_a_draft_with_a_private_detail_and_a_private_one_files_it(self):
        self.merged(ledger={"1": ("note", "accepted"), "2": ("note", "accepted"), "3": ("note", "accepted")})
        details = ("mail artis@example.com", "see /home/artis/code/x.py", "key ghp_" + "a1B2" * 9)
        self.tick({"drafts": [draft(str(n), problem=text) for n, text in enumerate(details, 1)]})
        run_json = mock.Mock(return_value={"visibility": "PUBLIC"})
        with mock.patch.object(followups, "run_json", run_json):
            said = followups.decide(self.engine, CFG, "file", ["1", "2", "3"])
        self.assertEqual(self.tracker.filed, [])
        self.assertEqual([d["state"] for d in self.listing()[0]["drafts"]], ["refused"] * 3)
        self.assertIn("an email address", said)
        self.assertIn("a path under the home folder", said)
        self.assertIn("a GitHub token", said)
        followups.decide(self.engine, CFG, "file", ["1"])  # the repo is private in setUp
        self.assertEqual(len(self.tracker.filed), 1)

    def test_status_counts_the_drafts_that_wait(self):
        self.merged()
        self.tick(TWO)
        followups.decide(self.engine, CFG, "skip", ["1"])
        self.throttle.hold_new = lambda active: ""
        with redirect_stdout(io.StringIO()) as out, mock.patch("workshop.__main__.your_pile", return_value=""):
            show_status(self.engine, {"repos": {}})
        self.assertIn("drafted follow-up tickets: 1", out.getvalue())

    def test_a_number_that_doesnt_exist_is_refused_before_anything_is_filed(self):
        self.merged()
        self.tick(TWO)
        with self.assertRaises(ToolError):
            followups.decide(self.engine, CFG, "file", ["1", "7"])
        self.assertEqual(self.tracker.filed, [])


class Backends(unittest.TestCase):
    def test_a_github_follow_up_has_no_delivery_label(self):
        calls = []

        def run(*argv, cwd=None):
            calls.append(argv)
            return "https://github.com/acme/repo/issues/42\n"

        with mock.patch.object(sources, "run", run), mock.patch.object(GitHubSource, "labels", lambda self, key: ["ai", "ai-claimed", "ai-prepared", "bug"]):
            key = GitHubSource(Path("."), "ai").hand_on_new("7", "", "Title", "Body", ["ai-prepared"])
        create = next(c for c in calls if c[:3] == ("gh", "issue", "create"))
        self.assertEqual((key, [create[i + 1] for i, a in enumerate(create) if a == "--label"]), ("42", ["bug"]))

    def test_a_markdown_follow_up_goes_to_held(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = MarkdownSource(Path(tmp))
            key = source.hand_on_new("one", "", "Fix it", "Body", [])
            self.assertEqual(([p.name for p in Path(tmp).glob("*.md")], source.triage()), ([], [key]))


if __name__ == "__main__":
    unittest.main()
