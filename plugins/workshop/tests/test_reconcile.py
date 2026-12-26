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

from cli_patch import cli_patch  # noqa: E402
from fakes import Case, to_draft  # noqa: E402

from workshop import lead, reconcile, workstreams  # noqa: E402
from workshop.features.status import show_status  # noqa: E402
from workshop.engine import RETRY_AFTER  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import WorkItem, noted  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.tick import consult_lead  # noqa: E402
from workshop.tools import UsageLimit  # noqa: E402

PR = "https://github.com/acme/repo/pull/1"
OLD = "Call `Table.load` to read it."
CFG = {"repos": {"repo": {"source": "github", "path": "."}}}
DEVIATION = {"entries": [{"kind": "interface", "text": "`Table.load` is now `Table.read`."}], "proposals": [{"sibling": "repo/DE-2", "quote": OLD, "change": "Call `Table.read`.", "entry": 1}]}


class Tracker:
    """Each work item's text, and the notes added to it."""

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
        same = mock.patch.object(self.source, "get", lambda key: WorkItem(key, "Title", self.tracker.bodies.get(key.removeprefix("prep-"), "Body")))  # a brief the engine writes holds the body the tracker holds
        same.start()
        self.addCleanup(same.stop)
        workstreams.split(self.store, "repo", [("DE-1", ""), ("DE-2", "DE-1"), ("DE-3", "")], "The design.")
        reconcile.write_state(self.engine, {"since": "2000-01-01T00:00:00Z"})

    def run_of(self, key, **fields):
        run = Run(repo="repo", key=key, repo_path=str(self.root), base="main", pipeline=to_draft(), pr=PR if key == "DE-1" else "", **fields)
        self.store.save(run)
        return run

    def merge(self, key="DE-1", reports=None):
        run = self.run_of(key, merged_by="someone")
        for name, text in (reports or {"build.md": "## Others rely on\n\n`Table.read` reads it.\n"}).items():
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

    def test_a_sibling_is_judged_by_its_brief_where_its_run_has_one(self):
        self.tracker.bodies["DE-2"] = "See the design."  # what a split's pointer says
        run = self.run_of("DE-2")
        (self.store.files(run) / "work-item.md").write_text(f"# DE-2\n\nSee the design.\n\n{OLD}\n", encoding="utf-8")
        self.merge()
        self.look(DEVIATION)
        self.assertIn(OLD, self.tools.asked[0]["prompt"])
        self.assertEqual([c["sibling"] for c in self.cards()], ["repo/DE-2"])

    def test_a_part_whose_run_is_keyed_prep_is_judged_by_that_brief(self):
        self.tracker.bodies["DE-2"] = "See the design."
        run = self.run_of("prep-DE-2")
        (self.store.files(run) / "work-item.md").write_text(f"See the design. {OLD}\n", encoding="utf-8")
        self.merge()
        self.look(DEVIATION)
        self.assertEqual([c["sibling"] for c in self.cards()], ["repo/DE-2"])

    def test_a_sibling_with_a_run_but_no_brief_is_judged_by_its_tracker_body(self):
        self.run_of("DE-2")
        self.merge()
        self.look(DEVIATION)
        self.assertEqual([c["sibling"] for c in self.cards()], ["repo/DE-2"])

    def test_a_deviation_is_logged_and_only_the_sibling_that_quotes_it_gets_a_card(self):
        self.merge()
        self.look(DEVIATION)
        self.assertEqual([(e["work_item"], e["pr"], e["kind"], e["text"]) for e in self.log()], [("repo/DE-1", PR, "interface", "`Table.load` is now `Table.read`.")])
        self.assertEqual([(c["sibling"], c["entry"], c["state"]) for c in self.cards()], [("repo/DE-2", 0, "pending")])
        self.assertIn("Part three builds the screen.", self.tools.asked[0]["prompt"])
        self.assertEqual(self.tools.asked[0]["tools"], [])
        self.assertEqual(self.tools.asked[0]["tags"], {"repo": "repo", "ticket": "DE-1", "step": "reconcile"})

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

    def test_a_merge_with_every_sibling_already_merged_makes_no_call_and_is_looked_at_once(self):
        self.run_of("DE-2", merged_by="someone")
        self.run_of("DE-3", merged_by="someone")
        self.merge()
        self.look(DEVIATION)
        self.look(DEVIATION)
        self.assertEqual((self.tools.asked, self.cards(), self.log(), [e for e in self.store.history() if e["type"] == "spent"]), ([], [], [], []))
        self.assertIn("repo/DE-1", reconcile.read_state(self.engine)["looked"])

    def test_the_prompt_says_which_sibling_merged_and_still_shows_the_open_one(self):
        self.run_of("DE-2", merged_by="someone")
        self.merge()
        self.look({"entries": [], "proposals": []})
        prompt = self.tools.asked[0]["prompt"]
        self.assertIn("- repo/DE-2: merged", prompt)
        self.assertIn("Part three builds the screen.", prompt)
        self.assertNotIn("Part two.", prompt)

    def test_a_proposal_for_a_merged_sibling_makes_no_card(self):
        self.run_of("DE-2", merged_by="someone")
        self.merge()
        self.look(DEVIATION)
        self.assertEqual(self.cards(), [])

    def test_the_prompt_says_what_an_open_sibling_is_stacked_on_or_planned_after(self):
        self.run_of("DE-2", below="DE-1")
        self.merge()
        self.look({"entries": [], "proposals": []})
        prompt = self.tools.asked[0]["prompt"]
        self.assertIn("- repo/DE-2: open, stacked on repo/DE-1", prompt)
        self.assertIn("- repo/DE-3: not started", prompt)

    def test_a_sibling_with_no_run_planned_after_another_says_so(self):
        self.merge()
        self.look({"entries": [], "proposals": []})
        self.assertIn("- repo/DE-2: not started, planned after repo/DE-1", self.tools.asked[0]["prompt"])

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
        with redirect_stdout(io.StringIO()) as shown, cli_patch("your_pile", return_value=""):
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
        self.assertIn("`work-item.md` is written again", said)
        self.assertTrue(self.store.load("repo", "DE-2").work_item_changed)
        self.assertEqual(self.cards()[0]["state"], "applied")
        self.assertEqual(len(self.log()), 1)  # the entry itself is not edited

    def test_apply_refreshes_the_brief_of_a_layer_in_review_and_work_sent_back_starts_from_it(self):
        self.merge()
        self.look(DEVIATION)
        run = self.engine.start("repo", "DE-2", self.root, "main", to_draft(), self.source)
        run.stands = "finished"
        self.engine.save(run)
        self.assertIn("`work-item.md` is written again", reconcile.decide(self.engine, CFG, "apply", "1"))
        self.assertTrue(self.store.load("repo", "DE-2").work_item_changed)
        again = self.engine.start("repo", "DE-2", self.root, "main", to_draft(), self.source, restart=True)
        self.assertIn("work-item.md` changed", (self.store.files(again) / "prompt-tasks-2.md").read_text(encoding="utf-8"))  # the first prompt the sent-back work gets

    def test_the_note_reaches_the_brief_and_the_copy_of_the_work_item(self):
        self.merge()
        self.look(DEVIATION)
        run = self.engine.start("repo", "DE-2", self.root, "main", to_draft(), self.source)
        self.tracker.note = lambda key, origin, text: self.tracker.bodies.update({key: noted(self.tracker.bodies[key], origin, text)})
        reconcile.decide(self.engine, CFG, "apply", "1")
        for name in ("work-item.md", "ticket.json"):
            self.assertIn("Since the design: repo/DE-1", (self.store.files(run) / name).read_text(encoding="utf-8"))

    def test_skip_marks_the_card_and_writes_nothing_else(self):
        self.merge()
        self.look(DEVIATION)
        self.engine.start("repo", "DE-2", self.root, "main", to_draft(), self.source)
        before = (self.store.files(self.store.load("repo", "DE-2")) / "work-item.md").read_text(encoding="utf-8")
        reconcile.decide(self.engine, CFG, "skip", "1")
        self.assertEqual((self.tracker.notes, self.cards()[0]["state"], self.store.load("repo", "DE-2").work_item_changed), ([], "skipped", False))
        self.assertEqual((self.store.files(self.store.load("repo", "DE-2")) / "work-item.md").read_text(encoding="utf-8"), before)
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


