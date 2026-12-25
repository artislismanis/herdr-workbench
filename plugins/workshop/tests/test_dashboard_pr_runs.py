import isolation  # noqa: F401
import re
import tempfile
import unittest
from pathlib import Path

from test_dashboard import panels, queries, run_sql
from workshop.boardview import doing, waiting
from workshop.store import Run, Store

MATCHER = re.compile(r'\bticket\s*(=~|!~|!=|=)\s*["`]([^"`]*)["`]')


def kept(query, work_item):
    """Whether a request with this `ticket` tag gets past the query's filters on it."""
    tests = {"=": lambda v: work_item == v, "!=": lambda v: work_item != v, "=~": lambda v: bool(re.fullmatch(v, work_item)), "!~": lambda v: not re.fullmatch(v, work_item)}
    return all(tests[op](value) for op, value in MATCHER.findall(query))


class ReplyOnTheBoard(unittest.TestCase):
    def test_a_finished_reply_with_nothing_to_send_is_done_and_one_with_a_draft_or_a_finding_needs_you(self):
        for replies, findings, shown in (("[]", "", ("done", [])), ('[{"comment": 12, "reply": "Yes"}]', "", ("check", ["reply-9"])), ("[]", "- blocking: the token is logged", ("check", ["reply-9"]))):
            with self.subTest(replies=replies, findings=findings), tempfile.TemporaryDirectory() as root:
                store = Store(Path(root))
                store.save(Run(repo="r", key="reply-9", repo_path=root, base="main", pipeline={"steps": []}, stands="finished", replying=True, pr="https://github.com/o/r/pull/9", review_findings=findings))
                run = store.load("r", "reply-9")
                (store.files(run) / "replies.json").write_text(replies)
                self.assertEqual((doing(run), [w.ref[1] for w in waiting([run], [], lambda r: False, [], 0.0)]), shown)


class PrRuns(unittest.TestCase):
    def test_a_run_from_a_pr_does_not_count_as_one_more_work_item(self):
        spend, requests, sql = queries(panels()[10])
        for run in ("rev-12", "pr-12", "reply-12", "ci-12", "conflict-12"):
            with self.subTest(run=run):
                sent = [("repo", "1134", "S-medium", 10.0), ("repo", run, "S-medium", 1.0)]
                a = [r for r in sent if kept(spend, r[1])]
                b = [("S-medium", float(sum(kept(requests, r[1]) for r in sent)))]
                rows = run_sql(sql, A=(("repo", "ticket", "cell", "__value__"), a), B=(("cell", "__value__"), b))
                self.assertEqual(rows[0]["Work items"], 1)
