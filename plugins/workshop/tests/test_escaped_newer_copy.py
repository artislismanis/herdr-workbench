import isolation  # noqa: F401
import json
import unittest
from unittest import mock

import test_escaped


class NewerCopy(unittest.TestCase):
    setUp, commit, log, ran, made = test_escaped.Escaped.setUp, test_escaped.Escaped.commit, test_escaped.Escaped.log, test_escaped.Escaped.ran, test_escaped.Escaped.made
    event = staticmethod(test_escaped.Escaped.event)

    def test_a_copy_read_after_the_brief_leaves_no_comment_in_the_case(self):
        comment = test_escaped.Comment
        for name, brief, copied, today in (
            ("deleted", "Why.\n\nbob: keep it\n\nann: secret", "Why.\n\nbob: keep it", [comment(1, False, "bob", "keep it")]),
            ("trimmed", "Why.\n\nann: see\nsecret", "Why.\n\nann: see", [comment(1, False, "ann", "see")]),
        ):
            source = mock.Mock(comments=lambda key, since, today=today: today)
            with self.subTest(name), mock.patch.object(test_escaped.escaped, "make_source", return_value=source):
                (self.folder / "work-item.md").write_text(f"# 7: Count\n\n{brief}\n")
                (self.folder / "ticket.json").write_text(json.dumps({"ticket": {"key": "7", "title": "Count", "body": copied}, "decided": []}))
                self.assertEqual((self.made() / "run" / "work-item.md").read_text(), test_escaped.escaped.LEFT_OUT)
