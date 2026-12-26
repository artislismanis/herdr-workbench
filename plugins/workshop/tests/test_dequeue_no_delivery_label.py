import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.shell import ToolError  # noqa: E402
from workshop.sources import GitHubSource, PrepareSource  # noqa: E402


def gh(*argv, **_):
    if "--remove-label" in argv:
        raise ToolError("gh issue failed: 'ai' not found")
    return ""


class DequeueWithNoDeliveryLabel(unittest.TestCase):
    def test_taking_an_issue_out_of_the_queue_works_where_the_repo_has_no_delivery_label(self):
        inner = GitHubSource(Path("/repo"), "ai")
        with mock.patch.object(inner, "labels", return_value=["size-s"]), mock.patch("workshop.sources.run", side_effect=gh):
            PrepareSource(inner, {}).dequeue("prep-3")
