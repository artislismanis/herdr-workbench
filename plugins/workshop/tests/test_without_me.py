"""`[repos.<name>.without_me]`: what workshop merges with no person, and how it tells a person's merge from the lead's."""

import isolation  # noqa: F401
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.__main__ import main  # noqa: E402
from workshop.engine_base import DROPPED, MERGE_HEADS, MERGES, MERGING  # noqa: E402
from workshop.features.without_me import check_config, doctor  # noqa: E402
from workshop.merging import finish_merges, merge, merge_listed  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import PrepareSource  # noqa: E402
from workshop.without_me import by_person  # noqa: E402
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
        self.refuses("isn't approved")
        self.tools.pr["reviewDecision"] = "APPROVED"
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

    def test_a_pr_no_ticket_run_opened_a_stack_and_no_merge_in_act_wait_too(self):
        self.refuses("leaves out merge", act=())
        self.tools.stacked = True
        self.refuses("in a stack")
        self.run_.pr = ""
        self.engine.save(self.run_)
        self.refuses("no run of workshop opened it")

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
        table = {"merge": ["S-low", "M-low", "S-high"], "admin": ["S-low"]}
        said = [r.note for r in doctor({"lead": {"act": ["merge"]}, "repos": {"a": {"merge": "admin", "without_me": table}, "b": {}}})]
        self.assertEqual(said, ["workshop merges S at high risk, M at low risk, S at low risk. Of those, S at low risk without a review by others. Your own merge skips a review by others", "only you merge. Your own merge needs a review by others"])
        self.assertIn("once `[lead] act` has merge", doctor({"repos": {"a": {"without_me": table}}})[0].note)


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


if __name__ == "__main__":
    unittest.main()
