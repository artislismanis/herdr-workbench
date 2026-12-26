import isolation  # noqa: F401
import io
import os
import random
import re
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.sources import ORIGINAL_LINE, PERMISSIONS,GitHubSource, Item, JiraSource, MarkdownSource, PrepareSource, PullRequestSource, ReplySource, SweepSource, filing, noted, prepared, shortened, taken_over, wiki  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import slug  # noqa: E402


class Wiki(unittest.TestCase):
    def test_headings_become_headings_not_numbered_lists(self):
        self.assertEqual(wiki("## Design\n\n### Why"), "h2. Design\n\nh3. Why")

    def test_code_bold_and_links(self):
        self.assertEqual(wiki("Run `uv sync` **now**, see [docs](https://x.test/a)."), "Run {{uv sync}} *now*, see [docs|https://x.test/a].")

    def test_a_brace_outside_code_is_escaped(self):
        self.assertEqual(wiki("Write to {run}, not `{run}`"), "Write to \\{run\\}, not {{{run}}}")

    def test_lists_keep_their_depth(self):
        self.assertEqual(wiki("- a\n  - b\n1. c\n2. d"), "* a\n** b\n# c\n# d")

    def test_a_table_gets_a_header_row_and_loses_its_rule(self):
        self.assertEqual(wiki("| A | B |\n| --- | --- |\n| `x` | y |"), "|| A || B ||\n| {{x}} | y |")

    def test_code_blocks_are_left_alone(self):
        self.assertEqual(wiki("```bash\necho {x} **y**\n```"), "{code}\necho {x} **y**\n{code}")

    def test_a_block_of_tildes_ends_at_its_own_fence(self):
        self.assertEqual(wiki("~~~~\n# {x}\n~~~\n```\n- y\n~~~~\n# z\n\n~~~\n~~~\n- a"), "{code}\n# {x}\n~~~\n```\n- y\n{code}\nh1. z\n\n{code}\n{code}\n* a")


class Prepared(unittest.TestCase):
    def test_jira_gets_wiki_headings_and_converts_what_was_markdown(self):
        old = "## Requirements\n\nDo `x`\n\n## Original work item\n\nh1. Mine"
        self.assertEqual(prepared(old, "Design", "Like **so**", "h2. ", wiki), "h2. Requirements\n\nDo {{x}}\n\nh2. Design\n\nLike *so*\n\nh2. Original work item\n\nh1. Mine")

    def test_jira_leaves_a_wiki_section_as_it_is(self):
        once = prepared("Mine", "Requirements", "Do `x`", "h2. ", wiki)
        self.assertEqual(prepared(once, "Design", "Y", "h2. ", wiki), "h2. Requirements\n\nDo {{x}}\n\nh2. Design\n\nY\n\nh2. Original work item\n\nMine")

    def test_the_first_section_goes_above_the_original(self):
        self.assertEqual(prepared("Please add it", "Requirements", "Do X"), "## Requirements\n\nDo X\n\n## Original work item\n\nPlease add it")

    def test_a_later_section_keeps_the_earlier_one(self):
        body = prepared(prepared("Old", "Requirements", "Do X"), "Design", "Like so")
        self.assertEqual(body, "## Requirements\n\nDo X\n\n## Design\n\nLike so\n\n## Original work item\n\nOld")

    def test_a_rerun_replaces_and_keeps_one_original(self):
        once = prepared("Old", "Requirements", "Do X")
        twice = prepared(once, "Requirements", "Do Y")
        self.assertEqual(twice, "## Requirements\n\nDo Y\n\n## Original work item\n\nOld")
        self.assertEqual(prepared(twice, "Requirements", "Do Y"), twice)

    def test_the_original_can_use_the_same_headings(self):
        body = prepared("## Design\n\nmine", "Requirements", "Do X")
        self.assertEqual(prepared(body, "Design", "Like so"), "## Requirements\n\nDo X\n\n## Design\n\nLike so\n\n## Original work item\n\n## Design\n\nmine")

    def test_a_web_edit_doesnt_nest_it(self):
        edited = prepared("Old", "Requirements", "Do X").replace("\n", "\r\n")
        self.assertEqual(prepared(edited, "Requirements", "Do Y"), "## Requirements\n\nDo Y\n\n## Original work item\n\nOld")

    def test_an_empty_original_with_its_newline_trimmed_doesnt_nest_it(self):
        once = prepared("", "Requirements", "Do X").rstrip()
        self.assertEqual(prepared(once, "Requirements", "Do Y"), "## Requirements\n\nDo Y\n\n## Original work item\n")

    def test_an_empty_work_item_still_has_its_shape(self):
        self.assertEqual(prepared("", "Requirements", "Do X"), "## Requirements\n\nDo X\n\n## Original work item\n")

    def test_either_heading_over_the_original_is_read(self):
        for mark in ("## ", "h2. "):
            for heading in ("Original ticket", "Original work item"):
                for end, after in (("\n", ""), ("\r\n", ""), ("\n", " \t ")):
                    with self.subTest(mark=mark, heading=heading, end=end, after=after):
                        body = end.join(["## Requirements", "", "Do X", "", f"{mark}{heading}{after}", "", "Old"])
                        self.assertEqual(prepared(body, "Design", "Y"), "## Requirements\n\nDo X\n\n## Design\n\nY\n\n## Original work item\n\nOld")

    def test_an_indented_heading_under_a_section_stays_indented(self):
        once = prepared("## Requirements\n\n    ## Original ticket\n\n## Original ticket\n\nOld", "Design", "Y")
        self.assertEqual(once, "## Requirements\n\n    ## Original ticket\n\n## Design\n\nY\n\n## Original work item\n\nOld")
        self.assertEqual(prepared(once, "Design", "Y"), once)

    def test_a_body_with_both_headings_splits_at_the_first(self):
        for first, second in (("Original ticket", "Original work item"), ("Original work item", "Original ticket")):
            with self.subTest(first=first):
                written = prepared(f"## {first}\n\nMine\n\n## {second}\n\nAlso mine", "Design", "Y")
                self.assertEqual(written, f"## Design\n\nY\n\n## Original work item\n\nMine\n\n## {second}\n\nAlso mine")


def bodies(extra=()):
    """Bodies made of headings, near misses and plain lines, from a fixed seed."""
    lines = ["", "Text", "## Design", "## Requirements", "h2. Design", "## Original ticket", "h2. Original ticket", "## Original ticket \t", "### Original ticket", "## Original tickets", " ## Original ticket", "Original ticket", "## Original ticket, again", *extra]
    pick = random.Random(1290)
    for _ in range(2000):
        yield pick.choice(("\n", "\r\n")).join(pick.choices(lines, k=pick.randrange(10)))


class OriginalHeading(unittest.TestCase):
    def test_a_second_write_of_the_same_section_changes_nothing(self):
        for body in bodies(("## Original work item", "h2. Original work item")):
            for heading, markup in (("## ", str), ("h2. ", wiki)):
                once = prepared(body, "Design", "Like **so**", heading, markup)
                self.assertEqual(prepared(once, "Design", "Like **so**", heading, markup), once, repr(body))

    def test_the_old_heading_splits_a_body_where_it_did(self):
        before = re.compile(r"^(?:## |h2\. )Original ticket[ \t]*$", re.MULTILINE)  # a copy of the pattern that knew one heading
        for body in bodies():
            self.assertEqual(ORIGINAL_LINE.split(body), before.split(body), repr(body))


class LandedWrites(unittest.TestCase):
    def jira(self):
        return JiraSource("repo", "ai", [], {"base_url": "https://x.test", "email": "a@b", "token": "t", "moves": {"review": "In Review"}})

    def test_a_jira_work_item_at_its_target_needs_no_move(self):
        status = {"fields": {"status": {"name": "In Review"}}}
        with mock.patch.object(JiraSource, "_call", return_value=status) as call:
            self.assertTrue(self.jira().at("DE-1", "review"))
        call.assert_called_once_with("GET", "issue/DE-1?fields=status")

    def test_the_marker_reaches_jira_as_a_plain_line(self):
        with mock.patch.object(JiraSource, "_call") as call:
            self.jira().report("DE-1", "[ai] Hello\n\n<!-- workshop:abc123 -->")
        self.assertTrue(call.call_args.args[2]["body"].endswith("Hello\n\nref abc123"))

    def test_a_github_merge_has_landed_once_the_issue_is_closed(self):
        source = GitHubSource(mock.Mock(), "ai")
        with mock.patch.object(source, "labels", return_value=["ai-merged"]), mock.patch.object(source, "closed", side_effect=[False, True]):
            self.assertEqual([source.at("1", "merged"), source.at("1", "merged")], [False, True])
        with mock.patch.object(source, "labels", return_value=["ai-working"]):
            self.assertFalse(source.at("1", "review"))


