import isolation  # noqa: F401
import re
import unittest

from test_dashboard import panels, queries, run_sql

MATCHER = re.compile(r'\bticket\s*(=~|!~|!=|=)\s*["`]([^"`]*)["`]')


def kept(query, ticket):
    """Whether a request with this `ticket` tag gets past the query's filters on it."""
    tests = {"=": lambda v: ticket == v, "!=": lambda v: ticket != v, "=~": lambda v: bool(re.fullmatch(v, ticket)), "!~": lambda v: not re.fullmatch(v, ticket)}
    return all(tests[op](value) for op, value in MATCHER.findall(query))


class PrRuns(unittest.TestCase):
    def test_a_run_from_a_pr_does_not_count_as_one_more_ticket(self):
        spend, requests, sql = queries(panels()[10])
        for run in ("rev-12", "pr-12", "reply-12", "ci-12", "conflict-12"):
            with self.subTest(run=run):
                sent = [("repo", "1134", "S-medium", 10.0), ("repo", run, "S-medium", 1.0)]
                a = [r for r in sent if kept(spend, r[1])]
                b = [("S-medium", float(sum(kept(requests, r[1]) for r in sent)))]
                rows = run_sql(sql, A=(("repo", "ticket", "cell", "__value__"), a), B=(("cell", "__value__"), b))
                self.assertEqual(rows[0]["Tickets"], 1)
