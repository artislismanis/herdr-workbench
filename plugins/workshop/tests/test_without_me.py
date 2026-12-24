"""`[repos.<name>.without_me]`: what workshop merges with no person, and how it tells a person's merge from the lead's."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.__main__ import main  # noqa: E402
from workshop.engine_base import DROPPED, MERGE_HEADS, MERGES, MERGING  # noqa: E402
from workshop.engine import Park  # noqa: E402
from workshop.features.without_me import check_config, doctor, queue  # noqa: E402
from workshop.launch import begin_prepare  # noqa: E402
from workshop.merging import finish_merges, merge, merge_listed  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import PrepareSource  # noqa: E402
from workshop.tools import Tools, hide_hooks  # noqa: E402
from workshop.without_me import adds_label, by_person, start_check  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case  # noqa: E402
from test_lead_tickets import opened  # noqa: E402
from test_own_folders import refused  # noqa: E402

URL = "https://github.com/o/r/pull/9"
BOTH = {"merge": ["S-low", "M-low"], "admin": ["S-low"]}
WAITS = {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": 0.0, "rounds": 0, "run": "", "ready": True}


class Merges(Case):
    """A run's PR, green and not approved, in a repo with `merge = "admin"`. Its ticket started as S-low and has those labels."""

    def setUp(self):
        super().setUp()
        self.run_ = self.to_verify()
        self.run_.pr, self.run_.cell, self.run_.status = URL, "S-low", "done"
        self.engine.save(self.run_)
        self.tools.pr = {"isDraft": False, "reviewDecision": "REVIEW_REQUIRED", "baseRefName": "main"}
        self.tools.heads, self.tools.ci_head, self.tools.ci = ["a1"], "a1", [{"name": "ci", "state": "SUCCESS", "link": ""}]
        self.tools.required, self.tools.open_threads = ("ci",), lambda url: 0
        self.merged, self.approved = [], []
        self.tools.merge = lambda url, admin, sha: self.merged.append(admin)
        self.tools.approve = lambda url, body: self.approved.append(url)
        self.labels("size-s", "risk-low")
        for patch in (mock.patch("workshop.without_me.prepare_source", side_effect=lambda cfg, name: PrepareSource(self.ticket, {})), cli_patch("repo_of", return_value=("repo", "9"))):
            patch.start()
            self.addCleanup(patch.stop)

    def labels(self, *names):
        self.ticket = mock.Mock(**{"labels.return_value": list(names)})

    def cfg(self, table, act=("merge",)):
        return {"lead": {"act": list(act)}, "repos": {"repo": {"path": str(self.root), "merge": "admin"} | ({"without_me": table} if table else {})}}

    def go(self, table=BOTH, person=False, act=("merge",)):
        self.engine.person = person
        return merge(self.engine, self.cfg(table, act), URL)

    def stack(self, *below):
        """Puts the PR over others, on a branch that requires no check."""
        self.tools.below, self.tools.stacked = below, True
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "base1", "branch": "layer1", "mergeable": "MERGEABLE"}
        self.tools.required_checks = lambda url, branch: ["ci"] if branch == "main" else []

    def refuses(self, why, table=BOTH, **how):
        with self.assertRaisesRegex(ToolError, why):
            self.go(table, **how)
        self.assertEqual(self.merged, [])

    def test_a_repo_with_no_table_merges_for_a_person_alone(self):
        self.refuses("waits for you: repos.repo.without_me allows no merge", None)
        self.go(None, person=True)
        self.assertEqual(self.merged, [True])

    def test_a_cell_in_both_lists_merges_without_a_review(self):
        self.go()
        self.assertEqual(self.merged, [True])

    def test_a_cell_in_merge_alone_waits_for_a_review_though_the_repo_has_admin(self):
        self.labels("size-m", "risk-low")
        for decision, asks in (("REVIEW_REQUIRED", False), ("", True)):
            self.tools.pr["reviewDecision"], self.tools.asks_review = decision, asks
            self.refuses("isn't approved")
        self.tools.pr["reviewDecision"] = "APPROVED"
        self.go()
        self.assertEqual(self.merged, [False])

    def test_a_cell_in_merge_alone_merges_where_the_rules_ask_for_no_review_and_waits_where_they_cant_be_read(self):
        self.labels("size-m", "risk-low")
        self.tools.pr["reviewDecision"], self.tools.asks_review = "", ToolError("HTTP 403")
        self.refuses("can't read whether main asks for a review")
        self.tools.asks_review = False
        self.go()
        self.assertEqual(self.merged, [False])

    def test_a_required_check_stops_every_merge_with_admin_or_not(self):
        self.tools.pr["reviewDecision"] = "APPROVED"
        for labels in (("size-s", "risk-low"), ("size-m", "risk-low")):
            self.labels(*labels)
            for person in (False, True):
                for state, why in (("FAILURE", "checks failed"), ("IN_PROGRESS", "checks pending")):
                    with self.subTest(labels=labels, person=person, state=state):
                        self.tools.ci[0]["state"] = state
                        self.refuses(why, person=person)

    def test_the_higher_of_the_rating_at_the_start_and_now_counts(self):
        self.labels("size-s", "risk-medium")
        self.refuses("DE-1 is S-medium")
        self.labels("size-s", "risk-low", "Risk-High")
        self.refuses("DE-1 is S-high")
        self.labels("size-s", "risk-low")
        self.run_.cell = "L-low"
        self.engine.save(self.run_)
        self.refuses("DE-1 is L-low")

    def test_a_ticket_with_no_size_or_no_risk_waits_for_a_person(self):
        for labels in ((), ("size-s",), ("risk-low",)):
            with self.subTest(labels=labels):
                self.labels(*labels)
                self.refuses("has no size or no risk")

    def test_no_merge_in_act_waits_too(self):
        self.refuses("leaves out merge", act=())

    def test_a_pr_no_run_opened_takes_the_highest_of_the_tickets_it_closes(self):
        self.run_.pr = ""
        self.engine.save(self.run_)
        small, medium, unrated = ["size-s", "risk-low"], ["size-m", "risk-low"], ["size-s"]
        for tickets, why in (({}, "closes no ticket, which has no size"), ({"5": small, "6": unrated}, "has no size or no risk"), ({"5": medium, "6": ["size-s", "risk-high"]}, "is M-high")):
            self.tools.closes = lambda url: tickets
            self.refuses(why)
        self.tools.closes = lambda url: {"5": small, "6": medium}
        self.refuses("isn't approved")
        self.tools.closes = lambda url: {"5": small}
        self.go()
        self.assertEqual(self.merged, [True])

    def test_every_layer_of_a_stack_counts(self):
        lower = "https://github.com/o/r/pull/8"
        self.stack(lower)
        self.tools.closes = lambda url: {"8": ["size-s", "risk-high"]}
        self.refuses("pull/8 closes 8, which is S-high")
        self.tools.closes = lambda url: {"8": ["size-m", "risk-low"]}  # in merge, and not in admin
        self.refuses("isn't approved")
        self.tools.pr["reviewDecision"] = "APPROVED"
        real = self.tools.checks
        self.tools.checks = lambda url: ("b1", [{"name": "ci", "state": "FAILURE", "link": ""}]) if url == lower else real(url)
        self.refuses("pull/8 has checks failed")
        self.tools.checks = lambda url: ("b1", [{"name": "lint", "state": "SUCCESS", "link": ""}]) if url == lower else real(url)
        self.refuses("ci hasn't passed on .*pull/8")
        self.tools.checks = real
        self.tools.pr["isDraft"] = True
        self.refuses("pull/8 is a draft")
        self.tools.pr["isDraft"] = False
        self.tools.open_threads = lambda url: url == lower
        self.refuses("pull/8 has an open thread")
        self.tools.open_threads = lambda url: 0
        self.go()
        self.assertEqual(self.merged, [False])

    def test_a_stack_whose_layers_are_all_in_admin_skips_the_review(self):
        self.stack("https://github.com/o/r/pull/8")
        self.tools.closes = lambda url: {"8": ["size-s", "risk-low"]}
        self.go()
        self.assertEqual(self.merged, [True])

    def test_the_top_of_a_stack_needs_the_checks_its_foot_requires(self):
        self.stack("https://github.com/o/r/pull/8")
        self.tools.closes = lambda url: {"8": ["size-s", "risk-low"]}
        for found in ([], [{"name": "lint", "state": "SUCCESS", "link": ""}]):
            self.tools.checks = lambda url: ("a1", found if url == URL else [{"name": "ci", "state": "SUCCESS", "link": ""}])
            self.refuses("main requires ci, not started yet")

    def test_required_checks_that_cant_be_read_stop_a_merge_without_you(self):
        self.tools.required_checks = mock.Mock(side_effect=ToolError("HTTP 403"))
        self.refuses("can't read which checks main requires")
        self.go(person=True)
        self.assertEqual(self.merged, [True])

    def test_admin_never_skips_changes_requested(self):
        self.tools.pr["reviewDecision"] = "CHANGES_REQUESTED"
        self.refuses("has changes requested")
        self.tools.pr["reviewDecision"], self.tools.blocked = "", ["ann"]  # the rules ask for no review
        for labels in (("size-s", "risk-low"), ("size-m", "risk-low")):
            self.labels(*labels)
            self.refuses("has changes requested")
        self.go(person=True)
        self.assertEqual(self.merged, [True])

    def test_a_merge_that_waited_is_weighed_again_and_a_persons_is_not(self):
        self.labels("size-l", "risk-low")
        self.engine.store.write(MERGING, {URL: WAITS | {"lead": True}})
        finish_merges(self.engine, self.cfg(BOTH))
        self.assertIn("DE-1 is L-low", self.engine.store.read(DROPPED)[URL]["why"])
        self.assertEqual(self.merged, [])
        self.engine.store.write(MERGING, {URL: WAITS})
        finish_merges(self.engine, self.cfg(None))
        self.assertEqual(self.merged, [True])

    def test_your_go_ends_at_a_conflict_fix_the_repo_doesnt_allow(self):
        self.engine.store.write(MERGING, {URL: WAITS | {"fixing": "conflict-9", "fixed": "a1"}})
        finish_merges(self.engine, self.cfg(None))
        self.assertIn("code you haven't seen", self.engine.store.read(DROPPED)[URL]["why"])
        self.assertEqual(self.merged, [])

    def test_a_base_update_after_a_conflict_fix_leaves_the_merge_the_leads(self):
        self.tools.stale = 1
        self.engine.store.write(MERGING, {URL: WAITS | {"fixing": "conflict-9", "fixed": "a1"}})
        finish_merges(self.engine, self.cfg(BOTH))
        entry = self.engine.store.read(MERGING)[URL]
        self.assertEqual((entry["rounds"], entry.get("lead")), (1, True))
        self.tools.stale = 0
        self.labels("size-l", "risk-high")
        self.engine.store.write(MERGING, {URL: entry | {"ready": True, "since": 0.0, "rounds": 0}})
        finish_merges(self.engine, self.cfg(BOTH))
        self.assertIn("DE-1 is L-high", self.engine.store.read(DROPPED)[URL]["why"])
        self.assertEqual(self.merged, [])

    def test_a_draft_the_lead_merges_is_saved_as_the_leads_until_you_press_m(self):
        self.tools.pr["isDraft"], self.tools.mark_ready = True, lambda work, url: self.tools.ci.append({"name": "e2e", "state": "IN_PROGRESS", "link": ""})
        self.assertIn("Marked #9 ready", self.go())
        self.assertTrue(self.engine.store.read(MERGING)[URL]["lead"])
        self.go(person=True)
        self.assertFalse(self.engine.store.read(MERGING)[URL]["lead"])

    def test_the_lead_never_approves_a_listed_pr_in_your_name(self):
        folder = self.engine.store.files(self.run_)
        for person, approved in ((False, []), (True, [URL])):
            (folder / MERGES).write_text(f"{URL}\n", encoding="utf-8")
            (folder / MERGE_HEADS).write_text(f'{{"{URL}": "a1"}}', encoding="utf-8")
            self.engine.person, self.engine.answer = person, mock.Mock()
            said = merge_listed(self.engine, self.cfg(None), self.run_)
            self.assertEqual((self.approved, "Not merged" in said), (approved, not person), said)