class JiraErrors(unittest.TestCase):
    def source(self):
        return JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t", "moves": {"working": "In Progress"}})

    def test_a_refusal_carries_the_reason_jira_gives(self):
        body = io.BytesIO(b'{"errorMessages":["Field T-Shirt Size is required."],"errors":{"summary":"too long"}}')
        refused = urllib.error.HTTPError("https://x.test/", 400, "Bad Request", {}, body)
        with mock.patch("workshop.sources.urllib.request.urlopen", side_effect=refused):
            with self.assertRaises(ToolError) as caught:
                self.source()._call("POST", "issue/AB-1/transitions", {})
        self.assertIn("Field T-Shirt Size is required.", str(caught.exception))
        self.assertIn("summary: too long", str(caught.exception))

    def test_no_route_names_what_jira_offers(self):
        source = self.source()
        with mock.patch.object(source, "_call", return_value={"transitions": [{"id": "1", "name": "Refine", "to": {"name": "Refined"}}]}):
            with self.assertRaises(ValueError) as caught:
                source.move("AB-1", "working")
        self.assertIn("Jira offers Refined", str(caught.exception))


class JiraEstimate(unittest.TestCase):
    def source(self, calls):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t", "estimate": "T-Shirt Size"})

        def call(method, path, body=None):
            calls.append((method, path, body))
            if path == "field":
                return [{"id": "customfield_1", "name": "T-Shirt Size"}]
            if path.endswith("editmeta"):
                return {"fields": {"customfield_1": {"allowedValues": [{"value": "Small (3 Days)"}, {"value": "Large (> 2 weeks)"}]}}}
            return None

        source._call = call
        return source

    def test_it_offers_the_choices_jira_has(self):
        self.assertEqual(self.source([]).estimate_choices("AB-1"), ["Small (3 Days)", "Large (> 2 weeks)"])

    def test_a_choice_is_set_on_the_work_item(self):
        calls = []
        self.source(calls).set_estimate("AB-1", "Small (3 Days)")
        self.assertIn(("PUT", "issue/AB-1", {"fields": {"customfield_1": {"value": "Small (3 Days)"}}}), calls)

    def test_a_size_jira_doesnt_offer_is_refused_with_the_choices(self):
        with self.assertRaises(ValueError) as caught:
            self.source([]).set_estimate("AB-1", "Huge")
        self.assertIn("Small (3 Days)", str(caught.exception))

    def test_without_the_setting_nothing_is_asked(self):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t"})
        self.assertEqual(source.estimate_choices("AB-1"), [])


class SmallEstimate(unittest.TestCase):
    SIZES = ["X-X-Small (4 Hours)", "X-Small (1 Day)", "Small (3 Days)", "Medium (1 Week)", "Large (> 2 weeks)"]

    def source(self, calls, held=None, sizes=SIZES, estimate="T-Shirt Size"):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t", "estimate": estimate})

        def call(method, path, body=None):
            calls.append((method, path, body))
            if path == "field":
                return [{"id": "customfield_1", "name": "T-Shirt Size"}]
            if path.endswith("editmeta"):
                return {"fields": {"customfield_1": {"allowedValues": [{"value": v} for v in sizes]}}}
            if path == "issue/AB-1?fields=customfield_1":
                return {"fields": {"customfield_1": held}}
            return None

        source._call = call
        return source

    def test_an_empty_field_gets_small_not_a_smaller_choice(self):
        calls = []
        self.source(calls).fill_small_estimate("AB-1")
        self.assertIn(("PUT", "issue/AB-1", {"fields": {"customfield_1": {"value": "Small (3 Days)"}}}), calls)

    def test_a_filled_field_is_left_alone(self):
        calls = []
        self.source(calls, held={"value": "Large (> 2 weeks)"}).fill_small_estimate("AB-1")
        self.assertNotIn("PUT", [c[0] for c in calls])

    def test_without_the_setting_nothing_is_asked(self):
        calls = []
        self.source(calls, estimate="").fill_small_estimate("AB-1")
        self.assertEqual(calls, [])

    def test_no_small_choice_names_the_field_and_its_choices(self):
        with self.assertRaises(ToolError) as caught:
            self.source([], sizes=["1", "2", "3"]).fill_small_estimate("AB-1")
        self.assertIn("T-Shirt Size", str(caught.exception))
        self.assertIn("1, 2, 3", str(caught.exception))


class LongSections(unittest.TestCase):
    def test_what_fits_goes_whole_with_a_note(self):
        self.assertEqual(shortened("h3. A\n\nshort", 500, "design.md"), "h3. A\n\nshort\n\n_This part is too long for a Jira description. The whole of it is in the attachment design.md._")

    def test_too_much_is_cut_at_a_heading(self):
        text = "h3. One\n\n" + "a" * 300 + "\nh3. Two\n\n" + "b" * 300
        cut = shortened(text, 450, "design.md")
        self.assertTrue(cut.startswith("h3. One"))
        self.assertNotIn("Two", cut)
        self.assertLessEqual(len(cut), 450)

    def test_jira_attaches_a_section_too_long_for_the_description(self):
        jira = mock.Mock(spec=JiraSource)
        jira.body.return_value = "Old"
        source = PrepareSource(jira, {})
        source.publish("prep-AB-1", "Design", "### Part\n\n" + "x" * 40000, "designed")
        jira.attach.assert_called_once()
        self.assertEqual(jira.attach.call_args[0][:2], ("AB-1", "design.md"))
        written = jira.rewrite.call_args[0][1]
        self.assertLessEqual(len(written), 32000)
        self.assertIn("attachment design.md", written)
        self.assertTrue(written.startswith("h2. Design"))

    def test_jira_reads_the_newest_attached_section_in_full(self):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t"})
        fields = {"summary": "S", "description": "Short", "comment": {"comments": []}, "attachment": [
            {"filename": "design.md", "created": "1", "content": "https://x.test/old"},
            {"filename": "design.md", "created": "2", "content": "https://x.test/new"},
            {"filename": "screenshot.png", "created": "3", "content": "https://x.test/png"}]}
        read = mock.MagicMock()
        read.return_value.__enter__.return_value.read.return_value = b"The whole design"
        with mock.patch.object(source, "_call", return_value={"fields": fields}), mock.patch("workshop.sources.urllib.request.urlopen", read):
            work_item = source.get("AB-1")
        self.assertIn("The whole design", work_item.body)
        self.assertEqual(work_item.design_file, "The whole design")
        self.assertEqual(read.call_args[0][0].full_url, "https://x.test/new")
        self.assertEqual(read.call_count, 1)

    def test_jira_shows_the_summary_and_attaches_the_whole_report(self):
        jira = mock.Mock(spec=JiraSource)
        jira.body.return_value = "Old"
        report = "### Summary\n\nBuild **it**.\n\n### Approach\n\nLong detail."
        PrepareSource(jira, {}).publish("prep-AB-1", "Design", report, "designed")
        jira.attach.assert_called_once_with("AB-1", "design.md", report)
        written = jira.rewrite.call_args[0][1]
        self.assertTrue(written.startswith("h2. Design\n\nBuild *it*.\n\nThe full design is in the attachment design.md."))
        self.assertNotIn("Long detail", written)

    def test_github_shows_the_summary_and_folds_the_whole_report(self):
        inner = mock.Mock()
        inner.body.return_value = "Old"
        PrepareSource(inner, {}).publish("prep-7", "Design", "### Summary\n\nBuild it.\n\n### Approach\n\nDetail.", "designed")
        written = inner.rewrite.call_args[0][1]
        self.assertTrue(written.startswith("## Design\n\nBuild it.\n\n<details>"))
        self.assertIn("Detail.", written)

    def test_jira_doesnt_attach_what_fits(self):
        jira = mock.Mock(spec=JiraSource)
        jira.body.return_value = "Old"
        PrepareSource(jira, {}).publish("prep-AB-1", "Design", "Short", "designed")
        jira.attach.assert_not_called()


