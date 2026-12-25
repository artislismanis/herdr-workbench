import isolation  # noqa: F401
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import learn  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Run, Store  # noqa: E402

DAY = 86400
NOW = 1_800_000_000.0


def found(where, what="The query has no tenant check.", kind="blocking"):
    return f"## Findings\n\n### F1 ({where}) {kind}: {what}\n\nVERDICT: CHANGES_NEEDED\n"


FINDING = found("app/query.py:3")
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
        self.read = mock.Mock()  # what followed a PR, which only a logged revert or fix reads

    def gather(self, key="sweep-learn-2", now=NOW):
        """Each digest with the reports it links after it, and the runs."""
        sweep = a_run(self.store, self.root, key, sweeping="learn")
        learn.gather(self.store, sweep, now, lambda run: lambda text, theirs: text, self.read)
        self.files = self.store.files(sweep)
        index = json.loads((self.files / "rounds.json").read_text())
        self.corrections = index.pop("corrections")
        return self.followed("rounds.md"), self.followed("rounds-earlier.md"), index

    def linked(self, digest):
        """Each line that links a report, with what it links: the report, and for a reply the whole brief."""
        found = []
        for line in (self.files / digest).read_text().splitlines():
            paths = [Path(one) for one in re.findall(r"`([^`]+)`", line) if one.startswith(f"{self.files / 'rounds'}/")]
            if line.startswith("- ") and paths:
                self.assertEqual([path for path in paths if not path.is_file()], [])
                found.append((line, paths))
        return found

    def followed(self, digest):
        return "\n".join([(self.files / digest).read_text(), *(paths[0].read_text() for _, paths in self.linked(digest))])

    def test_a_file_with_findings_on_two_prs_is_a_correction(self):
        failed_rounds(self.store, self.root, NOW)
        new = self.gather()[0]
        self.assertEqual(list(self.corrections), ["review:blocking:app.query.py"])
        one = self.corrections["review:blocking:app.query.py"]
        self.assertEqual((sorted(one["prs"]), one["runs"], one["state"]), ([f"https://x/pull/{n}" for n in (11, 12, 13)], ["11", "12", "13"], ""))
        self.assertIn("| `review:blocking:app.query.py` | 3 | 11, 12, 13 |", new)

    def test_a_posted_review_of_someones_pr_counts_by_its_notes(self):
        notes = json.dumps([{"file": "db/rows.py", "line": 2, "note": "blocking: unscoped"}, {"file": "a.py", "line": 1, "note": "nit: name"}])
        for key in ("pr-1", "pr-2"):
            a_run(self.store, self.root, key, reviewing=True, files=[("ai-review.md", "Unscoped.\n\nVERDICT: REQUEST_CHANGES\n", NOW - 50), ("notes.json", notes, NOW - 50)])
        self.gather()
        self.assertEqual(self.corrections, {})  # drafts until you post them
        for key in ("pr-1", "pr-2"):
            log(self.store, key, "posted", NOW - 40)
        self.gather()
        self.assertEqual(list(self.corrections), ["review:blocking:db.rows.py"])

    def test_two_runs_of_one_pr_are_no_correction(self):
        for key in ("11", "fix-11"):
            a_run(self.store, self.root, key, pr="https://x/pull/11", files=[("ai-review.md", FINDING, NOW - 50)])
        self.gather()
        self.assertEqual(self.corrections, {})

    def test_the_area_is_the_notes_then_the_heading_then_the_text_and_else_nothing(self):
        for key in ("11", "12"):
            work = f"/trees/{key}"
            a_run(self.store, self.root, key, worktree=work, files=[
                ("ai-review.md", f"## Findings\n\n### F1 blocking: Unscoped.\n\nSee {work}/db/Deep Query.py and `{work}/db/rows.py:9`.\n\n### F2 needs you: A redesign.\n\nVERDICT: NEEDS_YOU\n", NOW - 50),
                ("security.md", "## Findings\n\n### F1 blocking: No file at all, see https://x.com:443/a\n\n### F2 (a.py:1) note: Fine.\n\n## Checked and dropped\n\n- (b.py:2)\n\nVERDICT: CHANGES_NEEDED\n", NOW - 50),
            ])
        self.gather()
        self.assertEqual(list(self.corrections), ["review:blocking:db.rows.py"])
        for key in ("11", "12"):
            put(self.store, self.store.load("r", key), "notes-1.json", json.dumps([{"file": "db/query.py", "line": 4, "note": "needs you: redesign"}]), NOW - 50)
        self.gather()
        self.assertEqual(list(self.corrections), ["review:blocking:db.rows.py", "review:needs-you:db.query.py"])

    def test_stops_and_failed_qa_are_corrections_by_kind_and_file(self):
        for key in ("11", "12"):
            a_run(self.store, self.root, key, files=[("qa-1.md", "tests/test_tenant.py:8: AssertionError", NOW - 300)])
            log(self.store, key, "step", NOW - 299, step="qa", state="done", verdict="FAILED")
            log(self.store, key, "held", NOW - 200, held_as="stop", reason="qa ran past its time limit")
            log(self.store, key, "held", NOW - 150, held_as="stop", reason="qa process died without an exit code. See qa.md.")
            log(self.store, key, "held", NOW - 100, held_as="stop", reason="Something odd")
        new = self.gather()[0]
        self.assertEqual(list(self.corrections), ["qa:tests.test_tenant.py", "stop:command-died", "stop:time-limit"])
        self.assertIn("### stopped, time limit", new)
        self.assertNotIn("Something odd", new)

    KEY = "review:blocking:app.query.py"

    def record(self, at, state, run="sweep-learn-1", **fields):
        log(self.store, run, "correction", at, correction=self.KEY, state=state, **fields)

    def held(self):
        row = next(line for line in self.gather()[0].splitlines() if line.startswith(f"| `{self.KEY}`"))
        return row.split("| ")[-1].rstrip(" |")

    def test_a_key_is_open_until_its_sweep_ends_or_its_guard_lands(self):
        failed_rounds(self.store, self.root, NOW)
        self.record(NOW - 90, "proposed")
        self.assertIn("already proposed", self.held())
        log(self.store, "sweep-learn-1", "dropped", NOW - 80, reason="Not now")
        self.assertEqual(self.held(), "yes")
        self.record(NOW - 70, "proposed")
        log(self.store, "sweep-learn-1", "swept", NOW - 60)  # ended with no answer for it
        self.assertEqual(self.held(), "yes")
        self.record(NOW - 50, "approved", work_item="42")
        self.assertIn("approved as 42", self.held())
        log(self.store, "42", "landed", NOW - 30, state="merged")
        self.assertIn("landed", self.held())

    RELEASED = "its work item 42 was closed or dropped"

    def approved(self):
        failed_rounds(self.store, self.root, NOW)
        self.record(NOW - 90, "approved", work_item="42")

    def test_a_closed_pr_releases_its_key(self):
        self.approved()
        log(self.store, "42", "landed", NOW - 80, state="closed")
        self.assertIn(self.RELEASED, self.held())

    def test_a_dropped_run_releases_its_key(self):
        self.approved()
        log(self.store, "prep-42", "dropped", NOW - 80, reason="Not now")
        self.assertIn("approved as 42", self.held())
        log(self.store, "42", "dropped", NOW - 70, reason="The work item was closed.")
        self.assertIn(self.RELEASED, self.held())

    def test_a_released_key_comes_back_only_once_it_shows_on_two_prs_since(self):
        self.approved()
        a_run(self.store, self.root, "18", files=[("ai-review.md", FINDING, NOW - 80)])
        log(self.store, "42", "dropped", NOW - 70, reason="Not now")  # after that PR, so it doesn't count
        a_run(self.store, self.root, "19", files=[("ai-review.md", FINDING, NOW - 60)])
        self.assertIn(self.RELEASED, self.held())
        a_run(self.store, self.root, "20", files=[("ai-review.md", FINDING, NOW - 50)])
        self.assertEqual(self.held(), "yes")

    def test_a_merge_blocks_a_release(self):
        self.approved()
        log(self.store, "42", "merged", NOW - 80)
        log(self.store, "42", "dropped", NOW - 70, reason="The checks after the merge")
        self.assertIn("approved as 42", self.held())

    def test_a_restarted_run_holds_its_key_again(self):
        self.approved()
        log(self.store, "42", "dropped", NOW - 80, reason="Not now")
        log(self.store, "42", "claimed", NOW - 70, restart=True)
        self.assertIn("approved as 42", self.held())

    def test_a_rejected_key_comes_back_only_once_it_shows_on_two_prs_again(self):
        failed_rounds(self.store, self.root, NOW)  # PRs 11, 12 and 13, one, two and three days ago
        self.record(NOW - 90, "rejected")
        self.assertIn("you rejected it", self.held())
        a_run(self.store, self.root, "18", files=[("ai-review.md", FINDING, NOW - 80)])
        self.assertIn("you rejected it", self.held())  # one new PR
        a_run(self.store, self.root, "19", files=[("ai-review.md", FINDING, NOW - 70)])
        self.assertEqual(self.held(), "yes")

    def test_a_dropped_proposal_leaves_an_earlier_rejection_standing(self):
        failed_rounds(self.store, self.root, NOW)
        self.record(NOW - 90, "rejected")
        self.record(NOW - 80, "proposed", run="sweep-learn-3")
        log(self.store, "sweep-learn-3", "dropped", NOW - 70, reason="Not now")
        self.assertIn("you rejected it", self.held())

    def test_the_digest_has_this_repos_failed_rounds_of_the_last_90_days(self):
        failed_rounds(self.store, self.root, NOW)
        new, earlier, runs = self.gather()
        self.assertEqual(sorted(runs), ["11", "12", "13", "14"])
        self.assertEqual(new.count("no tenant check"), 3)
        self.assertIn("## Run 11, counts as PR https://x/pull/11", new)
        self.assertIn(f"- ai-review-1.md, {stamp(NOW - DAY)[:10]}, CHANGES_NEEDED, ", new)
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
        self.assertIn("x" * 5000, new)

    def test_your_rejections_passes_and_rework_are_rounds(self):
        a_run(self.store, self.root, "11", files=[("feedback.md", "Use the tenant helper.", NOW - 50), ("rework-plan.md", "Redo the query.", NOW - 40), ("prompt-build-1.md", "Method.\n\nVERDICT: FAILED\n", NOW - 30)])
        log(self.store, "11", "rejected", NOW - 50, note="No tenant check", by="person")
        log(self.store, "11", "overridden", NOW - 20, step="ai-review", note="That finding is wrong", by="person")
        new = self.gather()[0]
        for found in ("Use the tenant helper.", "Redo the query.", "No tenant check", "you passed the stopped ai-review step", "That finding is wrong"):
            self.assertIn(found, new)
        self.assertNotIn("Method.", new)

    def test_what_people_said_on_a_pr_is_in_it(self):
        a_run(self.store, self.root, "11", files=[("context.md", "sam: where's the tenant check?", NOW - 50)])
        brief = "# reply-9: Title\n\n" + "My description. " * 1000 + "\n\n## Thread on a.py:3, answered with comment 7\n\nsam: tenant check again"
        a_run(self.store, self.root, "reply-9", replying=True, pr="https://x/pull/9", files=[("work-item-1.md", brief, NOW - 40)])
        new = self.gather()[0]
        self.assertIn("where's the tenant check?", new)
        self.assertIn("sam: tenant check again", new)
        self.assertNotIn("My description", new)

    def test_a_later_reply_brings_only_what_the_earlier_ones_didnt_have(self):
        first = "# reply-9: Title\n\n## On the PR, answered with comment null\n\nsam: where's the check?"
        run = a_run(self.store, self.root, "reply-9", replying=True, files=[("work-item-1.md", first, NOW - 3 * DAY), ("work-item.md", first, NOW - 10)])
        log(self.store, "sweep-learn-1", "claimed", NOW - DAY)
        log(self.store, "sweep-learn-1", "swept", NOW - DAY + 1)
        new, earlier, runs = self.gather()
        self.assertEqual((new.count("where's the check?"), earlier.count("where's the check?"), runs["reply-9"]["new"]), (0, 1, False))
        put(self.store, run, "work-item.md", first + "\n\n## Thread on a.py:3, answered with comment 7\n\nkim: and here", NOW - 10)
        new, earlier, runs = self.gather()
        self.assertTrue(runs["reply-9"]["new"])
        self.assertIn("## Thread on a.py:3, answered with comment 7\n\nkim: and here", new)
        self.assertNotIn("where's the check?", new)
        self.assertNotIn("## On the PR", new)

    def test_the_same_words_said_again_are_new_and_briefs_are_read_oldest_first(self):
        once = "# reply-9: Title\n\n## On the PR, answered with comment null\n\nsam: still failing"
        a_run(self.store, self.root, "reply-9", replying=True, files=[("work-item-2.md", once, NOW - 3 * DAY), ("work-item-10.md", f"{once}\n\nsam: still failing", NOW - 10)])
        log(self.store, "sweep-learn-1", "claimed", NOW - DAY)
        log(self.store, "sweep-learn-1", "swept", NOW - DAY + 1)
        new, earlier, _ = self.gather()
        self.assertEqual((new.count("still failing"), earlier.count("still failing")), (1, 1))

    def test_a_reply_with_nobodys_comment_open_has_no_rounds(self):
        a_run(self.store, self.root, "reply-9", replying=True, files=[("work-item.md", "# reply-9: Title\n\nMy description.", NOW - 40)])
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

    def test_runs_on_one_pr_and_a_work_item_with_its_prep_run_count_once(self):
        url = "https://x/pull/9"
        round_ = [("ai-review.md", FINDING, NOW - 50)]
        a_run(self.store, self.root, "78", pr=url, files=round_)
        a_run(self.store, self.root, "fix-9", pr=url, fixing=True, files=round_)
        a_run(self.store, self.root, "prep-78", preparing=True, files=round_)
        a_run(self.store, self.root, "prep-79", preparing=True, files=round_)
        self.assertEqual({key: found["pr"] for key, found in self.gather()[2].items()}, {"78": url, "fix-9": url, "prep-78": url, "prep-79": "79"})

    def test_how_it_was_built_comes_only_with_a_failed_round(self):
        a_run(self.store, self.root, "11", files=[("ai-review.md", FINDING, NOW - 50), ("build.md", "Started it with make dev." + "y" * 4000, NOW - 60)])
        a_run(self.store, self.root, "12", files=[("context.md", "sam: thanks", NOW - 50), ("build.md", "Started it with npm.", NOW - 60)])
        new = self.gather()[0]
        self.assertIn("make dev", new)
        self.assertIn("y" * 4000, new)
        self.assertNotIn("with npm", new)

    def test_a_build_report_alone_doesnt_make_a_run_new(self):
        a_run(self.store, self.root, "11", files=[("ai-review.md", FINDING, NOW - 3 * DAY), ("build.md", "Built.", NOW - 10)])
        log(self.store, "sweep-learn-1", "claimed", NOW - DAY)
        log(self.store, "sweep-learn-1", "swept", NOW - DAY + 1)
        self.assertFalse(self.gather()[2]["11"]["new"])

    def test_a_long_review_report_is_copied_byte_for_byte(self):
        report = "Checked a lot.\r\n" * 800 + found("app/query.py:3") + "\n"
        run = a_run(self.store, self.root, "11", files=[("ai-review.md", report, NOW - 50)])
        self.gather()
        [(line, [copy])] = self.linked("rounds.md")
        self.assertGreater(len(report), 12_000)
        self.assertEqual(copy, self.files / "rounds" / "11" / "ai-review.md")
        self.assertEqual(copy.read_bytes(), (self.store.files(run) / "ai-review.md").read_bytes())
        self.assertIn(f"CHANGES_NEEDED, {copy.stat().st_size:,} bytes", line)

    def test_a_long_build_report_and_qa_output_are_reached_whole(self):
        build, output = "Built.\n" + "b" * 4000 + "\nThe end of the build.", "Start of qa.\n" + "q" * 9000 + "\nAssertionError"
        a_run(self.store, self.root, "11", files=[("qa-1.md", output, NOW - 300), ("build.md", build, NOW - 400)])
        log(self.store, "11", "step", NOW - 299, step="qa", state="done", verdict="FAILED")
        self.gather()
        reports = {paths[0].name: (line, paths[0].read_text()) for line, paths in self.linked("rounds.md")}
        self.assertEqual({name: text for name, (_, text) in reports.items()}, {"build.md": build, "qa-1.md": output})
        self.assertIn("qa-1.md, qa failed", reports["qa-1.md"][0])

    def test_every_round_of_the_window_is_listed_in_one_index_or_the_other(self):
        a_run(self.store, self.root, "11", files=[("ai-review-1.md", FINDING, NOW - 3 * DAY), ("security.md", ONE_OFF, NOW - 50), ("feedback.md", "Use the helper.", NOW - 40), ("ai-review-0.md", FINDING, NOW - 91 * DAY)])
        log(self.store, "11", "held", NOW - 3 * DAY, held_as="stop", reason="qa ran past its time limit")
        log(self.store, "11", "rejected", NOW - 30, note="No tenant check", by="person")
        log(self.store, "sweep-learn-1", "claimed", NOW - DAY)
        log(self.store, "sweep-learn-1", "swept", NOW - DAY + 1)
        self.gather()
        names = {digest: [paths[0].name for _, paths in self.linked(digest)] for digest in ("rounds.md", "rounds-earlier.md")}
        self.assertEqual(names, {"rounds.md": ["security.md", "feedback.md"], "rounds-earlier.md": ["ai-review-1.md"]})
        new, earlier = ((self.files / digest).read_text() for digest in names)
        self.assertIn(f"### you rejected it, {stamp(NOW)[:10]}\n\n~~~~~~\nNo tenant check\n~~~~~~", new)
        self.assertIn("~~~~~~\nqa ran past its time limit\n~~~~~~", earlier)

    def test_a_long_qa_outputs_key_is_read_where_it_fails(self):
        for key in ("11", "12"):
            output = "lib/setup.py:1: warning\n" + "." * 5000 + "\ntests/test_tenant.py:8: AssertionError"
            a_run(self.store, self.root, key, files=[("qa-1.md", output, NOW - 300)])
            log(self.store, key, "step", NOW - 299, step="qa", state="done", verdict="FAILED")
        self.gather()
        self.assertEqual(list(self.corrections), ["qa:tests.test_tenant.py"])

    def test_a_reply_briefs_line_says_what_it_leaves_out_and_links_the_whole_one(self):
        brief = "# reply-9: Title\n\nMy description.\n\n## On the PR, answered with comment null\n\nsam: where's the check?"
        a_run(self.store, self.root, "reply-9", replying=True, files=[("work-item-1.md", brief, NOW - 50)])
        self.gather()
        [(line, [part, whole])] = self.linked("rounds.md")
        self.assertIn(f"your own description and what was already said are left out; the whole brief: `{whole}`", line)
        self.assertNotIn("My description", part.read_text())
        self.assertEqual((whole.name, whole.read_text()), ("work-item-1.whole.md", brief))

    def test_gathering_again_drops_the_copies_that_left_the_window(self):
        a_run(self.store, self.root, "11", files=[("ai-review.md", FINDING, NOW - 89 * DAY)])
        a_run(self.store, self.root, "12", files=[("ai-review.md", FINDING, NOW - DAY)])
        self.gather()
        (self.files / "sweep.md").write_text("Mine.")
        self.gather(now=NOW + 2 * DAY)
        self.assertEqual([path.name for path in (self.files / "rounds").iterdir()], ["12"])
        self.assertEqual((self.files / "sweep.md").read_text(), "Mine.")

    def test_a_rule_in_the_standards_file_counts_as_in_place(self):
        repo = Path(tempfile.mkdtemp())
        (repo / ".workshop").mkdir()
        (repo / ".workshop" / "standards.md").write_text("- `T1` No catch-all except.\n")
        run = Run(repo="r", key="sweep-learn-1", repo_path=str(repo), base="main", pipeline={}, branch="b")
        self.assertTrue(learn._in_place(run, "`T1` No catch-all except."))
        self.assertFalse(learn._in_place(run, "`T2` Something else."))

    def test_a_rule_in_agents_md_counts_as_in_place(self):
        repo = Path(tempfile.mkdtemp())
        (repo / "AGENTS.md").write_text("- Use tabs.\n")
        run = Run(repo="r", key="sweep-learn-1", repo_path=str(repo), base="main", pipeline={}, branch="b")
        self.assertTrue(learn._in_place(run, "Use tabs."))

    def test_it_says_whats_already_in_place(self):
        workflow = self.mine / "workflow.md"
        (self.mine / "prompts").mkdir(parents=True)
        workflow.write_text("# Mine\n\n## Standing decisions\n\n- Use dev.\n")
        (self.mine / "prompts" / "ai-review.md").write_text("My method.")
        log(self.store, "11", "lead_answered", NOW - DAY, rule="Use dev.")
        log(self.store, "sweep-learn-1", "created", NOW - DAY, work_item="42", title="Check the tenant")
        log(self.store, "sweep-docs-1", "created", NOW - DAY, work_item="43")
        new = self.gather()[0]
        self.assertIn(f"Standing decisions, in `{workflow}`", new)
        self.assertIn(f"- `ai-review.md`: yours, `{self.mine / 'prompts' / 'ai-review.md'}`", new)
        self.assertIn("## Decision lines the Operator answered from, last 90 days\n\n- Use dev.", new)
        self.assertIn("- 42: Check the tenant", new)
        self.assertNotIn("43", new.split("## Work items earlier learn sweeps filed")[1])
        self.assertNotIn("My method", new)


class Decisions(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "workflow.md"

    def test_a_line_joins_the_standing_decisions(self):
        self.path.write_text("# Mine\n\n## Standing decisions\n\n- Use dev.\n")
        learn.add_decision(self.path, "Ask first.")
        self.assertEqual(learn.decisions(self.path), "- Use dev.\n- Ask first.")

    def test_a_line_that_holds_a_secret_is_refused_without_repeating_it(self):
        text, token = "## Standing decisions\n\n- Use dev.\n", "ghp_" + "a1B2c3D4e5F6" * 3
        self.path.write_text(text)
        with self.assertRaisesRegex(ToolError, "looks like a GitHub token") as refused:
            learn.add_decision(self.path, f"Sign in with {token}.")
        self.assertNotIn(token, str(refused.exception))
        self.assertEqual(self.path.read_text(), text)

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