class Reads(unittest.TestCase):
    """What GitHub is asked, from the shapes its API gives."""

    def ask(self, name, *args, **answers):
        def read(*argv):
            found = next(answer for piece, answer in answers.items() if argv[2].endswith(piece.replace("_", "/")) or argv[2].split("?")[0].endswith(piece.replace("_", "/")))
            if isinstance(found, Exception):
                raise found
            return found
        with mock.patch("workshop.tools.run_json", side_effect=read):
            return getattr(Tools(), name)(URL, *args)

    def test_whether_the_rules_ask_for_a_review(self):
        rule = lambda **more: [{"type": "pull_request", "parameters": {"required_approving_review_count": 0} | more}]
        off, on = ({"protected": True, "protection": {"enabled": enabled}} for enabled in (False, True))
        for rules, branch, classic, asked in ((rule(), off, {}, False), (rule(required_approving_review_count=1), off, {}, True), (rule(require_code_owner_review=True), off, {}, True), ([], on, {"required_pull_request_reviews": {}}, True), ([], on, {}, False), ([], {"protected": False}, {}, False)):
            with self.subTest(rules=rules, branch=branch, classic=classic):
                self.assertEqual(self.ask("review_asked", "main", rules_branches_main=rules, protection=classic, branches_main=branch), asked)
        with self.assertRaises(ToolError):
            self.ask("review_asked", "main", rules_branches_main=[], protection=ToolError("HTTP 403"), branches_main=on)

    def test_the_tickets_a_pr_closes(self):
        def pr(author="OWNER", repo="o/r", total=1):
            nodes = [{"number": 5, "repository": {"nameWithOwner": repo}, "labels": {"nodes": [{"name": "size-s"}]}}]
            return {"data": {"resource": {"authorAssociation": author, "baseRepository": {"nameWithOwner": "o/r"}, "closingIssuesReferences": {"totalCount": total, "nodes": nodes}}}}
        self.assertEqual(self.ask("closes", graphql=pr()), {"5": ["size-s"]})
        for bad in (pr(author="NONE"), pr(author="CONTRIBUTOR"), pr(repo="o/other"), pr(total=2)):
            with self.assertRaisesRegex(ToolError, "waits for you"):
                self.ask("closes", graphql=bad)



