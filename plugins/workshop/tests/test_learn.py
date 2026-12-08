import isolation  # noqa: F401
import json
import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import learn  # noqa: E402
from workshop.store import Run, Store  # noqa: E402

DAY = 86400
NOW = 1_800_000_000.0
FINDING = "The query has no tenant check.\n\nVERDICT: CHANGES_NEEDED\n"
ONE_OFF = "A typo in the log line.\n\nVERDICT: CHANGES_NEEDED\n"


def stamp(at):
    return datetime.fromtimestamp(at, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(store, key, kind, at, repo="r", **fields):
    """By hand, as the store stamps its events with the real time."""
    with (store.root / "events.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps({"at": stamp(at), "type": kind, "repo": repo, "key": key, **fields}) + "\n")


def put(store, run, name, text, at):
    path = store.files(run) / name
    path.write_text(text, encoding="utf-8")
    os.utime(path, (at, at))


def a_run(store, root, key, repo="r", files=(), **fields):
    run = Run(repo=repo, key=key, repo_path=str(root), base="main", pipeline={"name": "ticket", "steps": []}, **fields)
    store.save(run)
    for name, text, at in files:
        put(store, run, name, text, at)
    return run


def failed_rounds(store, root, now):
    """The same finding in three runs, a one-off, another repo's, a pass and a run too old to count."""
    for number, key in enumerate(("11", "12", "13"), 1):
        a_run(store, root, key, files=[("ai-review-1.md", FINDING, now - number * DAY), ("ai-review.md", "Fine now.\n\nVERDICT: PASS\n", now - number * DAY + 60)], pr=f"https://x/pull/{key}")
    a_run(store, root, "14", files=[("ai-review.md", ONE_OFF, now - DAY)])
    a_run(store, root, "15", repo="other", files=[("ai-review.md", "Another repo's.\n\nVERDICT: CHANGES_NEEDED\n", now - DAY)])
    a_run(store, root, "16", files=[("ai-review.md", "All good.\n\nVERDICT: PASS\n", now - DAY)])
    a_run(store, root, "17", files=[("ai-review.md", "Long ago.\n\nVERDICT: CHANGES_NEEDED\n", now - 91 * DAY)])


class Gathering(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.mine = self.root / "mine"
        patched = mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(self.mine / "prompts"), "WORKSHOP_REPOS": str(self.mine / "repos")})
        patched.start()
        self.addCleanup(patched.stop)
        self.store = Store(self.root / "state")

    def gather(self, key="sweep-learn-2", now=NOW):
        sweep = a_run(self.store, self.root, key, sweeping="learn")
        learn.gather(self.store, sweep, now)
        files = self.store.files(sweep)
        return (files / "rounds.md").read_text(), (files / "rounds-earlier.md").read_text(), json.loads((files / "rounds.json").read_text())

    def test_the_digest_has_this_repos_failed_rounds_of_the_last_90_days(self):
        failed_rounds(self.store, self.root, NOW)
        new, earlier, runs = self.gather()
        self.assertEqual(sorted(runs), ["11", "12", "13", "14"])
        self.assertEqual(new.count("no tenant check"), 3)
        self.assertIn("## Run 11, counts as PR https://x/pull/11", new)
        self.assertIn(f"### ai-review-1.md, {stamp(NOW - DAY)[:10]}", new)
        self.assertIn("A typo", new)
        for absent in ("Another repo's", "All good", "Fine now", "Long ago"):
            self.assertNotIn(absent, new + earlier)

    def test_a_later_sweep_sees_what_came_after_the_last_ones_start_and_can_search_the_rest(self):
        failed_rounds(self.store, self.root, NOW)
        log(self.store, "sweep-learn-1", "claimed", NOW - 1.5 * DAY)
        log(self.store, "sweep-learn-1", "swept", NOW)
        new, earlier, runs = self.gather()
        self.assertEqual((new.count("no tenant check"), earlier.count("no tenant check")), (1, 2))
        self.assertEqual({key: found["new"] for key, found in runs.items()}, {"11": True, "12": False, "13": False, "14": True})

    def test_a_dropped_sweep_moves_nothing(self):
        failed_rounds(self.store, self.root, NOW)
        log(self.store, "sweep-learn-1", "claimed", NOW - 10)
        log(self.store, "sweep-learn-1", "dropped", NOW, reason="Not now")
        log(self.store, "sweep-docs-1", "claimed", NOW - 10)
        log(self.store, "sweep-docs-1", "swept", NOW)
        self.assertEqual(self.gather()[0].count("no tenant check"), 3)

    def test_a_restarted_sweep_counts_from_the_claim_that_finished(self):
        failed_rounds(self.store, self.root, NOW)
        log(self.store, "sweep-learn-1", "claimed", NOW - 1.5 * DAY)
        log(self.store, "sweep-learn-1", "swept", NOW - 100)
        log(self.store, "sweep-learn-1", "claimed", NOW - 10)  # the same day, under the same key, and still going
        self.assertEqual(self.gather()[0].count("no tenant check"), 1)

    def test_the_failed_qa_output_is_the_one_written_by_then_not_a_later_pass(self):
        a_run(self.store, self.root, "11", files=[("qa-1.md", "x" * 5000 + "AssertionError: tenant", NOW - 300), ("qa.md", "all passed", NOW - 100)])
        log(self.store, "11", "step", NOW - 299, step="qa", state="done", verdict="FAILED")
        log(self.store, "11", "step", NOW - 99, step="qa", state="done", verdict="PASS")
        new = self.gather()[0]
        self.assertIn("qa-1.md, qa failed", new)
        self.assertIn("AssertionError: tenant", new)
        self.assertNotIn("all passed", new)
        self.assertNotIn("x" * 3000, new)

    def test_your_rejections_passes_and_rework_are_rounds(self):
        a_run(self.store, self.root, "11", files=[("feedback.md", "Use the tenant helper.", NOW - 50), ("rework-plan.md", "Redo the query.", NOW - 40), ("prompt-implement-1.md", "Method.\n\nVERDICT: FAILED\n", NOW - 30)])
        log(self.store, "11", "rejected", NOW - 50, note="No tenant check")
        log(self.store, "11", "passed", NOW - 20, step="ai-review", note="That finding is wrong")
        new = self.gather()[0]
        for found in ("Use the tenant helper.", "Redo the query.", "No tenant check", "you passed the stopped ai-review step", "That finding is wrong"):
            self.assertIn(found, new)
        self.assertNotIn("Method.", new)

    def test_what_people_said_on_a_pr_is_in_it(self):
        a_run(self.store, self.root, "11", files=[("context.md", "sam: where's the tenant check?", NOW - 50)])
        brief = "# reply-9: Title\n\n" + "My description. " * 1000 + "\n\n## Thread on a.py:3, answered with comment 7\n\nsam: tenant check again"
        a_run(self.store, self.root, "reply-9", replying=True, pr="https://x/pull/9", files=[("brief-1.md", brief, NOW - 40)])
        new = self.gather()[0]
        self.assertIn("where's the tenant check?", new)
        self.assertIn("sam: tenant check again", new)
        self.assertNotIn("My description", new)

    def test_a_later_reply_brings_only_what_the_earlier_ones_didnt_have(self):
        first = "# reply-9: Title\n\n## On the PR, answered with comment null\n\nsam: where's the check?"
        run = a_run(self.store, self.root, "reply-9", replying=True, files=[("brief-1.md", first, NOW - 3 * DAY), ("brief.md", first, NOW - 10)])
        log(self.store, "sweep-learn-1", "claimed", NOW - DAY)
        log(self.store, "sweep-learn-1", "swept", NOW - DAY + 1)
        new, earlier, runs = self.gather()
        self.assertEqual((new.count("where's the check?"), earlier.count("where's the check?"), runs["reply-9"]["new"]), (0, 1, False))
        put(self.store, run, "brief.md", first + "\n\n## Thread on a.py:3, answered with comment 7\n\nkim: and here", NOW - 10)
        new, earlier, runs = self.gather()
        self.assertTrue(runs["reply-9"]["new"])
        self.assertIn("## Thread on a.py:3, answered with comment 7\n\nkim: and here", new)
        self.assertNotIn("where's the check?", new)
        self.assertNotIn("## On the PR", new)

    def test_the_same_words_said_again_are_new_and_briefs_are_read_oldest_first(self):
        once = "# reply-9: Title\n\n## On the PR, answered with comment null\n\nsam: still failing"
        a_run(self.store, self.root, "reply-9", replying=True, files=[("brief-2.md", once, NOW - 3 * DAY), ("brief-10.md", f"{once}\n\nsam: still failing", NOW - 10)])
        log(self.store, "sweep-learn-1", "claimed", NOW - DAY)
        log(self.store, "sweep-learn-1", "swept", NOW - DAY + 1)
        new, earlier, _ = self.gather()
        self.assertEqual((new.count("still failing"), earlier.count("still failing")), (1, 1))

    def test_a_reply_with_nobodys_comment_open_has_no_rounds(self):
        a_run(self.store, self.root, "reply-9", replying=True, files=[("brief.md", "# reply-9: Title\n\nMy description.", NOW - 40)])
        self.assertEqual(self.gather()[2], {})

    def test_a_review_of_someones_pr_counts_only_once_you_posted_it(self):
        found = "Blocking.\n\nVERDICT: COMMENT\n"
        a_run(self.store, self.root, "pr-1", reviewing=True, files=[("ai-review.md", found, NOW - 50)])
        self.assertEqual(self.gather()[2], {})
        log(self.store, "pr-1", "posted", NOW - 40)
        put(self.store, self.store.load("r", "pr-1"), "ai-review-2.md", "A later draft.\n\nVERDICT: REQUEST_CHANGES\n", NOW - 10)
        new = self.gather()[0]
        self.assertIn("Blocking.", new)
        self.assertNotIn("A later draft", new)

    def test_a_comment_verdict_on_your_own_work_isnt_a_finding(self):
        a_run(self.store, self.root, "11", files=[("security.md", "Fine.\n\nVERDICT: COMMENT\n", NOW - 50)])
        self.assertEqual(self.gather()[2], {})

    def test_runs_on_one_pr_and_a_ticket_with_its_prep_run_count_once(self):
        url = "https://x/pull/9"
        round_ = [("ai-review.md", FINDING, NOW - 50)]
        a_run(self.store, self.root, "78", pr=url, files=round_)
        a_run(self.store, self.root, "fix-9", pr=url, fixing=True, files=round_)
        a_run(self.store, self.root, "prep-78", preparing=True, files=round_)
        a_run(self.store, self.root, "prep-79", preparing=True, files=round_)
        self.assertEqual({key: found["pr"] for key, found in self.gather()[2].items()}, {"78": url, "fix-9": url, "prep-78": url, "prep-79": "79"})

    def test_how_it_was_built_comes_only_with_a_failed_round(self):
        a_run(self.store, self.root, "11", files=[("ai-review.md", FINDING, NOW - 50), ("implement.md", "Started it with make dev." + "y" * 4000, NOW - 60)])
        a_run(self.store, self.root, "12", files=[("context.md", "sam: thanks", NOW - 50), ("implement.md", "Started it with npm.", NOW - 60)])
        new = self.gather()[0]
        self.assertIn("make dev", new)
        self.assertNotIn("y" * 3000, new)
        self.assertNotIn("with npm", new)

    def test_a_build_report_alone_doesnt_make_a_run_new(self):
        a_run(self.store, self.root, "11", files=[("ai-review.md", FINDING, NOW - 3 * DAY), ("implement.md", "Built.", NOW - 10)])
        log(self.store, "sweep-learn-1", "claimed", NOW - DAY)
        log(self.store, "sweep-learn-1", "swept", NOW - DAY + 1)
        self.assertFalse(self.gather()[2]["11"]["new"])

    def test_it_says_whats_already_in_place(self):
        workflow = self.mine / "workflow.md"
        (self.mine / "prompts").mkdir(parents=True)
        workflow.write_text("# Mine\n\n## Standing decisions\n\n- Use dev.\n")
        (self.mine / "prompts" / "ai-review.md").write_text("My method.")
        log(self.store, "11", "lead_answered", NOW - DAY, rule="Use dev.")
        log(self.store, "sweep-learn-1", "created", NOW - DAY, ticket="42", title="Check the tenant")
        log(self.store, "sweep-docs-1", "created", NOW - DAY, ticket="43")
        new = self.gather()[0]
        self.assertIn(f"Standing decisions, in `{workflow}`", new)
        self.assertIn(f"- `ai-review.md`: yours, `{self.mine / 'prompts' / 'ai-review.md'}`", new)
        self.assertIn("## Decision lines the lead agent answered from, last 90 days\n\n- Use dev.", new)
        self.assertIn("- 42: Check the tenant", new)
        self.assertNotIn("43", new.split("## Tickets earlier learn sweeps filed")[1])
        self.assertNotIn("My method", new)


class Decisions(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "workflow.md"

    def test_a_line_joins_the_standing_decisions(self):
        self.path.write_text("# Mine\n\n## Standing decisions\n\n- Use dev.\n")
        learn.add_decision(self.path, "Ask first.")
        self.assertEqual(learn.decisions(self.path), "- Use dev.\n- Ask first.")

    def test_a_wrapped_decision_goes_whole(self):
        self.path.write_text("## Standing decisions\n\n- Use dev\n\n  for tests.\n- Ask first.\n")
        self.assertTrue(learn.remove_decision(self.path, "Use dev for tests."))
        self.assertEqual(self.path.read_text(), "## Standing decisions\n\n- Ask first.\n")

    def test_part_of_a_wrapped_decision_isnt_removed(self):
        text = "## Standing decisions\n\n- Use dev\n  for tests.\n"
        self.path.write_text(text)
        for part in ("Use dev", "for tests."):
            self.assertFalse(learn.remove_decision(self.path, part))
        self.assertEqual(self.path.read_text(), text)

    def test_a_bullet_under_another_can_be_removed_alone(self):
        self.path.write_text("## Standing decisions\n\n- Use dev.\n  - Ask first.\n")
        self.assertTrue(learn.remove_decision(self.path, "Ask first."))
        self.assertEqual(self.path.read_text(), "## Standing decisions\n\n- Use dev.\n")

    def test_a_line_outside_the_standing_decisions_stays(self):
        text = "- Use dev.\n\n## Reviews\n\n- Use dev.\n"
        self.path.write_text(text)
        self.assertFalse(learn.remove_decision(self.path, "Use dev."))
        self.assertEqual(self.path.read_text(), text)


if __name__ == "__main__":
    unittest.main()
