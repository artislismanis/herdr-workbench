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

from workshop import lead, reconcile, workstreams  # noqa: E402
from workshop.__main__ import show_status  # noqa: E402
from workshop.engine import RETRY_AFTER  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tick import consult_lead  # noqa: E402
from workshop.tools import UsageLimit  # noqa: E402

PR = "https://github.com/acme/repo/pull/1"
OLD = "Call `Table.load` to read it."
CFG = {"repos": {"repo": {"source": "github", "path": "."}}}
DEVIATION = {"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": "repo/DE-2", "quote": OLD, "change": "Call `Table.read`.", "entry": 1}]}


class Tracker:
    """Each ticket's text, and the notes added to it."""

    def __init__(self, bodies):
        self.bodies, self.notes = bodies, []

    def __call__(self, name, repo, jira):
        return self

    def body(self, key):
        return self.bodies[key]

    def note(self, key, origin, text):
        self.notes.append((key, origin, text))


class Reconcile(Case):
    def setUp(self):
        super().setUp()
        self.store = self.engine.store
        self.tracker = Tracker({"DE-2": f"Part two. {OLD}", "DE-3": "Part three builds the screen."})
        patch = mock.patch.object(reconcile, "make_source", self.tracker)
        patch.start()
        self.addCleanup(patch.stop)
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], "The design.")
        reconcile.write_state(self.engine, {"since": "2000-01-01T00:00:00Z"})

    def run_of(self, key, **fields):
        run = Run(repo="repo", key=key, repo_path=str(self.root), base="main", pipeline=to_draft(), pr=PR if key == "DE-1" else "", **fields)
        self.store.save(run)
        return run

    def merge(self, key="DE-1", reports=None):
        run = self.run_of(key, merged_by="someone")
        for name, text in (reports or {"implement.md": "## Others rely on\n\n`Table.read` reads it.\n"}).items():
            (self.store.files(run) / name).write_text(text, encoding="utf-8")
        self.store.event(run, "merged", by="someone", approved=True, commit="abc")
        return run

    def look(self, *replies):
        self.tools.replies.extend(json.dumps(r) if isinstance(r, dict) else r for r in replies)
        done = consult_lead(self.engine, CFG)
        for _, _, kind, found in done:
            if kind == "reconcile":
                reconcile.settle(self.engine, found)
        return done

    def log(self):
        return self.store.read("workstreams/repo--DE-1/record.json")["log"]

    def cards(self):
        return reconcile.read_state(self.engine).get("cards", [])

    def test_a_deviation_is_logged_and_only_the_sibling_that_quotes_it_gets_a_card(self):
        self.merge()
        self.look(DEVIATION)
        self.assertEqual([(e["ticket"], e["pr"], e["kind"], e["text"]) for e in self.log()], [("repo/DE-1", PR, "interface", "`Table.load` is now `Table.read`.")])
        self.assertEqual([(c["sibling"], c["entry"], c["state"]) for c in self.cards()], [("repo/DE-2", 0, "pending")])
        self.assertIn("Part three builds the screen.", self.tools.asked[0]["prompt"])
        self.assertEqual(self.tools.asked[0]["tools"], [])

    def test_a_merge_with_nothing_different_logs_nothing_and_isnt_asked_again(self):
        self.merge()
        self.look({"entries": [], "proposals": []})
        self.look()
        self.assertEqual((self.log(), self.cards(), len(self.tools.asked)), ([], [], 1))

    def test_a_proposal_that_cant_be_traced_is_dropped(self):
        self.merge()
        made_up = DEVIATION["proposals"][0] | {"quote": "Call `Table.fetch`."}
        elsewhere = DEVIATION["proposals"][0] | {"sibling": "repo/DE-9"}
        nameless = DEVIATION["proposals"][0] | {"entry": 2}
        spaced = DEVIATION["proposals"][0] | {"quote": "Call  `Table.load`\n to read it."}
        self.look({"entries": [{"kind": "interface", "text": "Renamed."}, {"kind": "style", "text": "Odd."}], "proposals": [made_up, elsewhere, nameless, spaced]})
        self.assertEqual(len(self.log()), 1)  # an entry of an unknown kind is never recorded
        self.assertEqual([c["quote"] for c in self.cards()], [OLD])

    def test_a_second_tick_after_the_same_merge_makes_no_second_call(self):
        self.merge()
        self.look(DEVIATION)
        self.look(DEVIATION)
        self.assertEqual((len(self.tools.asked), len(self.cards())), (1, 1))

    def test_a_merge_refused_by_the_usage_limit_is_looked_at_after_the_reset(self):
        self.merge()
        self.tools.replies.append(UsageLimit("limit", 5000.0))
        done = consult_lead(self.engine, CFG)
        reconcile.settle(self.engine, done[0][3])
        self.assertEqual(self.look(), [])  # still waiting for the reset
        self.now = 5000.0 + RETRY_AFTER + 1
        self.look(DEVIATION)
        self.assertEqual(len(self.cards()), 1)

    def test_a_failed_call_is_logged_and_not_made_again(self):
        self.merge()
        self.look("not json")
        self.look(DEVIATION)
        self.assertEqual((len(self.tools.asked), self.cards()), (1, []))
        self.assertIn("check_failed", [e["type"] for e in self.store.history()])

    def test_a_reply_with_odd_types_is_dropped_once_and_never_asked_again(self):
        self.merge()
        odd = {"entries": DEVIATION["entries"], "proposals": [DEVIATION["proposals"][0] | {"entry": [1]}, DEVIATION["proposals"][0] | {"sibling": ["repo/DE-2"]}]}
        self.look(odd)
        self.look(odd)
        self.assertEqual((len(self.tools.asked), len(self.log()), self.cards()), (1, 1, []))

    def test_a_sibling_read_that_fails_before_any_spend_is_tried_again_later(self):
        self.merge()
        real = self.tracker.body
        self.tracker.body = mock.Mock(side_effect=ToolError("gh: HTTP 502"))
        self.look(DEVIATION)
        self.assertEqual((len(self.tools.asked), self.cards()), (0, []))
        self.assertIn("check_failed", [e["type"] for e in self.store.history()])
        self.tracker.body = real
        self.look()  # waits out the put-off
        self.assertEqual(len(self.tools.asked), 0)
        self.now = self.now + RETRY_AFTER + 1
        self.look(DEVIATION)
        self.assertEqual(len(self.cards()), 1)

    def test_a_sibling_that_can_never_be_read_is_given_up_after_a_few_tries(self):
        self.merge()
        self.tracker.body = mock.Mock(side_effect=ToolError("gh: HTTP 404"))
        for _ in range(reconcile.TRIES + 1):
            self.look(DEVIATION)
            self.now = self.now + RETRY_AFTER + 1
        self.assertEqual(self.tracker.body.call_count, reconcile.TRIES)

    def test_nothing_is_asked_while_steps_are_held_or_the_day_is_spent(self):
        self.merge()
        self.throttle.held = "5h limit"
        self.look(DEVIATION)
        self.throttle.held = ""
        self.store.note("repo", "DE-1", "spent", step="reconcile", usd=6.0, turns=1, model="m", tokens_in=1, tokens_out=1, minutes=0.1)
        self.look(DEVIATION)
        self.assertEqual(self.tools.asked, [])
        self.assertEqual(reconcile.consult(self.engine, CFG | {"reconcile": {"daily_usd": 10}})[0]["landed"], "repo/DE-1")  # the cap is a setting

    def test_its_spend_is_logged_on_the_landed_run(self):
        self.merge()
        self.look(DEVIATION)
        spent = [e for e in self.store.history() if e["type"] == "spent"]
        self.assertEqual([(e["key"], e["step"], e["usd"]) for e in spent], [("DE-1", "reconcile", 0.05)])
        self.assertEqual(lead.spent_today(self.engine), 0.0)

    def test_a_merge_outside_a_workstream_costs_nothing(self):
        self.merge("DE-8")
        self.look(DEVIATION)
        self.assertEqual((self.tools.asked, self.cards(), self.log()), ([], [], []))

    def test_only_a_merge_after_the_pass_began_counts(self):
        self.store.write("workstreams/reconcile.json", {})
        self.merge()
        self.look(DEVIATION)  # the first pass only marks where it began
        self.look(DEVIATION)
        self.assertEqual((self.tools.asked, self.cards()), ([], []))
        self.assertIn("since", reconcile.read_state(self.engine))

    def test_a_secret_is_neither_logged_nor_proposed_and_the_event_names_only_its_kind(self):
        self.merge()
        key = "AKIA" + "ABCDEFGHIJKLMNOP"
        self.look({"entries": [{"kind": "interface", "text": f"The key is {key}."}, {"kind": "scope", "text": "Moved."}], "proposals": [DEVIATION["proposals"][0] | {"entry": 2, "change": f"Use {key}."}]})
        self.assertEqual([e["text"] for e in self.log()], ["Moved."])
        self.assertEqual(self.cards(), [])
        failed = [e["reason"] for e in self.store.history() if e["type"] == "check_failed"]
        self.assertTrue(failed and not any(key in reason for reason in failed))

    def test_the_cards_are_listed_with_their_log_entry_and_counted_in_status(self):
        self.merge()
        self.look(DEVIATION)
        text = reconcile.cards(self.engine)
        for part in ("1. repo/DE-2", OLD, "Call `Table.read`.", "interface: `Table.load` is now `Table.read`.", "workshop reconcile apply 1", "workshop reconcile skip 1"):
            self.assertIn(part, text)
        self.throttle.hold_new = lambda active: ""
        with redirect_stdout(io.StringIO()) as shown, mock.patch("workshop.__main__.your_pile", return_value=""):
            show_status(self.engine, {"repos": {}})
        self.assertIn("proposed notes for siblings: 1, see workshop reconcile", shown.getvalue())
        self.assertEqual(len(self.tools.notes), 1)

    def test_apply_adds_the_note_and_refreshes_a_running_sibling_whose_next_prompt_says_so(self):
        self.merge()
        self.look(DEVIATION)
        self.engine.start("repo", "DE-2", self.root, "main", to_draft(), self.source)
        said = reconcile.decide(self.engine, CFG, "apply", "1")
        (key, origin, text), = self.tracker.notes
        self.assertEqual((key, origin), ("DE-2", "repo/DE-1"))
        for part in ("repo/DE-1", PR, f"> {OLD}", "Call `Table.read`."):
            self.assertIn(part, text)
        self.assertIn("brief is written again", said)
        self.assertTrue(self.store.load("repo", "DE-2").brief_changed)
        self.assertEqual(self.cards()[0]["state"], "applied")
        self.assertEqual(len(self.log()), 1)  # the entry itself is not edited

    def test_skip_marks_the_card_and_writes_nothing_else(self):
        self.merge()
        self.look(DEVIATION)
        self.engine.start("repo", "DE-2", self.root, "main", to_draft(), self.source)
        before = (self.store.files(self.store.load("repo", "DE-2")) / "brief.md").read_text(encoding="utf-8")
        reconcile.decide(self.engine, CFG, "skip", "1")
        self.assertEqual((self.tracker.notes, self.cards()[0]["state"], self.store.load("repo", "DE-2").brief_changed), ([], "skipped", False))
        self.assertEqual((self.store.files(self.store.load("repo", "DE-2")) / "brief.md").read_text(encoding="utf-8"), before)
        with self.assertRaises(ToolError):
            reconcile.decide(self.engine, CFG, "apply", "1")

    def test_the_log_only_grows(self):
        self.merge()
        self.look(DEVIATION)
        first = self.log()
        self.merge("DE-3")
        self.look({"entries": [{"kind": "scope", "text": "Moved."}], "proposals": []})
        self.assertEqual(self.log()[:1], first)
        self.assertEqual(len(self.log()), 2)


class Ask(Case):
    """The implement prompt asks for `## Others rely on` only of a build whose ticket is in a record."""

    def prompt(self):
        run = self.start()
        run = self.finish_agent(run, "ws-de-1", "tasks", "VERDICT: READY\n")
        return (self.kept() / "prompt-implement-1.md").read_text(encoding="utf-8")

    def test_a_build_in_a_workstream_is_asked_what_others_rely_on(self):
        workstreams.split(self.engine.store, "repo", [("DE-0", ""), ("DE-1", "DE-0")], "The design.")
        self.assertIn("## Others rely on", self.prompt())

    def test_any_other_build_gets_the_prompt_it_got_before(self):
        self.assertNotIn("Others rely on", self.prompt())

    def test_a_changed_brief_is_said_once(self):
        run = self.start()
        run.brief_changed = True
        self.engine.save(run)
        run = self.finish_agent(self.engine.store.load("repo", "DE-1"), "ws-de-1", "tasks", "VERDICT: READY\n")
        self.assertIn("brief.md` changed", (self.kept() / "prompt-implement-1.md").read_text(encoding="utf-8"))
        self.assertFalse(self.engine.store.load("repo", "DE-1").brief_changed)


if __name__ == "__main__":
    unittest.main()