class Tickets:
    """A GitHub-like source: its labels, and `ai` as the way into the queue."""

    label = "ai"

    def __init__(self, *labels):
        self.held = list(labels)

    def labels(self, key):
        return list(self.held)

    def ready(self):
        return ["7"] if "ai" in self.held else []

    def tag(self, key, label):
        self.held.append(label)

    def untag(self, key, label):
        self.held.remove(label)

    def guard(self, key):
        return ""

    def closed(self, key):
        return False


class Queue(Case):
    TABLE = {"queue": ["S-low", "M-medium"]}

    def cfg(self, table):
        return {"repos": {"repo": {"path": str(self.root), "source": "github"} | ({"without_me": table} if table else {})}}

    def on(self, *labels, person=False):
        self.engine.person, self.tickets = person, Tickets(*labels)
        for name in ("workshop.launch.make_source", "workshop.features.without_me.prepare_source", "workshop.without_me.prepare_source"):
            patch = mock.patch(name, side_effect=(lambda *_: self.tickets) if name.endswith("make_source") else (lambda *_: PrepareSource(self.tickets, {})))
            patch.start()
            self.addCleanup(patch.stop)

    def each(self, ask):
        """`ask` queues or starts what the list has and refuses the rest, writing no label. A person is never refused."""
        for table, labels, why in ((None, ("size-s", "risk-low"), "allows no queueing"), (self.TABLE, ("size-m", "risk-low"), "it is M-low"), (self.TABLE, ("size-m", "risk-medium"), ""), (self.TABLE, ("size-s",), "no size or no risk")):
            with self.subTest(table=table, labels=labels):
                self.on(*labels)
                if why:
                    with self.assertRaisesRegex((ToolError, Park), why):
                        ask(self.cfg(table))
                    self.assertEqual(self.tickets.held, list(labels))
                else:
                    ask(self.cfg(table))
                self.on(*labels, person=True)
                ask(self.cfg(table))

    def test_queue_takes_only_what_the_repo_lists(self):
        self.each(lambda cfg: self.assertEqual((queue(self.engine, cfg, "repo/7"), "ai" in self.tickets.held), ("Queued repo/7.", True)))

    def test_a_start_of_a_ticket_not_queued_is_held_to_the_same_list(self):
        self.each(lambda cfg: start_check(self.engine, cfg, "repo", "7"))
        self.on("size-l", "risk-high", "ai")  # someone queued it
        start_check(self.engine, self.cfg(None), "repo", "7")

    def test_a_prepare_that_needs_no_talk_is_held_to_it_before_any_label(self):
        self.on("size-s", "risk-low")
        with self.assertRaisesRegex(Park, "allows no queueing"):
            begin_prepare(self.engine, self.cfg(None), "repo/7")
        self.assertEqual(self.tickets.held, ["size-s", "risk-low"])

    def split(self, *part, person=False):
        """Ticket 7 with a part, 8, filed at its sign-off."""
        self.on("size-s", "risk-low", person=person)
        held = {"7": self.tickets.held, "8": list(part)}
        self.tickets.labels = lambda key: list(held[key])
        self.tickets.tag = lambda key, label: held[key].append(label)
        self.tickets.untag = lambda key, label: held[key].remove(label)
        self.engine.store.note("repo", "prep-7", "part_filed", part="8")
        return held

    def test_queue_takes_the_parts_split_off_too(self):
        held = self.split("size-l", "risk-high", person=True)
        self.assertEqual(queue(self.engine, self.cfg(None), "repo/7"), "Queued repo/7, repo/8.")
        self.assertEqual(["ai" in held[key] for key in ("7", "8")], [True, True])

    def test_queue_takes_no_ticket_named_in_the_run_folder(self):
        self.on("size-s", "risk-low", person=True)
        noted = self.engine.store.root / "runs" / "repo--prep-7"
        noted.mkdir(parents=True, exist_ok=True)
        (noted / "parts.json").write_text('["99"]', encoding="utf-8")
        self.assertEqual(queue(self.engine, self.cfg(None), "repo/7"), "Queued repo/7.")

    def test_queue_refuses_a_closed_ticket(self):
        held = self.split("size-s", "risk-low", person=True)
        self.tickets.closed = lambda key: key == "7"
        with self.assertRaisesRegex(ToolError, "7 is closed, so nothing was queued"):
            queue(self.engine, self.cfg(None), "repo/7")
        self.assertEqual(["ai" in held[key] for key in ("7", "8")], [False, False])

    def test_the_lead_cant_queue_an_unlisted_part_through_its_parent(self):
        held = self.split("size-l", "risk-high")
        with self.assertRaisesRegex(ToolError, "7 waits for you: 8 is L-high"):
            queue(self.engine, self.cfg(self.TABLE), "repo/7")
        self.assertEqual(["ai" in held[key] for key in ("7", "8")], [False, False])

    def test_the_lead_cant_queue_a_parent_with_an_unlisted_labelled_part_outside_the_queue(self):
        held = self.split("size-l", "risk-high", "ai")
        moved = []
        self.tickets.ready = lambda: []
        self.tickets.move = lambda key, to: moved.append(key)
        with self.assertRaisesRegex(ToolError, "7 waits for you: 8 is L-high"):
            queue(self.engine, self.cfg(self.TABLE), "repo/7")
        self.assertEqual((moved, "ai" in held["7"]), ([], False))

    def test_queue_leaves_a_part_in_delivery_alone(self):
        held = self.split("size-s", "risk-low", person=True)
        moved = []
        self.tickets.move = lambda key, to: moved.append(key)
        self.engine.store.path("repo", "8").write_text("{}", encoding="utf-8")
        self.assertEqual(queue(self.engine, self.cfg(None), "repo/7"), "Queued repo/7.")
        self.assertEqual((moved, "ai" in held["8"]), (["7"], False))

    def test_queue_on_a_queued_ticket_takes_the_parts_left_out(self):
        held = self.split("size-s", "risk-low", person=True)
        moved = []
        self.tickets.ready = lambda: ["7"]
        self.tickets.move = lambda key, to: moved.append(key)
        self.assertEqual(queue(self.engine, self.cfg(None), "repo/7"), "Queued repo/8.")
        self.assertEqual((moved, "ai" in held["8"]), (["8"], True))
        self.tickets.ready = lambda: ["7", "8"]
        self.assertEqual(queue(self.engine, self.cfg(None), "repo/7"), "7 is already queued.")

    def test_the_lead_is_refused_on_a_queued_ticket_by_the_name_of_the_part_left_out(self):
        held = self.split("size-l", "risk-high")
        moved = []
        self.tickets.ready = lambda: ["7"]
        self.tickets.move = lambda key, to: moved.append(key)
        with self.assertRaisesRegex(ToolError, "^8 waits for you: it is L-high"):
            queue(self.engine, self.cfg(self.TABLE), "repo/7")
        self.assertEqual((moved, "ai" in held["8"]), ([], False))

    def test_a_part_that_wont_queue_takes_the_others_back_out(self):
        held = self.split("size-s", "risk-low", person=True)

        def move(key, to):
            if key == "8":
                raise ToolError("no such move")

        self.tickets.move = move
        with self.assertRaisesRegex(ToolError, "no such move"):
            queue(self.engine, self.cfg(None), "repo/7")
        self.assertEqual(["ai" in held[key] for key in ("7", "8")], [False, False])

    def test_a_refusal_names_the_key_that_works_on_the_card(self):
        for labels, press in ((("designed",), "Press Q on its card on the Backlog tab"), ((), "Press p on the Backlog tab")):
            with self.subTest(labels=labels):
                self.on(*labels)
                with self.assertRaisesRegex(ToolError, f"{press}, or add the delivery label yourself"):
                    queue(self.engine, self.cfg(self.TABLE), "repo/7")

    def test_the_command_line_gives_the_engine_the_repos_list(self):
        self.on("size-s", "risk-low")
        config = self.root / "config.toml"
        for text, why in (('[repos.repo]\nwithout_me = { queue = ["S-low"] }\n', ""), ("[repos.repo]\n", "repos.repo.without_me allows no queueing")):
            with self.subTest(text=text):
                config.write_text(text, encoding="utf-8")
                handed = {}
                env = {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": str(self.root / "xdg")}
                with mock.patch.dict(os.environ, env), cli_patch("Engine", side_effect=lambda *_, **kwargs: handed.update(kwargs) or self.engine), contextlib.redirect_stdout(io.StringIO()):
                    main(["status"])
                self.assertEqual(handed["off_list_for"](mock.Mock(repo="repo"), ["7"]), why)

    def test_a_move_that_fails_leaves_no_label(self):
        self.on("size-s", "risk-low")
        self.tickets.move = mock.Mock(side_effect=ToolError("no such move"))
        with self.assertRaisesRegex(ToolError, "no such move"):
            queue(self.engine, self.cfg(self.TABLE), "repo/7")
        self.assertNotIn("ai", self.tickets.held)


class WhoAsked(unittest.TestCase):
    def test_only_the_board_or_a_terminal_outside_claude_is_a_person(self):
        for command, via, env, tty, person in (
            ("merge", "board", {"CLAUDECODE": "1"}, False, True), ("merge", "", {}, True, True), ("merge", "", {"CLAUDECODE": "1"}, True, False),
            ("merge", "", {}, False, False), ("tick", "", {}, True, False), ("advance", "board", {}, True, False),
        ):
            with self.subTest(command=command, via=via, env=env, tty=tty), mock.patch("sys.stdin", mock.Mock(**{"isatty.return_value": tty})):
                self.assertEqual(by_person(command, via, env), person)


class Answered(Case):
    def test_an_option_picked_on_the_board_is_still_a_persons(self):
        run = self.to_verify()
        run.status = "waiting"
        run.pipeline["steps"][run.step] |= {"kind": "gate"}
        self.engine.save(run)
        self.engine.choices = lambda run: ([("Merge them", "merge-listed", "")], "", "answer")
        config = self.root / "config.toml"
        config.write_text("[repos]\n", encoding="utf-8")
        for via, person in (("board", True), ("", False)):
            env, seen = {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": str(self.root / "xdg"), "WORKSHOP_VIA": via, "CLAUDECODE": "1"}, []
            with mock.patch.dict(os.environ, env), cli_patch("Engine", return_value=self.engine), cli_patch("merge_listed", side_effect=lambda engine, *_: seen.append(engine.person)), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["answer", run.key, "Merge them"]), 0)
            self.assertEqual(seen, [person])