class PrepareWorkItems(unittest.TestCase):
    def setUp(self):
        self.inner = mock.Mock()
        self.inner.body.return_value = "Old"
        self.source = PrepareSource(self.inner, {"planned": "scoped"})

    def test_it_only_touches_the_work_item_on_a_go(self):
        self.source.claim("prep-7")
        self.source.report("prep-7", "hello")
        self.source.move("prep-7", "working")
        self.source.finish("prep-7")
        self.assertEqual(self.inner.mock_calls, [])

    def test_a_go_writes_to_the_real_work_item_with_your_label_names(self):
        self.source.publish("prep-7", "Requirements", "Do X", "planned")
        self.inner.rewrite.assert_called_once_with("7", "## Requirements\n\nDo X\n\n## Original work item\n\nOld")
        self.inner.tag.assert_called_once_with("7", "scoped")

    def test_queueing_labels_and_takes_the_work_item(self):
        self.inner.label = "ai"
        self.source.enqueue("prep-AB-12")
        self.inner.tag.assert_called_once_with("AB-12", "ai")
        self.inner.take.assert_called_once_with("AB-12")

    def test_queueing_moves_the_work_item_where_the_timer_can_see_it(self):
        self.source.enqueue("prep-AB-12")
        self.inner.move.assert_called_once_with("AB-12", "queued")

    def test_your_yes_to_the_design_moves_the_work_item_forward(self):
        self.source.move("prep-AB-12", "designed")
        self.inner.forward.assert_called_once_with("AB-12", "designed")

    def test_a_talk_makes_no_other_move(self):
        self.source.move("prep-AB-12", "working")
        self.inner.forward.assert_not_called()

    def test_jira_keys_keep_their_shape(self):
        self.source.get("prep-AB-12")
        self.inner.get.assert_called_once_with("AB-12")

    def test_a_closed_work_item_is_refused(self):
        self.inner.closed.return_value = True
        self.assertIn("closed", self.source.guard("prep-7"))

    def test_stages_read_back_through_your_label_names(self):
        self.inner.labels.return_value = ["scoped", "bug"]
        self.assertEqual(self.source.stages("prep-7"), ["planned"])


class WorkItemSizes(unittest.TestCase):
    def setUp(self):
        self.inner = mock.Mock(label="ai")
        self.source = PrepareSource(self.inner, {})

    def test_a_size_is_read_from_its_label(self):
        for size, label in (("S", "size-s"), ("M", "size-m"), ("L", "size-l")):
            self.inner.labels.return_value = ["bug", label]
            self.assertEqual(self.source.size("prep-7"), size)

    def test_no_size_label_or_two_is_no_size(self):
        for labels in ([], ["size-s", "size-l"]):
            self.inner.labels.return_value = labels
            self.assertEqual(self.source.size("prep-7"), "")

    def test_your_label_names_are_used(self):
        source = PrepareSource(self.inner, {"small": "tiny"})
        self.inner.labels.return_value = ["tiny"]
        self.assertEqual(source.size("prep-7"), "S")
        source.set_size("prep-7", "S")
        self.inner.tag.assert_called_once_with("7", "tiny")

    def test_setting_a_size_removes_only_another_size_the_work_item_has(self):
        self.inner.labels.return_value = ["size-s", "bug"]
        self.source.set_size("prep-AB-12", "M")
        self.inner.untag.assert_called_once_with("AB-12", "size-s")
        self.inner.tag.assert_called_once_with("AB-12", "size-m")

    def test_the_delivery_label_means_its_queued(self):
        for labels, queued in ((["ai"], True), (["designed"], False)):
            self.inner.labels.return_value = labels
            self.assertEqual(self.source.in_queue("prep-7"), queued)


class SweepWorkItems(unittest.TestCase):
    def setUp(self):
        self.inner = mock.Mock()
        self.inner.backlog.return_value = [Item("1", "Open one", [], False), Item("2", "Queued", ["ai"], True)]
        self.source = SweepSource(self.inner, "docs", ["Declined idea"])

    def test_the_brief_lists_open_work_items_and_what_was_declined(self):
        body = self.source.get("sweep-docs-1").body
        self.assertIn("1: Open one", body)
        self.assertIn("Declined idea", body)

    def test_queued_work_items_are_out_of_its_reach(self):
        self.assertEqual((self.source.out_of_reach("1"), self.source.out_of_reach("2")), ("", "it's queued"))
        self.assertIn("- 2: Queued (queued)", self.source.get("k").body)  # listed so it isn't proposed again, and marked

    def test_a_work_item_not_in_the_backlog_is_out_of_its_reach(self):
        self.assertEqual(self.source.out_of_reach("77"), "it's no longer open, or it's claimed")
        self.inner.backlog.assert_called_once()

    def test_nothing_reaches_the_tracker_on_its_own(self):
        self.source.claim("k")
        self.source.report("k", "x")
        self.source.move("k", "working")
        self.source.finish("k")
        self.assertEqual(self.inner.mock_calls, [])


