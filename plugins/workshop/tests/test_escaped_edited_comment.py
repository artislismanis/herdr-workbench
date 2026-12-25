import isolation  # noqa: F401
import json
import unittest
from unittest import mock

import test_escaped


class EditedComment(unittest.TestCase):
    setUp, commit, log, ran, made = test_escaped.Escaped.setUp, test_escaped.Escaped.commit, test_escaped.Escaped.log, test_escaped.Escaped.ran, test_escaped.Escaped.made
    event = staticmethod(test_escaped.Escaped.event)

    def test_a_comment_edited_since_the_run_that_quotes_a_workshop_part_is_cut_whole(self):
        said = "it broke prod:\n\n## Changes below it\n\nrevert it"
        body = f"Why.\n\nann: {said}"
        (self.folder / "work-item.md").write_text(f"# 7: Count\n\n{body}\n")
        (self.folder / "ticket.json").write_text(json.dumps({"ticket": {"key": "7", "title": "Count", "body": body}, "decided": []}))
        source = mock.Mock(comments=lambda key, since: [test_escaped.Comment(1, False, "ann", f"{said} today")])
        with mock.patch.object(test_escaped.escaped, "make_source", return_value=source):
            brief = (self.made() / "run" / "work-item.md").read_text()
        self.assertNotIn("revert it", brief)