class Config(unittest.TestCase):
    def test_it_takes_lists_of_cells_and_admin_only_from_merge(self):
        for table, bad in (({}, ""), (BOTH, ""), ({"merge": ["L-high"], "admin": ["L-high"]}, ""), ({"merge": ["XL-low"]}, "merge must be a list of cells"), ({"merge": "S-low"}, "merge must be a list"), ({"merge": [["S-low"]]}, "merge must be a list"), ({"merge": ["S-low"], "admin": ["M-low"]}, "admin has M-low"), ({"merges": []}, "holds only"), (True, "must be a table")):
            with self.subTest(table=table):
                said = check_config({"repos": {"a": {"without_me": table}}})
                self.assertIn(bad, said)
                self.assertEqual(bool(bad), bool(said))

    def test_doctor_says_what_each_repo_allows_high_risk_first(self):
        table = {"queue": ["S-low"], "merge": ["S-low", "M-low", "S-high"], "admin": ["S-low"]}
        said = [r.note for r in doctor({"lead": {"act": ["merge"]}, "repos": {"a": {"merge": "admin", "without_me": table}, "b": {}}})]
        self.assertEqual(said, ["talks and the lead queue S at low risk. Workshop merges S at high risk, M at low risk, S at low risk. Of those, S at low risk without a review by others. Your own merge skips a review by others", "only you queue. Only you merge. Your own merge needs a review by others"])
        self.assertIn("once `[lead] act` has merge", doctor({"repos": {"a": {"without_me": table}}})[0].note)


