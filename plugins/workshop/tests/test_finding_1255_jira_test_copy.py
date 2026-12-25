"""The work item for an old fault holds its test word for word in Jira's markup too."""

import isolation  # noqa: F401
import unittest

from workshop.followups import _old_body
from workshop.sources import wiki

CODE = """# Rows of the export
def test_rows():
    # keep **all** rows
    assert rows() == {"a": 3}
"""


class JiraCopy(unittest.TestCase):
    def test_the_test_reaches_jira_as_it_is(self):
        draft = {"problem": "It drops a row.", "where": "", "fix": "Keep it.", "size": "S", "risk": "low"}
        body = _old_body(draft, {"summary": "An old fault"}, "a.py:3", "It drops a row.", "tests/test_old.py::test_rows", {"tests/test_old.py": CODE}, "abc")
        self.assertIn(CODE.rstrip(), body)
        self.assertIn(CODE.rstrip(), wiki(body))


if __name__ == "__main__":
    unittest.main()