class WorkItemWrites(unittest.TestCase):
    def test_github_creates_and_closes(self):
        source = GitHubSource(Path("/repo"), "ai")
        with mock.patch("workshop.sources.run", return_value="https://github.com/o/r/issues/12\n") as run:
            self.assertEqual(source.create("T", "B"), "12")
            source.close("3", "Done already")
        self.assertEqual(run.call_args_list[0].args, ("gh", "issue", "create", "--title", "T", "--body", "B"))
        self.assertEqual(run.call_args_list[1].args, ("gh", "issue", "close", "3", "--reason", "not planned", "--comment", "Done already"))

    def jira(self, **cfg):
        return JiraSource("r", "ai", [], {"base_url": "https://j.test", "email": "e", "token": "t", **cfg})

    def test_jira_creates_in_its_project_with_the_repo_label(self):
        source = self.jira(project="AB")
        with mock.patch.object(source, "_call", return_value={"key": "AB-9"}) as call:
            self.assertEqual(source.create("T", "B"), "AB-9")
        fields = call.call_args.args[2]["fields"]
        self.assertEqual((fields["project"], fields["labels"]), ({"key": "AB"}, ["r"]))

    def test_jira_takes_an_unassigned_work_item_and_leaves_someone_elses(self):
        source = self.jira()
        put = []
        replies = {"issue/A-1?fields=assignee": {"fields": {"assignee": None}}, "myself": {"accountId": "me"}}
        source._call = lambda method, path, body=None: put.append((path, body)) if method == "PUT" else replies[path]
        source.take("A-1")
        self.assertEqual(put, [("issue/A-1/assignee", {"accountId": "me"})])
        replies["issue/A-1?fields=assignee"] = {"fields": {"assignee": {"accountId": "sam"}}}
        put.clear()
        source.take("A-1")
        self.assertEqual(put, [])

    def test_jira_files_a_part_like_its_original_and_blocked_by_the_one_before(self):
        source, calls = self.jira(), []
        original = {"fields": {"labels": ["r", "ai", "ai-claimed", "designed"], "parent": {"key": "AB-1"}, "assignee": {"accountId": "me"}, "priority": {"id": "3"}, "issuetype": {"id": "10007"}, "attachment": []}}
        source._call = lambda method, path, body=None: calls.append((method, path, body)) or (original if method == "GET" else {"key": "AB-12"})
        with mock.patch.object(source, "_attached", return_value={"design.md": "The design"}), mock.patch.object(source, "attach") as attach:
            self.assertEqual(source.add_part("AB-10", "AB-11", "Pin it", "### Summary\n\nPart 3"), "AB-12")
        fields = calls[1][2]["fields"]
        self.assertEqual((fields["project"], fields["labels"], fields["parent"], fields["assignee"], fields["issuetype"]), ({"key": "AB"}, ["r", "designed"], {"key": "AB-1"}, {"accountId": "me"}, {"id": "10007"}))
        self.assertTrue(fields["description"].startswith("h3. Summary"))
        attach.assert_called_once_with("AB-12", "design.md", "The design")
        self.assertEqual(calls[-1], ("POST", "issueLink", {"type": {"name": "Blocks"}, "inwardIssue": {"key": "AB-11"}, "outwardIssue": {"key": "AB-12"}}))

    def test_jira_hands_work_on_once_inside_the_original_and_links_both(self):
        source, calls = self.jira(), []
        body = ["h2. Requirements\n\nR\n\nh2. Original work item\n\nO"]
        source._call = lambda method, path, payload=None: calls.append((method, path, payload)) or ({"fields": {"description": body[0]}} if method == "GET" else {})
        source.rewrite = lambda key, text: body.__setitem__(0, text)
        source.hand_on("AB-1", "AB-2", "Test `x`.")
        source.hand_on("AB-1", "AB-2", "Test y.")
        self.assertEqual(body[0], "h2. Requirements\n\nR\n\nh2. Original work item\n\nO\n\nh2. Taken over from AB-1\n\nTest y.\n\n")
        self.assertIn(("POST", "issueLink", {"type": {"name": "Relates"}, "inwardIssue": {"key": "AB-1"}, "outwardIssue": {"key": "AB-2"}}), calls)

    def test_github_hands_work_on_once_after_the_original(self):
        source, body, edited = GitHubSource(Path("."), "ai"), ["## Requirements\n\nR\n\n## Original work item\n\nO"], []
        source.body = lambda key: body[0]
        source.closed = lambda key: False
        source.rewrite = lambda key, text: edited.append(key) or body.__setitem__(0, text)
        source.hand_on("1", "9", "Test x.")
        source.hand_on("1", "#9", "Test y.")
        source.hand_on("12", "9", "Test z.")
        self.assertEqual(body[0], "## Requirements\n\nR\n\n## Original work item\n\nO\n\n## Taken over from #1\n\nTest y.\n\n## Taken over from #12\n\nTest z.\n")
        self.assertEqual(edited, ["9", "9", "9"])

    def test_github_hands_no_work_to_a_closed_issue_or_to_the_origin(self):
        source = GitHubSource(Path("."), "ai")
        source.body, source.rewrite = lambda key: "O", mock.Mock()
        source.closed = lambda key: key == "9"
        for target, why in (("#9", "#9 is closed"), ("#1", "#1 can't hand work to itself"), ("1", "#1 can't hand work to itself")):
            with self.assertRaisesRegex(ToolError, why):
                source.hand_on("1", target, "Test x.")
        source.rewrite.assert_not_called()

    def test_a_second_handover_keeps_what_a_person_wrote_under_the_first(self):
        for after in ("", "\n## Next\n\nMore.\n"):
            body = taken_over("O", "#1", "Test x.")
            body = taken_over(f"{body}\nMine.\n\n### Mine too\n{after}", "#1", "Test y.")
            self.assertEqual(body, f"O\n\n## Taken over from #1\n\nTest y.\n\nMine.\n\n### Mine too\n{after}")
        self.assertEqual(taken_over("## Taken over from #1\n\n## Next\n", "#1", "Test y."), "## Taken over from #1\n\nTest y.\n\n## Next\n")

    def test_a_note_goes_under_its_own_heading_after_all_else_and_a_second_from_the_same_landing_replaces_it(self):
        for source, heading, first in ((self.jira(), "h2. ", "h2. Original work item\n\nO"), (GitHubSource(Path("."), "ai"), "## ", "## Original work item\n\nO")):
            body = [f"{first}\n\n{heading}Since the design: AB-3\n\nOther.\n"]
            source.body, source.rewrite = lambda key, body=body: body[0], lambda key, text, body=body: body.__setitem__(0, text)
            source.note("AB-2", "AB-1", "Quote `x`.")
            source.note("AB-2", "AB-1", "Quote y.")
            self.assertEqual(body[0].count("Since the design: AB-1"), 1)
            self.assertTrue(body[0].startswith(f"{first}\n\n{heading}Since the design: AB-3\n\nOther.\n"))
            self.assertTrue(body[0].rstrip().endswith("Quote y."))
        self.assertIn("{{x}}", noted("O", "AB-1", "Quote `x`.", "h2. ", wiki))

    def test_jira_files_work_handed_on_in_the_repo_named_without_its_stage(self):
        source, calls = self.jira(), []
        original = {"fields": {"labels": ["r", "ai", "ai-quarantined", "planned", "epic-x"], "parent": {"key": "AB-1"}, "assignee": {"accountId": "me"}, "issuetype": {"id": "7"}}}
        source._call = lambda method, path, body=None: calls.append((method, path, body)) or (original if method == "GET" else {"key": "AB-12"})
        self.assertEqual(source.hand_on_new("AB-10", "infra", "Grant it", "Grant SELECT.", ["planned", "designed"]), "AB-12")
        fields = calls[1][2]["fields"]
        self.assertEqual((fields["labels"], fields["parent"], fields["assignee"]), (["epic-x", "infra"], {"key": "AB-1"}, {"accountId": "me"}))
        self.assertEqual(fields["description"], "Taken over from AB-10.\n\nGrant SELECT.")
        self.assertEqual(calls[-1][2]["outwardIssue"], {"key": "AB-12"})

    def test_jira_files_a_follow_up_with_no_parent_a_size_and_more_labels(self):
        source, calls = self.jira(), []
        source.estimate = "T-Shirt Size"
        original = {"fields": {"labels": ["r", "epic-x"], "parent": {"key": "AB-1"}, "issuetype": {"id": "7"}}}
        replies = {"field": [{"id": "customfield_9", "name": "T-Shirt Size"}], "issue/AB-10/editmeta": {"fields": {"customfield_9": {"allowedValues": [{"value": "Small"}]}}}}
        source._call = lambda method, path, body=None: calls.append((method, path, body)) or replies.get(path) or (original if method == "GET" else {"key": "AB-12"})
        source.hand_on_new("AB-10", "", "Grant it", "Grant SELECT.", [], parent="none", size="Small", labels=["dbt", "epic-x"])
        fields = next(body for method, path, body in calls if path == "issue")["fields"]
        self.assertNotIn("parent", fields)
        self.assertEqual((fields["customfield_9"], fields["labels"]), ({"value": "Small"}, ["r", "epic-x", "dbt"]))

    def test_jira_holds_the_labels_a_follow_up_asks_for_to_the_same_drop_list(self):
        source, calls = self.jira(), []
        original = {"fields": {"labels": ["r"], "issuetype": {"id": "7"}}}
        source._call = lambda method, path, body=None: calls.append((method, path, body)) or (original if method == "GET" else {"key": "AB-12"})
        source.hand_on_new("AB-10", "", "Grant it", "Grant SELECT.", ["priority"], labels=["priority", "ai", "ai-claimed", "ai-quarantined", "dbt"])
        self.assertEqual(calls[1][2]["fields"]["labels"], ["r", "dbt"])

    def test_jira_refuses_a_follow_up_size_it_does_not_offer(self):
        source = self.jira()
        source.estimate = "T-Shirt Size"
        replies = {"field": [{"id": "customfield_9", "name": "T-Shirt Size"}], "issue/AB-10/editmeta": {"fields": {"customfield_9": {"allowedValues": [{"value": "Small"}]}}}}
        source._call = lambda method, path, body=None: replies.get(path) or {"fields": {"labels": [], "issuetype": {"id": "7"}}}
        with self.assertRaises(ValueError):
            source.hand_on_new("AB-10", "", "Grant it", "Grant SELECT.", [], size="Huge")

    def test_jira_reads_what_each_blocker_agreed(self):
        source = self.jira()
        replies = {
            "issue/AB-3?fields=issuelinks": {"fields": {"issuelinks": [{"type": {"inward": "is blocked by"}, "inwardIssue": {"key": "AB-1"}}, {"type": {"inward": "relates to"}, "inwardIssue": {"key": "AB-2"}}]}},
            "issue/AB-1?fields=attachment": {"fields": {"attachment": ["a"]}},
        }
        source._call = lambda method, path, body=None: replies[path]
        with mock.patch.object(source, "_attached", return_value={"requirements.md": "R", "design.md": "D"}):
            self.assertEqual(source.upstream("AB-3"), [("AB-1", "R\n\nD")])

    def test_github_files_a_part_blocked_by_the_one_before(self):
        source = GitHubSource(Path("/repo"), "ai")
        with mock.patch.object(source, "labels", return_value=["ai", "designed"]), mock.patch("workshop.sources.run", return_value="https://github.com/o/r/issues/13\n") as run, mock.patch("workshop.sources.run_json", return_value={"id": 555}):
            self.assertEqual(source.add_part("11", "12", "Pin it", "B"), "13")
        self.assertEqual(run.call_args_list[0].args, ("gh", "issue", "create", "--title", "Pin it", "--body", "B", "--label", "designed"))
        self.assertEqual(run.call_args_list[1].args, ("gh", "api", "-X", "POST", "repos/{owner}/{repo}/issues/13/dependencies/blocked_by", "-F", "issue_id=555"))

    def test_a_part_is_told_of_before_a_link_that_fails_and_link_part_links_it(self):
        source, told = GitHubSource(Path("/repo"), "ai"), []
        with mock.patch.object(source, "labels", return_value=[]), mock.patch("workshop.sources.run", return_value="https://github.com/o/r/issues/13\n"), mock.patch("workshop.sources.run_json", side_effect=ToolError("refused")), filing(told.append), self.assertRaises(ToolError):
            source.add_part("11", "12", "Pin it", "B")
        with mock.patch("workshop.sources.run") as run, mock.patch("workshop.sources.run_json", return_value={"id": 555}):
            source.link_part("11", "12", "13")
        self.assertEqual((told, run.call_args.args[4], run.call_count), (["13"], "repos/{owner}/{repo}/issues/13/dependencies/blocked_by", 1))

    def test_jira_link_part_reads_the_originals_sections_again(self):
        source, calls = self.jira(), []
        source._call = lambda method, path, body=None: calls.append((method, path)) or {"fields": {"attachment": ["a"]}}
        with mock.patch.object(source, "_attached", return_value={"design.md": "The design"}), mock.patch.object(source, "attach") as attach:
            source.link_part("AB-10", "AB-11", "AB-12")
        attach.assert_called_once_with("AB-12", "design.md", "The design")
        self.assertEqual(calls, [("GET", "issue/AB-10?fields=attachment"), ("POST", "issueLink")])

    def test_a_part_with_no_blocker_is_filed_unlinked(self):
        source, calls = self.jira(), []
        original = {"fields": {"labels": [], "issuetype": {"id": "1"}, "attachment": []}}
        source._call = lambda method, path, body=None: calls.append((method, path)) or (original if method == "GET" else {"key": "AB-12"})
        source.add_part("AB-10", "", "Docs", "B")
        self.assertNotIn(("POST", "issueLink"), calls)
        github = GitHubSource(Path("/repo"), "ai")
        with mock.patch.object(github, "labels", return_value=[]), mock.patch("workshop.sources.run", return_value="https://github.com/o/r/issues/13\n") as run, mock.patch("workshop.sources.run_json") as api:
            self.assertEqual(github.add_part("11", "", "Docs", "B"), "13")
        self.assertEqual(run.call_count, 1)
        api.assert_not_called()

    def test_jira_needs_a_project_to_create(self):
        with self.assertRaises(KeyError):
            self.jira().create("T", "B")

    def test_jira_needs_a_status_to_close(self):
        with self.assertRaisesRegex(ValueError, "dropped"):
            self.jira().close("A-1", "No")

    def test_a_markdown_work_item_closes_into_a_folder(self):
        folder = Path(tempfile.mkdtemp())
        source = MarkdownSource(folder)
        key = source.create("A new thing", "Body")
        self.assertEqual(source.ready(), [key])
        source.close(key, "No")
        self.assertEqual(source.ready(), [])
        self.assertTrue((folder / "closed" / f"{key}.md").exists())