LABELLING = (  # test_label_check.py runs these in a shell too
    "gh issue edit 5 --add-label ai", "gh issue edit 5 --add-label=ai", "gh issue edit 5 --add-label 'size-m,ai'", 'gh issue edit 5 --add-label "bug, AI"', "gh issue edit --add-label ai 5", "gh issue create -t x -l ai", "gh issue create -lai", "gh issue new --label Ai",
    "gh -R o/r issue edit 5 --add-label ai", "gh issue -R o/r edit 5 --add-label a\\i", "bash -c 'gh issue edit 5 --add-label ai'", "cd /x; gh issue edit 5 --title 'a; b' --add-label ai", "L=ai; gh issue edit 5 --add-label $L", "gh issue edit 5 --add-label `cat x`", "echo ai | xargs gh issue edit 5 --add-label",
    "gh issue edit 5 \\\n  --add-label ai", "gh label edit queued --name ai", "gh api repos/o/r/issues/5/labels -f 'labels[]=ai'", "/usr/bin/gh issue edit 5 --add-label ai",
    "$(gh issue create -l ai)", "(gh issue edit 5 --add-label ai)", "gh issue edit 5 --add-label ai>/dev/null", "gh issue edit 5 --add-label ai<x", "gh issue edit 5 --add-label={ai,bug}", "gh issue edit 5 --add-label a?",
    "F=--add-label; gh issue edit 5 $F ai", 'A=--add; gh issue edit 5 "$A-label=ai"', "V=edit; gh issue $V 5 --add-label ai", 'bash -c "gh issue edit 5 $A"', "gh issue create -t \"$(gh issue edit 5 --add-label ai)\"", "gh -R o/r label -R o/r edit queued --name ai", "gh label $V queued --name ai",
)


