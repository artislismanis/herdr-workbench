import isolation  # noqa: F401
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.outcomes import WINDOW, due, fixes, reverts  # noqa: E402

AT = datetime(2026, 11, 2, tzinfo=UTC).timestamp()
MERGE = "a" * 40


def found(message, at=AT + 60, number="31", merge=MERGE):
    return [commit for commit, _ in reverts([("r1", at, message)], "o/r", number, merge, AT)]


def mention(title="Fix it", number=40, after=60, repo="o/r", body="", event="cross-referenced"):
    stamp = (datetime.fromtimestamp(AT, UTC) + timedelta(seconds=after)).strftime("%Y-%m-%dT%H:%M:%SZ") if after is not None else None
    url = f"https://github.com/{repo}/pull/{number}"
    return {"event": event, "source": {"issue": {"title": title, "body": body, "pull_request": {"html_url": url, "merged_at": stamp}}}}


def fixed(*items, reverted=()):
    return fixes(list(items), "o/r", "31", MERGE, AT, list(reverted))


class Reverts(unittest.TestCase):
    def test_each_wording_git_and_github_write_is_found(self):
        for message in (f'Revert "A change"\n\nThis reverts commit {MERGE}.\n', "Undo it\n\nReverts o/r#31\n", 'Revert "269 A change (#31)"', 'Revert "269 A change (#31)" (#40)\n\nWhy.'):
            with self.subTest(message):
                self.assertEqual(found(message), ["r1"])

    def test_what_reverts_something_else_isnt(self):
        for message in ("Reverts o/r#317", "Reverts other/r#31", 'Revert "A change (#317)"', "This reverts commit " + "b" * 40, "A change (#31)", "See o/r#31"):
            with self.subTest(message):
                self.assertEqual(found(message), [])

    def test_a_revert_of_the_revert_puts_it_back(self):
        for subject in ('Revert "Revert "A change (#31)""', 'Reapply "A change (#31)"'):
            self.assertEqual(found(f"{subject}\n\nReverts o/r#31"), [])

    def test_a_line_from_before_the_merge_commit_was_logged_matches_by_number_only(self):
        self.assertEqual(found("This reverts commit .", merge=""), [])
        self.assertEqual(found("Reverts o/r#31", merge=""), ["r1"])

    def test_only_inside_the_window_and_the_first_one_first(self):
        self.assertEqual([found("Reverts o/r#31", at) for at in (AT - 1, AT + WINDOW, AT + WINDOW + 1)], [[], ["r1"], []])
        commits = [("late", AT + 90, "Reverts o/r#31"), ("early", AT + 30, "Reverts o/r#31")]
        self.assertEqual([c for c, _ in reverts(commits, "o/r", "31", MERGE, AT)], ["early", "late"])


class Fixes(unittest.TestCase):
    def test_a_merged_pr_titled_as_a_fix_follows_it_up(self):
        for word in ("Fix", "fixes", "Fixed:", "Hotfix", "bug", "A bugfix", "regression", "Partly revert"):
            with self.subTest(word):
                self.assertEqual(fixed(mention(f"{word} the thing")), ["https://github.com/o/r/pull/40"])

    def test_a_mention_alone_isnt_a_fix(self):
        self.assertEqual(fixed(mention("Add a prefix"), mention("Debug output"), mention(event="referenced")), [])

    def test_only_another_pr_of_this_repo_counts(self):
        issue = {"event": "cross-referenced", "source": {"issue": {"title": "Fix it", "html_url": "https://github.com/o/r/issues/40"}}}
        self.assertEqual(fixed(mention(repo="other/r"), mention(number=31), mention(after=None), issue, {"event": "cross-referenced", "source": None}), [])

    def test_only_one_merged_inside_the_window(self):
        self.assertEqual([bool(fixed(mention(after=after))) for after in (-60, 60, WINDOW, WINDOW + 60)], [False, True, True, False])

    def test_a_revert_counts_only_as_a_revert(self):
        self.assertEqual(fixed(mention('Revert "A change (#31)"')), [])
        self.assertEqual(fixed(mention('Revert "A change"', body="Reverts o/r#31")), [])
        for message in ('Revert "A change" (#40)\n\nThis reverts commit x.', "Merge pull request #40 from o/revert"):
            self.assertEqual(fixed(mention('Revert "A change"'), reverted=[("r1", message)]), [])
        self.assertEqual(len(fixed(mention('Revert "A change (#31)"', number=41), mention(number=42), reverted=[("r1", 'Revert "A change (#31)"')])), 1)


class Due(unittest.TestCase):
    def test_each_merged_pr_until_a_day_past_the_window_even_after_a_restart(self):
        def run(number, merged_at):
            pr = f"https://github.com/o/r/pull/{number}"
            return [{"type": kind, "repo": "r", "key": "7", **fields} for kind, fields in (("claimed", {}), ("finished", {"pr": pr}), ("merged", {"at": "2026-11-02T00:00:00Z", "merged_at": merged_at}))]

        events = [*run(1, AT - WINDOW - 90000), *run(2, AT - WINDOW), *run(3, None)]
        self.assertEqual([m.pr[-1] for m in due(events, AT)], ["2", "3"])


if __name__ == "__main__":
    unittest.main()