class WorkItemEdits(unittest.TestCase):
    def test_github_rewrites_and_tags(self):
        source = GitHubSource(Path("/repo"), "ai")
        with mock.patch("workshop.sources.run") as run:
            source.rewrite("3", "New")
            source.tag("3", "planned")
        self.assertEqual(run.call_args_list[0].args, ("gh", "issue", "edit", "3", "--body", "New"))
        self.assertEqual(run.call_args_list[-1].args, ("gh", "issue", "edit", "3", "--add-label", "planned"))

    def test_a_github_claim_takes_off_the_label_the_issue_has_and_no_other(self):
        for labels, removal in ((["size-s", "risk-low"], ()), (["AI", "size-s"], ("--remove-label", "AI"))):
            source = GitHubSource(Path("/repo"), "ai")
            with self.subTest(labels=labels), mock.patch.object(source, "labels", return_value=labels), mock.patch("workshop.sources.run") as run:
                source.claim("3")
                self.assertEqual(run.call_args.args, ("gh", "issue", "edit", "3", "--add-label", "ai-claimed", *removal))

    def test_github_reads_the_body_alone(self):
        with mock.patch("workshop.sources.run_json", return_value={"body": "Just this"}), mock.patch("workshop.etags.read", return_value={"labels": [{"name": "x"}]}):
            source = GitHubSource(Path("/repo"), "ai")
            self.assertEqual((source.body("3"), source.labels("3")), ("Just this", ["x"]))

    def test_a_github_bug_label_marks_the_work_item_a_bug(self):
        for labels, bug in (([{"name": "Bug"}], True), ([{"name": "bugfix-later"}], False), ([], False)):
            found = {"title": "T", "body": "B", "url": "u", "comments": [], "labels": labels}
            with mock.patch("workshop.sources.run_json", return_value=found) as gh:
                self.assertEqual(GitHubSource(Path("/repo"), "ai").get("3").bug, bug, labels)
            self.assertIn("labels", gh.call_args.args[-1])

    def test_a_jira_bug_issue_type_marks_the_work_item_a_bug(self):
        source = JiraSource("r", "ai", [], {"base_url": "https://j.test", "email": "e", "token": "t"})
        for kind, bug in (("Bug", True), ("Story", False)):
            fields = {"summary": "S", "description": "D", "comment": {"comments": []}, "issuetype": {"name": kind}}
            with mock.patch.object(source, "_call", return_value={"fields": fields}) as call:
                self.assertEqual(source.get("A-1").bug, bug, kind)
            self.assertIn("issuetype", call.call_args_list[0].args[1])

    def test_jira_rewrites_and_tags(self):
        source = JiraSource("r", "ai", [], {"base_url": "https://j.test", "email": "e", "token": "t"})
        with mock.patch.object(source, "_call", return_value={"fields": {"description": None, "labels": ["x"]}}) as call:
            self.assertEqual((source.body("A-1"), source.labels("A-1")), ("", ["x"]))
            source.rewrite("A-1", "New")
            source.tag("A-1", "planned")
        self.assertEqual(call.call_args_list[-2].args, ("PUT", "issue/A-1", {"fields": {"description": "New"}}))
        self.assertEqual(call.call_args_list[-1].args, ("PUT", "issue/A-1", {"update": {"labels": [{"add": "planned"}]}}))

    def test_a_markdown_work_item_is_its_file(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "a.md").write_text("# A\n\nOld\n")
        source = MarkdownSource(folder)
        source.rewrite("a", "New")
        source.tag("a", "planned")
        self.assertEqual((source.body("a"), source.labels("a")), ("New", []))


class PullRequests(unittest.TestCase):
    def source(self, **pr):
        found = {"title": "T", "body": "B", "url": "u", "state": "OPEN", "isCrossRepository": False, "baseRefName": "main"} | pr
        patch = mock.patch("workshop.sources.run_json", return_value=found)
        self.addCleanup(patch.stop)
        self.gh = patch.start()
        return PullRequestSource(Path("/repo"))

    def test_an_open_pr_from_this_repo_can_run(self):
        self.assertEqual(self.source().guard("pr-7"), "")
        self.assertEqual(self.gh.call_args.args[:4], ("gh", "pr", "view", "7"))

    def test_forks_never_run(self):
        self.assertIn("fork", self.source(isCrossRepository=True).guard("pr-7"))

    def test_a_closed_pr_doesnt_run(self):
        self.assertIn("merged", self.source(state="MERGED").guard("pr-7"))

    def test_nothing_reaches_github(self):
        source = self.source()
        with mock.patch("workshop.sources.run") as run:
            source.claim("pr-7")
            source.report("pr-7", "hello")
            source.move("pr-7", "working")
            source.finish("pr-7")
        run.assert_not_called()
        self.gh.assert_not_called()