class LeadTab(unittest.TestCase):
    def test_no_other_command_merges_or_passes_for_you(self):
        files, brief = opened(lambda tools, home: tools.open_lead(home, tickets="[ai]"))
        for command in (
            "gh pr merge", "gh pr merge 9 --admin", "gh -R o/r pr merge 9", "gh pr -R o/r merge 9", "gh stack merge 9 --yes", "/usr/bin/gh pr merge 9", "env gh pr merge 9", "GH_HOST=x gh pr merge 9", "cd /x && gh pr merge 9",
            "bash -c 'gh pr merge 9'", "sh -c 'gh api -X PUT repos/o/r/pulls/9/merge'", "bash -c 'gh api graphql -f query=x'", "gh -R o/r api -X PUT x",
            "WORKSHOP_VIA=board workshop merge u", "export WORKSHOP_VIA=board", "env -u CLAUDECODE workshop merge u", "unset CLAUDECODE", "CLAUDECODE= workshop merge u",
        ):
            for settings in files:
                self.assertTrue(refused(settings["permissions"]["deny"], "Bash", command), command)
        for command in ("workshop merge u", "gh pr view 9 --json mergeable", "gh pr -R o/r view 9 --json mergeable", "gh api repos/o/r/pulls/9", "git log --merges"):
            self.assertEqual(refused(files[0]["permissions"]["deny"], "Bash", command), [], command)
        self.assertIn("without_me", brief)

    def test_no_gh_command_adds_the_delivery_label(self):
        for command in LABELLING:
            self.assertTrue(adds_label(command, {"ai"}), command)
        for command in ("gh issue edit 5 --add-label risk-low,size-m", "gh issue list --label ai", "gh issue edit 5 --remove-label ai", "gh issue create --label bug --title \"Fix the edit box\"", "gh issue create --title 'label edit' --label bug", "(gh issue edit 5 --add-label bug)>/dev/null 2>&1", 'cd "$W" && gh issue create --label bug --body "$(cat x)" --title "costs $5"', "gh issue create -t 'ai thing' -b 'say ai' --label bug", "gh api repos/o/r/labels", "workshop queue repo/5", "git commit -m 'add label ai'"):
            self.assertFalse(adds_label(command, {"ai"}), command)

    def test_the_lead_tab_alone_has_the_label_guard_and_it_fails_closed(self):
        files, _ = opened(lambda tools, home: tools.open_lead(home))
        for settings in files:
            self.assertEqual(settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"], "workshop acting-guard lead || exit 2")
            for event, [hides] in hide_hooks().items():
                self.assertIn(hides, settings["hooks"][event])
        config = Path(self.enterContext(tempfile.TemporaryDirectory())) / "config.toml"
        call = json.dumps({"tool_name": "Bash", "tool_input": {"command": "gh issue edit 5 --add-label go"}})
        for text, said, code in (('[repos.a]\nlabel = "go"\n', call, 2), ("[repos.a]\n", call, 0), ("not toml", call, 2), ("[repos.a]\n", "not json", 2)):
            config.write_text(text, encoding="utf-8")
            with self.subTest(text=text, said=said), mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config)}), mock.patch("sys.stdin", io.StringIO(said)), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["acting-guard", "lead"]), code)


if __name__ == "__main__":
    unittest.main()