class Restack(Reconcile):
    """The layer below changed, and the layers above moved onto it."""

    def setUp(self):
        super().setUp()
        self.lower = self.run_of("DE-1", stands="finished")
        (self.store.files(self.lower) / "build.md").write_text("## Others rely on\n\n`Table.read` reads it.\n", encoding="utf-8")

    def move(self, key="DE-2", below="DE-1", was="a1", now="a2", kind="restacked", merged=False, head="b2"):
        run = self.store.load("repo", key) if self.store.exists("repo", key) else self.run_of(key, below=below)
        fields = {"head": head} if kind == "restacked" else {}
        self.store.event(run, kind, onto=f"workshop/{below.lower()}", below=below, was=was, now=now, merged=merged, **fields)

    def moved_log(self):
        return [(e["work_item"], e["kind"]) for e in self.log()]

    def test_a_restack_is_one_call_and_only_the_layer_that_quotes_something_wrong_gets_a_card(self):
        self.move()
        self.look(DEVIATION)
        self.assertEqual((len(self.tools.asked), self.moved_log(), [c["sibling"] for c in self.cards()]), (1, [("repo/DE-1", "interface")], ["repo/DE-2"]))
        self.assertEqual(self.cards()[0]["how"], "moved")

    def test_a_restack_look_judges_a_layer_above_by_its_brief_too(self):
        self.tracker.bodies["DE-2"] = "See the design."
        self.move()
        (self.store.files(self.store.load("repo", "DE-2")) / "work-item.md").write_text(f"See the design. {OLD}\n", encoding="utf-8")
        self.look(DEVIATION)
        self.assertEqual([c["sibling"] for c in self.cards()], ["repo/DE-2"])

    def test_a_conflict_is_looked_at_at_once_and_the_restack_after_it_makes_no_second_call(self):
        self.move(kind="conflict")
        self.look(DEVIATION)
        self.move()
        self.look(DEVIATION)
        self.assertEqual((len(self.tools.asked), len(self.log())), (1, 1))

    def test_the_call_gets_the_lower_layers_report_and_the_diff_since_the_commit_the_layer_above_sat_on(self):
        self.move()
        self.look({"entries": [], "proposals": []})
        prompt = self.tools.asked[0]["prompt"]
        for part in ("`Table.read` reads it.", "diff a1 a2", "since the commit they were last built on", "None."):
            self.assertIn(part, prompt)

    def test_a_stack_with_no_design_is_looked_at_too(self):
        self.tracker.bodies["DE-7"] = "Part seven."
        workstreams.split(self.store, "repo", [("DE-6", ""), ("DE-7", "DE-6")], "")
        self.run_of("DE-6", stands="finished")
        self.move("DE-7", "DE-6")
        self.look({"entries": [], "proposals": []})
        self.assertEqual(len(self.tools.asked), 1)
        self.assertIn("<design>\nNone.\n</design>", self.tools.asked[0]["prompt"])

    def test_one_push_costs_one_call_however_many_layers_sit_above_it(self):
        self.tracker.bodies.update({"DE-1": "Part one.", "DE-4": "Part four."})
        self.tools.own_changes = {"b1": "same", "b2": "same"}  # DE-2 only moved
        self.move("DE-2", "DE-1", "a1", "a2", head="b2")
        self.move("DE-3", "DE-1", "a1", "a2", head="c2")  # two layers on the same one
        self.run_of("DE-4", below="DE-2")
        self.move("DE-4", "DE-2", "b1", "b2", head="d2")  # and one above the layer that moved
        self.look(DEVIATION)
        self.assertEqual(len(self.tools.asked), 1)
        self.assertEqual([e for e in self.store.history() if e["type"] == "check_failed"], [])  # no look ended as unread
        self.assertIn("repo/DE-2@b2", reconcile.read_state(self.engine)["looked"])  # skipped as the same work

    def test_a_layer_moved_and_reworked_and_the_layer_above_it_moving_onto_its_new_head_are_two_calls(self):
        self.tracker.bodies["DE-1"] = "Part one."
        self.move("DE-2", "DE-1", "a1", "a2", head="b2")
        self.move("DE-3", "DE-2", "b1", "b2", head="c2")
        self.look(DEVIATION, {"entries": [], "proposals": []})
        self.assertEqual(len(self.tools.asked), 2)

    def test_a_move_that_only_took_in_the_layers_base_costs_no_call(self):
        self.tools.own_changes = {"a1": "same", "a2": "same"}
        self.move()
        self.look(DEVIATION)
        self.look(DEVIATION)
        self.assertEqual((self.tools.asked, self.log()), ([], []))

    def test_a_restack_onto_the_layers_new_head_is_still_a_call_when_its_own_work_changed(self):
        self.move("DE-2", "DE-1", "a1", "a2", head="a2")  # the layer was moved and also reworked
        self.look(DEVIATION)
        self.assertEqual(len(self.tools.asked), 1)

    def test_a_restack_the_layer_below_caused_by_merging_makes_no_call_and_its_merge_is_still_looked_at(self):
        self.move(merged=True)
        self.look(DEVIATION)
        self.assertEqual(self.tools.asked, [])
        self.move("DE-2", "DE-1", "a1", "a2")
        self.look(DEVIATION)
        self.assertEqual(len(self.tools.asked), 1)
        self.merge()
        self.look(DEVIATION)
        self.assertEqual(len(self.tools.asked), 2)  # a layer looked at for a restack is looked at when it merges

    def test_a_layer_in_no_workstream_costs_nothing(self):
        self.run_of("DE-8")
        self.move("DE-9", "DE-8")
        self.look(DEVIATION)
        self.assertEqual(self.tools.asked, [])

    def test_a_move_from_before_the_pass_began_counts_for_nothing(self):
        self.move()
        reconcile.write_state(self.engine, {"since": "2999-01-01T00:00:00Z"})
        self.look(DEVIATION)
        self.assertEqual(self.tools.asked, [])

    def test_a_later_look_is_shown_the_log_and_neither_repeats_an_entry_nor_proposes_a_skipped_card_again(self):
        self.move()
        self.look(DEVIATION)
        reconcile.decide(self.engine, CFG, "skip", "1")
        self.move(was="a2", now="a3")
        self.look(DEVIATION)
        self.assertIn("interface: `Table.load` is now `Table.read`.", self.tools.asked[1]["prompt"].partition("<logged")[2].partition("</logged>")[0])
        self.assertEqual((len(self.log()), len(self.cards())), (1, 1))
        self.move(was="a3", now="a4")
        self.look(DEVIATION | {"entries": [{"kind": "interface", "text": "Another."}], "proposals": [DEVIATION["proposals"][0] | {"entry": 1, "change": "Call `Table.fetch`."}]})
        self.assertEqual((len(self.log()), [c["change"] for c in self.cards()]), (2, ["Call `Table.read`.", "Call `Table.fetch`."]))

    def test_a_card_from_a_move_says_the_layer_changed_not_that_it_merged(self):
        self.move()
        self.look(DEVIATION)
        self.assertIn("after repo/DE-1 changed", reconcile.cards(self.engine))
        self.assertEqual(self.tools.notes[0], "Workshop: a change below changed what siblings rely on")
        reconcile.decide(self.engine, CFG, "apply", "1")
        self.assertIn("which changed after the design", self.tracker.notes[0][2])

    def test_a_second_card_from_the_same_layer_keeps_the_note_applied_before(self):
        self.tracker.bodies["DE-2"] = "Part two. Call `Table.load` to read it. Call `Table.save` to write."
        self.move()
        self.look(DEVIATION)
        self.move(was="a2", now="a3")
        self.look({"entries": [{"kind": "interface", "text": "`Table.save` is now `Table.write`."}], "proposals": [{"sibling": "repo/DE-2", "quote": "Call `Table.save` to write.", "change": "Call `Table.write`.", "entry": 1}]})
        self.assertEqual([c["id"] for c in self.cards()], [1, 2])
        body = "Part two."
        for number in ("1", "2"):
            reconcile.decide(self.engine, CFG, "apply", number)
        self.assertEqual(len({origin for _, origin, _ in self.tracker.notes}), 2)
        for _, origin, text in self.tracker.notes:
            body = noted(body, origin, text)
        self.assertIn("Table.read", body)
        self.assertIn("Table.write", body)

    def test_two_cards_for_one_sibling_from_one_log_entry_keep_both_notes(self):
        self.tracker.bodies["DE-2"] = "Part two. Call `Table.load` to read it. Call `Table.save` to write."
        self.move()
        self.look(DEVIATION)
        self.move(was="a2", now="a3")
        self.look(DEVIATION | {"proposals": [DEVIATION["proposals"][0] | {"quote": "Call `Table.save` to write.", "change": "Call `Table.write`."}]})  # the entry is the one the log holds
        self.assertEqual(([c["id"] for c in self.cards()], len(self.log())), ([1, 2], 1))
        body = "Part two."
        for number in ("1", "2"):
            reconcile.decide(self.engine, CFG, "apply", number)
        for _, origin, text in self.tracker.notes:
            body = noted(body, origin, text)
        self.assertIn("Call `Table.read`.", body)
        self.assertIn("Call `Table.write`.", body)

    def test_a_held_or_refused_look_is_handled_as_a_merges_is(self):
        self.move()
        self.throttle.held = "5h limit"
        self.look(DEVIATION)
        self.assertEqual(self.tools.asked, [])
        self.throttle.held = ""
        self.tools.replies.append(UsageLimit("limit", 5000.0))
        done = consult_lead(self.engine, CFG)
        reconcile.settle(self.engine, done[-1][3])
        self.assertEqual(self.look(), [])
        self.now = 5000.0 + RETRY_AFTER + 1
        self.look(DEVIATION)
        self.assertEqual(len(self.cards()), 1)

    def test_its_spend_is_logged_on_the_lower_layers_run_and_a_secret_is_neither_logged_nor_proposed(self):
        self.move()
        key = "AKIA" + "ABCDEFGHIJKLMNOP"
        self.look({"entries": [{"kind": "interface", "text": f"The key is {key}."}], "proposals": [DEVIATION["proposals"][0] | {"change": f"Use {key}."}]})
        self.assertEqual([(e["key"], e["step"]) for e in self.store.history() if e["type"] == "spent"], [("DE-1", "reconcile")])
        self.assertEqual((self.log(), self.cards()), ([], []))
        self.assertFalse(any(key in str(e) for e in self.store.history()))

    def end(self, landed, since="2000-01-01T00:00:00Z"):
        """The lower layer ends as the real code ends it, and the pass first ran at `since`."""
        lower = self.store.load("repo", "DE-1")
        lower.landed = landed
        self.store.save(lower)
        if landed == "closed":
            self.store.event(lower, "landed", state="closed")
        else:
            self.store.event(lower, "dropped", reason="stopped")
        reconcile.write_state(self.engine, {"since": since})

    def test_a_layer_closed_or_dropped_is_one_scope_entry_and_no_call(self):
        self.run_of("DE-2", below="DE-1")
        for landed in ("closed", "dropped"):
            self.end(landed)
            self.look(DEVIATION)
            self.look(DEVIATION)
            self.assertEqual(self.log()[-1]["kind"], "scope")
            self.assertIn(f"was {landed}", self.log()[-1]["text"])
        self.assertEqual((self.tools.asked, len(self.log())), ([], 2))

    def test_a_layer_closed_or_dropped_before_the_pass_began_gives_no_entry(self):
        self.run_of("DE-2", below="DE-1")
        for landed in ("closed", "dropped"):
            self.end(landed, since="2999-01-01T00:00:00Z")
            self.look(DEVIATION)
            self.look(DEVIATION)
        self.assertEqual((self.log(), self.tools.asked), ([], []))

    def test_a_layer_closed_with_no_event_is_taken_as_closed_before_the_pass(self):
        self.run_of("DE-2", below="DE-1")
        lower = self.store.load("repo", "DE-1")
        lower.landed = "closed"
        self.store.save(lower)
        self.look(DEVIATION)
        self.assertEqual((self.log(), self.tools.asked), ([], []))

    def test_the_newest_close_decides_for_a_layer_reopened_and_closed_again(self):
        self.run_of("DE-2", below="DE-1")
        old = {"at": "2000-01-01T00:00:00Z", "type": "landed", "repo": "repo", "key": "DE-1", "state": "closed"}
        (self.store.root / "events.jsonl").write_text(json.dumps(old) + "\n", encoding="utf-8")  # closed before the pass, then reopened
        self.end("closed", since="2000-06-01T00:00:00Z")  # closed again after it
        self.look(DEVIATION)
        self.assertEqual([e["kind"] for e in self.log()], ["scope"])


class Ask(Case):
    """The build prompt asks for `## Others rely on` only of a build whose work item is in a record."""

    def prompt(self):
        run = self.start()
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        return (self.kept() / "prompt-build-1.md").read_text(encoding="utf-8")

    def test_a_build_in_a_workstream_is_asked_what_others_rely_on(self):
        workstreams.split(self.engine.store, "repo", [("DE-0", ""), ("DE-1", "DE-0")], "The design.")
        self.assertIn("## Others rely on", self.prompt())

    def test_any_other_build_gets_the_prompt_it_got_before(self):
        self.assertNotIn("Others rely on", self.prompt())

    def test_a_changed_brief_is_said_once(self):
        run = self.start()
        run.work_item_changed = True
        self.engine.save(run)
        run = self.finish_agent(self.engine.store.load("repo", "DE-1"), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertIn("work-item.md` changed", (self.kept() / "prompt-build-1.md").read_text(encoding="utf-8"))
        self.assertFalse(self.engine.store.load("repo", "DE-1").work_item_changed)


if __name__ == "__main__":
    unittest.main()
