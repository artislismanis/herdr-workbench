import isolation  # noqa: F401
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.shell import ToolError  # noqa: E402
from workshop.sources import GitHubSource, PrepareSource  # noqa: E402


class Issue:
    """A GitHub work item with its labels, as `gh` changes them."""

    def __init__(self, *labels: str, refusal: str = "") -> None:
        self.labels, self.refusal, self.removed = list(labels), refusal, []

    def gh(self, *argv, **_):
        name = argv[argv.index("--remove-label") + 1]
        if self.refusal:
            raise ToolError(self.refusal)
        self.removed.append(name)
        self.labels.remove(name)
        return ""


def dequeue(issue: Issue, times: int = 1, label: str = "ai") -> None:
    inner = GitHubSource(Path("/repo"), label)
    with mock.patch.object(inner, "labels", side_effect=lambda _: list(issue.labels)), mock.patch("workshop.sources.run", side_effect=issue.gh):
        for _ in range(times):
            PrepareSource(inner, {}).dequeue("prep-3")


class Dequeue(unittest.TestCase):
    def test_the_delivery_label_is_removed(self):
        issue = Issue("size-s", "ai")
        dequeue(issue)
        self.assertEqual((issue.removed, issue.labels), (["ai"], ["size-s"]))

    def test_another_case_is_removed_under_the_name_on_the_work_item(self):
        issue = Issue("AI")
        dequeue(issue)
        self.assertEqual(issue.removed, ["AI"])

    def test_a_label_the_repo_no_longer_has_is_done(self):
        dequeue(Issue("ai", refusal="gh issue failed: 'ai' not found"))

    def test_any_other_failure_still_raises(self):
        for refusal in ("gh issue failed: HTTP 502", "gh issue failed: issue not found", "gh issue failed: 'size-s' not found"):
            with self.subTest(refusal), self.assertRaisesRegex(ToolError, refusal):
                dequeue(Issue("ai", refusal=refusal))

    def test_a_second_call_removes_nothing(self):
        random_labels = random.Random(1319)
        names = ["ai", "AI", "Ai", "ai-claimed", "size-s", "bug", "risk-low"]
        for _ in range(200):
            issue = Issue(*random_labels.sample(names, random_labels.randint(0, len(names))))
            kept = [name for name in issue.labels if name.lower() != "ai"]
            dequeue(issue)
            removed = list(issue.removed)
            dequeue(issue)
            self.assertEqual((issue.labels, issue.removed), (kept, removed))


if __name__ == "__main__":
    unittest.main()
