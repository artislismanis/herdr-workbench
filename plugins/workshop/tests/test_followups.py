import isolation  # noqa: F401
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case, to_draft  # noqa: E402

from workshop import findings, followups  # noqa: E402
from workshop.__main__ import show_status  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import Item  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tick import ask_lead, consult_lead  # noqa: E402

CFG = {"repos": {"repo": {"source": "github", "path": "."}}}


def draft(finding, **more):
    return {"finding": finding, "title": f"Fix {finding}", "problem": "It breaks.", "where": "a.py:3", "fix": "Change it.", "test": "test_it", "size": "S", "duplicate": ""} | more


TWO = {"drafts": [draft("1"), draft("2")]}


class Tracker:
    def __init__(self, open_=()):
        self.open = list(open_)

    def __call__(self, name, repo, jira):
        return self

    def backlog(self):
        return [Item(key, f"Ticket {key}", [], False, "") for key in self.open]



class Followups(Case):
    def setUp(self):
        super().setUp()
        self.store = self.engine.store
        self.tracker = Tracker()
        for patch in (mock.patch.object(followups, "make_source", self.tracker),):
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


    def test_a_filed_draft_gets_its_size_and_a_read_risk(self):
        self.merged()
        self.tick(TWO)
        tickets = mock.Mock()
        tickets.hand_on_new.return_value = "DE-9"
        with mock.patch.object(followups, "make_source", return_value=tickets):
            followups.decide(self.engine, {"repos": {"repo": {"path": str(self.root)}}}, "file", ["1"])
        self.assertEqual(tickets.hand_on_new.call_args.kwargs["labels"], ["size-s", "risk-low"])
        self.assertEqual([(e["step"], e["check"]) for e in self.store.history() if e["type"] == "spent" and e["step"] == "risk"], [("risk", True)])

    def test_a_second_tick_drafts_nothing_new(self):
        self.merged()
        self.tick(TWO)
        self.tick(TWO)
        self.assertEqual(len(self.tools.asked), 1)
        self.assertEqual(len(self.listing()[0]["drafts"]), 2)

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


    def test_status_counts_the_drafts_that_wait(self):
        self.merged()
        self.tick(TWO)
        state = followups.read_state(self.engine)
        state["drafts"][0]["state"] = "skipped"
        self.store.write(followups.STATE, state)
        self.throttle.hold_new = lambda active: ""
        with redirect_stdout(io.StringIO()) as out, mock.patch("workshop.__main__.your_pile", return_value=""):
            show_status(self.engine, {"repos": {}})
        self.assertIn("drafted follow-up tickets: 1", out.getvalue())



if __name__ == "__main__":
    unittest.main()
