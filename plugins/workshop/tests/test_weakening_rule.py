"""The builder and the reviewers are told of the lines `proof` refuses, in words that come from its own list."""

import isolation  # noqa: F401
import re
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "evals")]

import render  # noqa: E402
from workshop.engine_base import RETHINK, step_prompt  # noqa: E402
from workshop.pipeline import STEPS, load, prompt_text  # noqa: E402
from workshop.proof import WEAKENINGS  # noqa: E402
from workshop.store import Run  # noqa: E402

PROMPTS = ROOT / "workshop" / "prompts"
REVIEWS = ("ai-review.md", "ai-re-review.md", "ai-review-light.md", "ai-re-review-light.md", "independent-review.md", "review-pr.md", "re-review-pr.md")
SENT = re.compile(r'"?goto"?\s*[=:]\s*"(implement|fix-ci|fix-conflict)"[^}\n]*"?prompt"?\s*[=:]\s*"([a-z-]+\.md)"')
RULE = re.compile(r"\b(\w+(?:, \w+)*) or (\w+) added to an existing test")


def kinds(text):
    """Each list of kinds the text gives, as a list of words."""
    return [[*first.split(", "), last] for first, last in RULE.findall(text)]


def steps():
    return tomllib.loads(STEPS.read_text(encoding="utf-8"))["step"]


def built(step, method):
    return step_prompt(Run(repo="", key="7", repo_path="", base="main", pipeline=load("ticket")), step, method, {})


def sent():
    """Each step that builds with every prompt it can get: its own in each pipeline, and those a route or the engine sends it."""
    found = {(id, steps()[id]["prompt"]) for id in ("implement", "fix-ci", "fix-conflict")} | {("implement", RETHINK), ("implement", "rework.md"), ("implement", "fix-finding-test.md")}
    for path in (ROOT / "pipelines").glob("*.toml"):
        step = tomllib.loads(path.read_text(encoding="utf-8")).get("step", {}).get("implement", {})
        found |= {("implement", step["prompt"])} if "prompt" in step else set()
    for path in (STEPS, *(ROOT / "pipelines").glob("*.toml"), *(ROOT / "workshop").rglob("*.py")):
        found |= set(SENT.findall(path.read_text(encoding="utf-8")))
    return sorted(found)


class Rule(unittest.TestCase):
    def told(self, text):
        self.assertEqual(kinds(text), [list(WEAKENINGS)])
        self.assertNotIn("{weakening}", text)

    def test_every_prompt_a_builder_can_be_sent_has_the_rule_and_the_way_round_it(self):
        prompts = sent()
        self.assertLessEqual({"implement.md", "fix.md", "fix-qa.md", "fix-proof.md", "fix-ci.md", "fix-commit.md", "fix-copilot.md", "fix-check.md", "fix-conflict.md", "reply-rework.md"}, {name for _, name in prompts})
        for id, name in prompts:
            with self.subTest(step=id, prompt=name):
                text = built(steps()[id] | {"id": id}, prompt_text(name))
                self.told(text)
                self.assertIn("sends the work back for a skip", text)
                self.assertIn("Use a new test file or a fake clock instead.", text)

    def test_a_prompt_of_your_own_cannot_drop_it(self):
        self.told(built(steps()["implement"] | {"id": "implement"}, "/our-build"))

    def test_a_step_that_builds_nothing_and_a_repos_own_step_are_not_told(self):
        for step in (steps()["tasks"] | {"id": "tasks"}, steps()["implement"] | {"id": "implement", "own": True}):
            self.assertEqual(kinds(built(step, "Do it.")), [])

    def test_each_review_prompt_takes_the_rule_from_the_same_list(self):
        for name in REVIEWS:
            with self.subTest(prompt=name):
                self.assertIn("{weakening}", (PROMPTS / name).read_text(encoding="utf-8"))
                self.told(built({"id": name.removesuffix(".md"), "read_only": True}, prompt_text(name)))

    def test_no_prompt_file_words_its_own_list(self):
        for path in PROMPTS.glob("*.md"):
            text = path.read_text(encoding="utf-8")
            self.assertEqual(kinds(text), [], path.name)
            self.assertNotRegex(text, r"(?i)\bxfail", path.name)

    def test_each_reviewer_keeps_its_own_weight(self):
        for name, weight in (("review-pr.md", "is `blocking:`"), ("re-review-pr.md", "is `blocking:`"), ("ai-review-light.md", "is a test that tests nothing"), ("ai-re-review-light.md", "is a test that tests nothing")):
            self.assertIn(f"added to an existing test {weight}", built({"id": "x"}, prompt_text(name)), name)

    def test_the_evals_fill_it_too(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("implement", "ai-review", "fix-ci"):
                with self.subTest(step=name):
                    self.told(render.render(name, Path(folder), "abc"))
            self.told(render.render_again("ai-review", Path(folder), "abc", "abc", "def"))

    def test_a_change_to_the_list_starts_the_evals_that_hold_the_rule(self):
        for name in ("ai-review", "implement", "walk"):
            workflow = ROOT.parents[1] / ".github" / "workflows" / f"prompt-evals-{name}.yml"
            self.assertIn('- "plugins/workshop/workshop/proof.py"', workflow.read_text(encoding="utf-8"), name)


if __name__ == "__main__":
    unittest.main()