def by(login, kind="User"):
    return {"login": login, "__typename": kind}


def note(number, body, author):
    return {"databaseId": number, "body": body, "author": author}


def thread(*notes, resolved=False, path="a.py", line=3):
    return {"isResolved": resolved, "path": path, "line": line, "comments": {"nodes": list(notes)}}


def talk(reviews=(), comments=(), threads=()):
    return {"viewer": "me", "reviews": {"nodes": list(reviews)}, "comments": {"nodes": list(comments)}, "reviewThreads": {"nodes": list(threads)}}


class Answering(unittest.TestCase):
    SAID = talk(
        [note(1, "Add a docstring", by("sam")) | {"state": "CHANGES_REQUESTED"}, note(2, "", by("alex")) | {"state": "APPROVED"}],
        [note(3, "Nice", by("kim"))],
        [thread(note(11, "Why?", by("sam")), note(12, "Because", by("me"))), thread(note(13, "Done with", by("sam")), resolved=True, path="b.py", line=1)],
    )
    PR = {"title": "T", "body": "B", "url": "u", "state": "OPEN", "isCrossRepository": False, "baseRefName": "main", "author": {"login": "me"}}

    def source(self, **pr):
        PERMISSIONS.clear()
        self.permissions, self.asked = {}, []

        def gh(*argv, **_):
            if "/collaborators/" not in argv[2]:
                return "me\n"
            login = argv[2].split("/")[-2]
            self.asked.append(login)
            found = self.permissions.get(login, "write")
            if isinstance(found, Exception):
                raise found
            return f"{found}\n"

        for name, fake in (("run_json", {"return_value": self.PR | pr}), ("run", {"side_effect": gh})):
            patch = mock.patch(f"workshop.sources.{name}", **fake)
            self.addCleanup(patch.stop)
            patch.start()
        return ReplySource(Path("/repo"), ["copilot-pull-request-reviewer"])

    def work_item(self, source, said):
        with mock.patch.object(ReplySource, "conversation", return_value=said):
            return source.get("reply-7")

    def test_someone_without_write_access_is_background_only(self):
        source = self.source()
        self.permissions = {"eve": "read"}
        said = talk(comments=[note(1, "Rewrite it all", by("eve"))], threads=[thread(note(11, "Delete this", by("eve"))), thread(note(21, "Why?", by("sam")), note(22, "Because I say", by("eve")), path="c.py")])
        work_item = self.work_item(source, said)
        for words in ("Rewrite it all", "Delete this", "Because I say"):
            self.assertNotIn(words, work_item.body)
        self.assertNotIn("a.py", work_item.body)
        self.assertNotIn("On the PR", work_item.body)
        self.assertIn("c.py:3, answered with comment 22", work_item.body)
        self.assertIn("sam: Why?", work_item.body)
        for words in ("eve on the PR: Rewrite it all", "eve on a.py:3: Delete this", "eve on c.py:3: Because I say"):
            self.assertIn(words, work_item.context)
        self.assertEqual(self.asked, ["eve", "sam"])  # once for each login

    def test_only_a_bot_you_named_counts_and_its_words_are_a_claim(self):
        source = self.source()
        self.permissions = {"copilot-pull-request-reviewer": "read"}
        said = talk(comments=[note(1, "Bug here", by("copilot-pull-request-reviewer", "Bot")), note(2, "Buy this", by("spam", "Bot")), note(3, "Me too", by("copilot-pull-request-reviewer"))])
        work_item = self.work_item(source, said)
        self.assertIn("copilot-pull-request-reviewer (bot: a claim to check): Bug here", work_item.body)
        self.assertNotIn("Buy this", work_item.body)
        self.assertNotIn("Me too", work_item.body)
        self.assertEqual(self.asked, ["copilot-pull-request-reviewer"])  # the user of that name, never the bots

    def test_a_deleted_or_unknown_account_counts_for_nothing(self):
        source = self.source()
        self.permissions = {"gone": ToolError("gh api failed: gh: gone is not a user (HTTP 404)")}
        work_item = self.work_item(source, talk(comments=[note(1, "A", None), note(2, "B", by("ghost")), note(3, "C", by("gone"))]))
        self.assertEqual((work_item.body, self.asked), ("B", ["gone"]))
        self.assertIn("ghost on the PR: A", work_item.context)

    def test_any_other_failed_lookup_is_raised(self):
        source = self.source()
        self.permissions = {"sam": ToolError("gh api failed: HTTP 500")}
        with self.assertRaises(ToolError):
            self.work_item(source, self.SAID)

    def test_the_brief_has_what_needs_an_answer_and_how_to_answer_it(self):
        source = self.source()
        with mock.patch.object(ReplySource, "conversation", return_value=self.SAID):
            body = source.get("reply-7").body
        self.assertIn("sam (changes_requested): Add a docstring", body)
        self.assertIn("kim: Nice", body)
        self.assertIn("a.py:3, answered with comment 12", body)
        self.assertNotIn("Done with", body)

    def test_the_run_itself_posts_nothing(self):
        source = self.source()
        with mock.patch("workshop.sources.run") as run:
            source.claim("reply-7")
            source.report("reply-7", "Started")
            source.move("reply-7", "working")
            source.finish("reply-7")
        run.assert_not_called()

    def test_only_your_own_pr(self):
        self.assertEqual(self.source().guard("reply-7"), "")
        self.assertIn("isn't your PR", self.source(author={"login": "them"}).guard("reply-7"))

    def test_forks_never_run_here_either(self):
        self.assertIn("fork", self.source(isCrossRepository=True).guard("reply-7"))

    def test_a_reply_goes_to_its_thread_or_the_pr(self):
        source = self.source()
        with mock.patch("workshop.sources.run") as run:
            source.reply("reply-7", 12, "Fixed")
            self.assertIn("pulls/7/comments/12/replies", run.call_args.args[4])
            source.reply("reply-7", None, "Thanks")
            self.assertEqual(run.call_args.args[:3], ("gh", "pr", "comment"))


