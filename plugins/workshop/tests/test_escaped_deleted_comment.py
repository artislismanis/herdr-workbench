import isolation  # noqa: F401
import json
import unittest
from unittest import mock

import test_escaped


class DeletedComment(unittest.TestCase):
    setUp, commit, log, ran, made = test_escaped.Escaped.setUp, test_escaped.Escaped.commit, test_escaped.Escaped.log, test_escaped.Escaped.ran, test_escaped.Escaped.made
    event = staticmethod(test_escaped.Escaped.event)

    def test_a_comment_deleted_since_the_run_is_not_in_the_case(self):
        comment = test_escaped.Comment
        for name, joined, today in (
            ("the only one", "ann: secret", []),
            ("the first of two", "ann: secret\n\nbob: ok", [comment(1, False, "bob", "ok")]),
        ):
            body = f"Why.\n\n{joined}"  # the description and the comments, as the GitHub source joins them
            source = mock.Mock(comments=lambda key, since, today=today: today)
            with self.subTest(name), mock.patch.object(test_escaped.escaped, "make_source", return_value=source):
                (self.folder / "work-item.md").write_text(f"# 7: Count\n\n{body}\n")
                (self.folder / "ticket.json").write_text(json.dumps({"ticket": {"key": "7", "title": "Count", "body": body, "description": "Why."}, "decided": []}))
                self.assertEqual((self.made() / "run" / "work-item.md").read_text(), "# 7: Count\n\nWhy.\n")
