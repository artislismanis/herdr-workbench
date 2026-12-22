import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.sources import GitHubSource  # noqa: E402


class FollowUpLabelCase(unittest.TestCase):
    def test_github_drops_a_label_a_follow_up_asks_for_in_another_case(self):
        source = GitHubSource.__new__(GitHubSource)
        source.repo, source.label = ".", "ai"
        with mock.patch("workshop.sources.run", return_value="https://github.com/o/r/issues/9\n") as run:
            source.hand_on_new("x", "", "Grant it", "Grant SELECT.", ["priority"], labels=["Priority", "AI", "dbt"])
        create = next(call.args for call in run.call_args_list if call.args[:3] == ("gh", "issue", "create"))
        self.assertEqual([value for flag, value in zip(create, create[1:]) if flag == "--label"], ["dbt"])