class Claims(unittest.TestCase):
    def test_each_action_is_one_call_as_me(self):
        for action, path, field in (("github-reviewer", "pulls/7/requested_reviewers", "reviewers[]=me"), ("github-assignee", "issues/7/assignees", "assignees[]=me")):
            with mock.patch("workshop.sources.run", return_value="me\n") as run:
                PullRequestSource(Path("/repo"), action).claim("pr-7")
            self.assertIn(path, run.call_args.args[4])
            self.assertEqual(run.call_args.args[6], field)

    def test_standing_counts_what_copilot_left_open(self):
        def thread(login, resolved=False):
            return {"isResolved": resolved, "comments": {"nodes": [{"author": {"login": login}}]}}

        threads = [thread("copilot-pull-request-reviewer"), thread("copilot-pull-request-reviewer", True), thread("them")]
        pr = {"commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "FAILURE"}}}]}, "reviewThreads": {"nodes": threads}}
        with mock.patch("workshop.sources.run_json", return_value={"data": {"repository": {"pullRequest": pr}}}):
            self.assertEqual(PullRequestSource(Path("/r")).standing("pr-7"), {"failing": True, "copilot": 1})

    def test_activity_is_other_people_since_then(self):
        pr = {"author": {"login": "them"}, "reviews": [{"author": {"login": "sam"}, "submittedAt": "2026-11-01T02:00:00Z", "state": "CHANGES_REQUESTED"}, {"author": {"login": "old"}, "submittedAt": "2026-10-01T02:00:00Z", "state": "APPROVED"}, {"author": {"login": "me"}, "submittedAt": "2026-11-01T02:00:00Z", "state": "COMMENTED"}],
              "comments": [{"author": {"login": "them"}, "createdAt": "2026-11-01T02:00:00Z"}, {"author": {"login": "alex"}, "createdAt": "2026-11-01T03:00:00Z"}]}
        since = datetime(2026, 11, 1, tzinfo=UTC).timestamp()
        with mock.patch("workshop.sources.run_json", return_value=pr), mock.patch("workshop.sources.run", return_value="me\n"):
            self.assertEqual(PullRequestSource(Path("/repo")).activity("pr-7", since), ["alex commented", "sam reviewed: changes requested"])


class DeletedAccounts(unittest.TestCase):
    def test_a_deleted_account_doesnt_stop_the_watch(self):
        pr = {"author": None, "reviews": [{"author": None, "submittedAt": "2026-11-01T02:00:00Z", "state": "APPROVED"}], "comments": [{"author": {"login": "sam"}, "createdAt": "2026-11-01T02:00:00Z"}]}
        with mock.patch("workshop.sources.run_json", return_value=pr), mock.patch("workshop.sources.run", return_value="me\n"):
            self.assertEqual(PullRequestSource(Path("/repo")).activity("pr-7", 0), ["sam commented"])


class Markdown(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.folder = Path(self.dir.name)
        (self.folder / "add-json.md").write_text("# Add JSON\n\nDetails\n", encoding="utf-8")
        self.source = MarkdownSource(self.folder)

    def test_ready_lists_unclaimed_intents(self):
        self.assertEqual(self.source.ready(), ["add-json"])

    def test_work_handed_on_goes_into_the_file_once_and_never_into_a_new_one(self):
        self.source.hand_on("dark-mode", "add-json", "Test x.")
        self.source.hand_on("dark-mode", "add-json", "Test y.")
        self.assertEqual(self.source.body("add-json").rstrip(), "# Add JSON\n\nDetails\n\n## Taken over from dark-mode\n\nTest y.")
        with self.assertRaisesRegex(ToolError, "no intent named other"):
            self.source.hand_on("dark-mode", "other", "Test x.")
        self.assertEqual([path.name for path in self.folder.iterdir()], ["add-json.md"])

    def test_title_comes_from_the_first_heading(self):
        self.assertEqual(self.source.get("add-json").title, "Add JSON")

    def test_a_claimed_intent_is_no_longer_ready_but_stays_readable(self):
        self.source.claim("add-json")
        self.assertEqual(self.source.ready(), [])
        self.assertEqual(self.source.get("add-json").title, "Add JSON")

    def test_backlog_is_the_queued_intents(self):
        item = self.source.backlog()[0]
        self.assertEqual((item.key, item.title, item.queued), ("add-json", "Add JSON", True))
        self.source.claim("add-json")
        self.assertEqual(self.source.backlog(), [])

    def test_report_and_finish(self):
        self.source.claim("add-json")
        self.source.report("add-json", "Draft PR ready")
        self.source.finish("add-json")
        self.assertTrue((self.folder / "done" / "add-json.md").exists())
        self.assertIn("Draft PR", (self.folder / "claimed" / "add-json.log.md").read_text(encoding="utf-8"))

    def test_a_finished_intent_stays_readable(self):
        # landing reads the work item again after the merge, once finish has moved it to done/
        self.source.claim("add-json")
        self.source.finish("add-json")
        self.assertEqual(self.source.get("add-json").title, "Add JSON")


class GitHubReady(unittest.TestCase):
    def test_ready_asks_past_ghs_default_of_30(self):
        with mock.patch("workshop.etags.read", return_value=[{"number": 2}, {"number": 10}]) as listed:
            self.assertEqual(GitHubSource(Path("/repo"), "ai").ready(), ["2", "10"])
        self.assertIn("per_page=100", listed.call_args.args[0])


class Jira(unittest.TestCase):
    def source(self, skip):
        return JiraSource("etl", "ai", skip, {"base_url": "https://x.test/", "email": "a@b", "token": "t"})

    def test_jql_needs_both_labels_and_excludes_claimed(self):
        jql = self.source([]).jql()
        for part in ('labels = "ai"', 'labels = "etl"', 'labels != "ai-claimed"', "assignee = currentUser()"):
            self.assertIn(part, jql)
        self.assertNotIn("status not in", jql)

    def test_ready_asks_for_more_than_the_default_page(self):
        source = self.source([])
        with mock.patch.object(source, "_call", return_value={"issues": []}) as call:
            source.ready()
        self.assertIn("maxResults=100", call.call_args.args[1])

    def test_login_needs_a_token(self):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": ""})
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(ValueError, "no Jira token"):
            source.login()

    def test_login_says_when_jira_refuses_the_token(self):
        source = self.source([])
        refused = urllib.error.HTTPError("https://x.test/rest/api/2/myself", 401, "Unauthorized", {}, None)  # type: ignore[arg-type]
        with mock.patch("workshop.sources.urllib.request.urlopen", side_effect=refused), self.assertRaisesRegex(ValueError, "refused the token for a@b"):
            source.login()

    def test_login_says_who_the_token_is(self):
        source = self.source([])
        with mock.patch.object(source, "_call", return_value={"displayName": "Sam"}) as call:
            self.assertEqual(source.login(), "Sam")
        call.assert_called_once_with("GET", "myself")

    def test_jql_skips_listed_statuses(self):
        self.assertIn('status not in ("Backlog", "Icebox")', self.source(["Backlog", "Icebox"]).jql())

    def held_source(self, route):
        source = JiraSource("etl", "ai", ["Backlog", "Awaiting input"], {"base_url": "https://x.test/", "email": "a@b", "token": "t", "moves": {"queued": "To Do"}, "route": route})
        source._call = mock.Mock(return_value={"issues": [{"key": "DE-9"}]})
        return source

    def test_a_work_item_labelled_in_backlog_counts_as_held(self):
        source = self.held_source(["Backlog", "Refined", "To Do", "In Progress"])
        self.assertEqual(source.held(), ["DE-9"])
        jql = urllib.parse.unquote_plus(source._call.call_args.args[1])
        self.assertIn('status in ("Backlog")', jql)
        self.assertIn('labels = "ai"', jql)

    def test_a_status_off_the_route_holds_on_purpose(self):
        source = self.held_source(["Awaiting input"])
        self.assertEqual(source.held(), [])
        source._call.assert_not_called()

    def test_no_queued_move_holds_nothing(self):
        source = JiraSource("etl", "ai", ["Backlog"], {"base_url": "https://x.test/", "email": "a@b", "token": "t", "route": ["Backlog", "To Do"]})
        self.assertEqual(source.held(), [])


class JiraBoard(unittest.TestCase):
    def source(self, responses):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t", "moves": {"blocked": "Blocked"}})
        self.calls = []

        def call(method, path, body=None):
            self.calls.append((method, path, body))
            return responses.get(path)

        source._call = call
        return source

    def test_a_move_takes_the_transition_to_the_mapped_status(self):
        options = {"issue/DE-1/transitions?expand=transitions.fields": {"transitions": [{"id": "7", "name": "Finish", "to": {"name": "Done"}}, {"id": "9", "name": "Pause", "to": {"name": "Blocked"}}]}}
        self.source(options).move("DE-1", "blocked")
        self.assertEqual(self.calls[-1], ("POST", "issue/DE-1/transitions", {"transition": {"id": "9"}}))

    def test_an_unmapped_stage_does_nothing_and_a_missing_transition_says_so(self):
        source = self.source({"issue/DE-1/transitions?expand=transitions.fields": {"transitions": []}})
        source.move("DE-1", "review")
        self.assertEqual(self.calls, [])
        with self.assertRaises(ValueError):
            source.move("DE-1", "blocked")

    def forward_from(self, status):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t", "moves": {"designed": "Refined"}, "route": ["Backlog", "Refined", "To Do"]})
        self.calls = []

        def call(method, path, body=None):
            self.calls.append((method, path, body))
            if path == "issue/DE-1?fields=status":
                return {"fields": {"status": {"name": status}}}
            return {"transitions": [{"id": "3", "name": "Refine", "to": {"name": "Refined"}}]}

        source._call = call
        source.forward("DE-1", "designed")
        return [c for c in self.calls if c[0] == "POST"]

    def test_a_forward_move_takes_a_work_item_on_from_before_the_status(self):
        self.assertEqual(self.forward_from("Backlog"), [("POST", "issue/DE-1/transitions", {"transition": {"id": "3"}})])

    def test_a_forward_move_never_takes_a_work_item_back_or_off_a_held_status(self):
        self.assertEqual(self.forward_from("To Do"), [])
        self.assertEqual(self.forward_from("Refined"), [])
        self.assertEqual(self.forward_from("Awaiting input"), [])

    def test_a_long_move_walks_the_route_to_the_status(self):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t", "moves": {"merged": "Ready"}, "route": ["In Progress", "Review", "Dev Done", "Ready"]})
        board = {"In Progress": ["Review"], "Review": ["Dev Done", "In Progress"], "Dev Done": ["Ready"]}
        at, walked = ["In Progress"], []

        def call(method, path, body=None):
            if method == "GET":
                return {"transitions": [{"id": to, "name": f"Go {to}", "to": {"name": to}} for to in board[at[0]]]}
            at[0] = body["transition"]["id"]
            walked.append(at[0])

        source._call = call
        source.move("DE-1", "merged")
        self.assertEqual(walked, ["Review", "Dev Done", "Ready"])

    def test_a_status_off_the_route_is_never_reached_by_walking_it(self):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t", "moves": {"blocked": "Blocked"}, "route": ["In Progress", "Review"]})
        posted = []
        source._call = lambda method, path, body=None: posted.append(body) if method == "POST" else {"transitions": [{"id": "1", "name": "Go", "to": {"name": "Review"}}]}
        with self.assertRaises(ValueError):
            source.move("DE-1", "blocked")
        self.assertEqual(posted, [])

    def resolving(self, route=(), start="In Progress"):
        moves = {"merged": "Done", "dropped": {"status": "Done", "resolution": "Dropped"}}
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t", "moves": moves, "route": list(route)})
        board = {"In Progress": ["Review"], "Review": ["Done"]}
        at, self.posted = [start], []

        def call(method, path, body=None):
            if method == "GET":
                return {"transitions": [{"id": to, "name": f"Go {to}", "to": {"name": to}, "fields": {"resolution": {"required": True}} if to == "Done" else {}} for to in board[at[0]]]}
            at[0] = body["transition"]["id"]
            self.posted.append(body)

        source._call = call
        return source

    def test_a_status_move_sends_no_fields(self):
        source = self.resolving(["In Progress", "Review", "Done"])
        source.move("DE-1", "merged")
        self.assertEqual(self.posted, [{"transition": {"id": "Review"}}, {"transition": {"id": "Done"}}])

    def test_a_move_with_a_resolution_sets_it_on_the_direct_transition(self):
        source = self.resolving(start="Review")
        source.move("DE-1", "dropped")
        self.assertEqual(self.posted, [{"transition": {"id": "Done"}, "fields": {"resolution": {"name": "Dropped"}}}])

    def test_a_route_walk_sets_the_resolution_only_on_the_last_step(self):
        source = self.resolving(["In Progress", "Review", "Done"])
        source.move("DE-1", "dropped")
        self.assertEqual(self.posted, [{"transition": {"id": "Review"}}, {"transition": {"id": "Done"}, "fields": {"resolution": {"name": "Dropped"}}}])

    def test_a_resolution_isnt_sent_to_a_transition_without_the_field(self):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t", "moves": {"dropped": {"status": "Done", "resolution": "Dropped"}}})
        posted = []
        source._call = lambda method, path, body=None: posted.append(body) if method == "POST" else {"transitions": [{"id": "7", "name": "Finish", "to": {"name": "Done"}, "fields": {}}]}
        source.move("DE-1", "dropped")
        self.assertEqual(posted, [{"transition": {"id": "7"}}])

    def test_a_bad_move_is_refused_by_name(self):
        for bad in (3, {"resolution": "Done"}, {"status": "Done", "resolution": 1}, {"status": "Done", "resoluton": "Done"}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, r"\[jira.moves\] dropped must be a status"):
                JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t", "moves": {"dropped": bad}})

    def test_a_comment_is_mine_only_if_nobody_else_touched_it(self):
        def comment(author, editor, body, at="2026-10-31T10:00:00.000+0000"):
            return {"author": {"accountId": author, "displayName": author}, "updateAuthor": {"accountId": editor}, "body": body, "created": at}

        fields = {"comment": {"comments": [comment("me", "me", "old", "2026-10-30T10:00:00.000+0000"), comment("me", "me", "mine"), comment("me", "them", "edited"), comment("them", "them", "theirs")]}}
        source = self.source({"myself": {"accountId": "me"}, "issue/DE-1?fields=comment": {"fields": fields}})
        since = datetime(2026, 10, 31, tzinfo=UTC).timestamp()
        self.assertEqual([(c.text, c.mine) for c in source.comments("DE-1", since)], [("mine", True), ("edited", False), ("theirs", False)])


class GitHubBoard(unittest.TestCase):
    def test_a_comment_someone_else_edited_isnt_mine(self):
        def comment(author, editor, body):
            return {"createdAt": "2026-10-31T10:00:00Z", "author": {"login": author}, "editor": editor and {"login": editor}, "body": body}

        source = GitHubSource(Path("/r"), "ai")
        issue = {"comments": {"nodes": [comment("me", None, "mine"), comment("me", "them", "edited"), comment("them", None, "theirs")]}}
        with mock.patch.object(source, "_history", return_value=(issue, "me")):
            found = source.comments("3", 0)
        self.assertEqual([c.mine for c in found], [True, False, False])

    def test_a_stage_replaces_the_last_one_and_merged_closes_the_issue(self):
        calls = []

        def fake(*argv, cwd=None):
            calls.append(argv)
            return ""

        source = GitHubSource(Path("/r"), "ai")
        with mock.patch("workshop.sources.run_json", return_value={"labels": [{"name": "ai-review"}, {"name": "ai-claimed"}]}), mock.patch("workshop.sources.run", fake):
            source.move("3", "merged")
        self.assertIn(("gh", "issue", "edit", "3", "--add-label", "ai-merged", "--remove-label", "ai-review"), calls)
        self.assertEqual(calls[-1], ("gh", "issue", "close", "3"))


class QueuedAt(unittest.TestCase):
    def github(self, *nodes):
        source = GitHubSource(Path("/r"), "ai")
        with mock.patch.object(source, "_history", return_value=({"timelineItems": {"nodes": list(nodes)}}, "me")):
            return source.queued_at("3")

    def jira(self, *entries):
        source = JiraSource("etl", "ai", [], {"base_url": "https://x.test/", "email": "a@b", "token": "t"})
        with mock.patch.object(source, "_history", return_value=list(entries)):
            return source.queued_at("DE-1")

    def test_github_gives_the_last_time_your_label_went_on(self):
        def labelled(name, hour):
            return {"__typename": "LabeledEvent", "createdAt": f"2026-11-01T{hour:02}:00:00Z", "label": {"name": name}}

        renamed = {"__typename": "RenamedTitleEvent", "createdAt": "2026-11-01T12:00:00Z"}
        self.assertEqual(self.github(labelled("ai", 8), labelled("ai", 9), labelled("ai-queued", 10), renamed), datetime(2026, 11, 1, 9, tzinfo=UTC).timestamp())
        self.assertIsNone(self.github(labelled("bug", 8)))

    def test_jira_gives_the_last_change_that_added_your_label(self):
        def changed(hour, before, after, field="labels"):
            return {"created": f"2026-11-01T{hour:02}:00:00.000+0000", "items": [{"field": field, "fromString": before, "toString": after}]}

        entries = [changed(8, "", "ai"), changed(9, "etl", "etl ai"), changed(10, "etl ai", "etl ai more"), changed(11, "", "ai", "summary")]
        self.assertEqual(self.jira(*entries), datetime(2026, 11, 1, 9, tzinfo=UTC).timestamp())
        self.assertIsNone(self.jira(changed(8, "", "etl ai-claimed")))


class IssueTimeline(unittest.TestCase):
    def test_every_page_is_read_in_the_repos_own_checkout(self):
        with mock.patch("workshop.sources.run_json", return_value=[[{"event": "a"}], [{"event": "b"}]]) as live:
            self.assertEqual(GitHubSource(Path("/r"), "ai").timeline("3"), [{"event": "a"}, {"event": "b"}])
        live.assert_called_once_with("gh", "api", "repos/{owner}/{repo}/issues/3/timeline", "--paginate", "--slurp", cwd=Path("/r"))


class Helpers(unittest.TestCase):
    def test_slug_makes_a_valid_agent_name(self):
        self.assertEqual(slug("DE-42"), "de-42")
        self.assertEqual(slug("Add JSON!"), "add-json")


if __name__ == "__main__":
    unittest.main()
