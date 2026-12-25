import isolation  # noqa: F401
import json
import unittest
from unittest import mock

import test_escaped
from workshop.sources import JiraSource


class AttachedFiles(unittest.TestCase):
    setUp, commit, log, ran, made = test_escaped.Escaped.setUp, test_escaped.Escaped.commit, test_escaped.Escaped.log, test_escaped.Escaped.ran, test_escaped.Escaped.made
    event = staticmethod(test_escaped.Escaped.event)

    def brief(self, fields, comments):
        """The work item of the draft, from a run that read it off Jira. Asking Jira again fails."""
        files = {item["filename"]: item["text"] for item in fields["attachment"]}
        with mock.patch.object(JiraSource, "_call", return_value={"fields": fields | {"comment": {"comments": comments}}}), mock.patch.object(JiraSource, "_attached", return_value=files):
            source = JiraSource.__new__(JiraSource)
            source.base = "https://jira"
            read = source.get("7")
        (self.folder / "work-item.md").write_text(f"# 7: Count\n\n{read.body}\n\n## Changes below it\n\nbob: a\n")
        (self.folder / "ticket.json").write_text(json.dumps({"ticket": vars(read), "decided": []}))
        with mock.patch.object(test_escaped.escaped, "make_source", side_effect=AssertionError("the source was asked")):
            return (self.made() / "run" / "work-item.md").read_text()

    def test_the_files_attached_to_a_jira_work_item_stay_and_its_comments_go(self):
        design, needs = {"filename": "design.md", "text": "Use split.\n\nann: agreed"}, {"filename": "requirements.md", "text": "Keep U+2028."}
        comments = [{"author": {"displayName": name}, "body": "secret"} for name in ("ann", "")]
        added = "\n## Changes below it\n\nbob: a\n"
        for name, attached in (("none", []), ("one", [design]), ("two", [needs, design]), ("two, the design first", [design, needs])):
            with self.subTest(name):
                fields = {"summary": "Count", "description": "Why.", "attachment": attached}
                whole = "\n\n".join(["Why.", *(f"## {'Design' if item is design else 'Requirements'} in full, from {item['filename']}\n\n{item['text']}" for item in attached)])
                self.assertEqual(self.brief(fields, comments), f"# 7: Count\n\n{whole}\n{added}")
        self.assertEqual(self.brief({"summary": "Count", "description": None, "attachment": []}, comments), f"# 7: Count\n{added}")

    def test_a_copy_whose_body_does_not_start_with_its_description_is_left_out(self):
        (self.folder / "work-item.md").write_text("# 7: Count\n\nWhy.\n\nann: secret\n")
        (self.folder / "ticket.json").write_text(json.dumps({"ticket": {"key": "7", "title": "Count", "body": "Why.\n\nann: secret", "description": "Why not."}, "decided": []}))
        self.assertEqual((self.made() / "run" / "work-item.md").read_text(), test_escaped.escaped.LEFT_OUT)
