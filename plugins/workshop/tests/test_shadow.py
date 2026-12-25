import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.pipeline import approvals_source  # noqa: E402
from workshop.shadow import BUILT_IN, Policy, Rule, at_gate, decide, load_policy, past_scores, percentile, score  # noqa: E402

LOW = {"risk": "low", "safe": ["docs"], "confidence": 8}
SMALL = [("app/views.py", 0, 1)]


class Score(unittest.TestCase):
    def of(self, *files):
        return score(list(files), Policy())

    def test_more_lines_and_more_files_score_higher(self):
        self.assertEqual(self.of(("a.py", 3, 2)), 15)
        self.assertGreater(self.of(("a.py", 4, 2)), self.of(("a.py", 3, 2)))
        self.assertGreater(self.of(("a.py", 3, 2), ("b.py", 0, 0)), self.of(("a.py", 3, 2)))

    def test_all_docs_or_all_tests_score_a_quarter(self):
        code = self.of(("a.py", 30, 0))
        self.assertEqual(self.of(("docs/a.md", 30, 0)), code / 4)
        for path in ("tests/a.py", "pkg/test_a.py", "a_test.go", "ui/a.spec.ts", "x.bats"):
            self.assertEqual(self.of((path, 30, 0)), code / 4, path)
        self.assertEqual(self.of(("a.md", 30, 0), ("tests/a.py", 30, 0)), 80)  # a mix is neither
        self.assertEqual(self.of(("docs/conf.py", 30, 0)), code)
        self.assertEqual(self.of(("latest.py", 30, 0)), code)

    def test_a_binary_file_counts_as_a_hundred_lines(self):
        self.assertEqual(self.of(("logo.png", None, None)), 110)

    def test_a_never_auto_path_outscores_the_rest_even_in_tests_or_docs(self):
        for path in ("CLAUDE.md", "tests/test_auth.py"):
            self.assertGreater(self.of((path, 1, 0)), 1000, path)

    def test_an_auth_check_removed_in_one_line_never_scores_low(self):
        auth = [("app/auth/guard.py", 0, 1)]
        self.assertEqual(Policy().never_auto(auth[0][0]), ["auth"])
        self.assertGreater(score(auth, Policy()), self.of(("docs/guide.md", 300, 0)))
        self.assertEqual(decide(Policy(), auth, 0.0, "ticket", LOW)[0], "asks")
        self.assertEqual(decide(Policy(), SMALL, 0.0, "ticket", LOW | {"risk": "high"}), ("asks", ["the reviewer rated the risk high"]))


class Percentile(unittest.TestCase):
    def test_it_needs_ten_past_runs(self):
        self.assertIsNone(percentile(5, [10] * 9))
        self.assertEqual(percentile(5, [10] * 10), 0)

    def test_ties_count_against_it(self):
        self.assertEqual(percentile(10, [10] * 5 + [20] * 5), 50)

    def test_past_scores_take_each_claims_first_handover_but_not_this_one(self):
        def claim(key, *scores, repo="r", never=()):
            return [{"type": "claimed", "repo": repo, "key": key}, *({"type": "shadow", "repo": repo, "key": key, "step": "handover", "score": s, "never_auto": list(never)} for s in scores)]

        gate = {"type": "shadow", "repo": "r", "key": "1", "step": "approve"}
        events = [
            *claim("1", 10, 99),  # a rework counts once
            gate,
            *claim("2", 20, never=["auth.py"]),
            *claim("3", 30, repo="other"),
            *claim("4", 40),  # this run's earlier claim
            *claim("4", 50),  # and the one under way
        ]
        self.assertEqual(past_scores(events, "r", "4"), [10, 40])


class Rules(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def load(self, text):
        file = self.root / "approvals.toml"
        file.write_text(text)
        return load_policy(file)

    def rule(self, verdict="comments", paths='["src/**"]', override=""):
        return f'[[rules]]\npurpose = "Mine"\npaths = {paths}\nverdict = "{verdict}"\n' + (f"override = {override}\n" if override else "")

    def test_globs_match_a_whole_path_whatever_its_case(self):
        for pattern, yes, no in (
            ("*.py", ["a.py", "A.PY"], ["x/a.py", "a.pyc"]),
            ("**/*.py", ["a.py", "x/y/a.py"], ["a.md"]),
            ("src/**", ["src/a", "SRC/x/a"], ["a/src/b", "src"]),
            ("src/*/a", ["src/x/a"], ["src/a", "src/x/y/a"]),
            ("a.b", ["a.b"], ["axb"]),
        ):
            rule = Rule("x", (pattern,), "comments")
            for path in yes:
                self.assertTrue(rule.matches(path), f"{pattern} {path}")
            for path in no:
                self.assertFalse(rule.matches(path), f"{pattern} {path}")

    def test_the_built_in_paths_are_never_auto(self):
        for path in (
            "CLAUDE.md", "REVIEW.md", ".claude/a", ".github/workflows/ci.yml", "CODEOWNERS", ".gitlab-ci.yml", "x/Jenkinsfile", ".circleci/config.yml", ".buildkite/p.yml", "azure-pipelines.yml",
            "app/auth/guard.py", "authors.py", "web/Login.tsx", "session_store.go", "permissions/a.py", "billing.py", "payments/a.py", "invoice.rb", "db/migrations/1.sql",
            "plugins/workshop/workshop/prompts/ai-review.md", "plugins/workshop/lead-chat.md", "pipelines/ticket.toml", "plugins/workshop/steps.toml",
        ):
            self.assertTrue(Policy().never_auto(path), path)
        for path in ("app/views.py", "docs/guide.md", "steps.py"):
            self.assertFalse(Policy().never_auto(path), path)

    def test_files_that_set_checks_are_never_auto(self):
        for path in (
            "pytest.ini", "tox.ini", ".coveragerc", "tests/conftest.py", "mypy.ini", "ruff.toml", ".flake8", "noxfile.py",
            "playwright.config.ts", "cypress.config.js", "karma.conf.js", ".mocharc.yml", "vitest.workspace.ts", ".nycrc.json", ".c8rc", "codecov.yaml", ".codecov.yml", ".codecov.yaml",
            ".ruff.toml", "pyrightconfig.json", ".pylintrc", "pylintrc", ".golangci.toml", ".golangci.json", "biome.json", "web/biome.jsonc",
            ".pre-commit-config.yaml", ".pre-commit-config.yml", ".travis.yml", "bitbucket-pipelines.yml",
            "jest.config.js", "web/vitest.config.ts", ".eslintrc.json", "eslint.config.mjs", "tsconfig.json", "tsconfig.build.json", ".golangci.yml", ".golangci.yaml", "codecov.yml",
            ".github/workflows/ci.yml", ".circleci/config.yml", ".gitlab-ci.yml", "Jenkinsfile", "azure-pipelines.yml",
        ):
            self.assertIn("files that set checks", Policy().never_auto(path), path)
        for path in ("tests/test_views.py", "docs/pytest.md", "package.json", "pyproject.toml", "setup.cfg"):
            self.assertNotIn("files that set checks", Policy().never_auto(path), path)
        self.assertIn("files that set rules", Policy().never_auto(".pre-commit-config.yaml"))

    def test_a_run_s_checked_paths_set_checks_too(self):
        files = [("pyproject.toml", 1, 0)]
        self.assertLess(score(files, Policy().with_checks([])), 1000)
        checked = Policy().with_checks(["pyproject.toml"])
        self.assertEqual(checked.never_auto("pyproject.toml"), ["files that set checks"])
        self.assertGreater(score(files, checked), 1000)
        self.assertEqual(Policy(error="broken").with_checks([]).error, "broken")

    def test_the_strictest_rule_wins(self):
        policy = self.load(self.rule("approves") + self.rule(override="{ percentile = 3 }") + self.rule(override="{ confidence = 10 }"))
        files = [("src/a.py", 1, 0)]
        self.assertEqual(decide(policy, files, 3, "ticket", LOW | {"confidence": 10}), ("passes", []))
        self.assertEqual(len(decide(policy, files, 4, "ticket", LOW | {"confidence": 9})[1]), 2)
        strict = self.load(self.rule("approves") + self.rule())
        self.assertEqual(decide(strict, files, 0, "ticket", LOW), ("asks", ["never_auto: src/a.py (Mine)"]))
        self.assertGreater(score(files, strict), 1000)

    def test_your_file_cant_loosen_a_built_in(self):
        policy = self.load(self.rule("approves", '["**"]') + self.rule(paths='["app/auth/**"]', override="{ percentile = 100, confidence = 1 }"))
        self.assertEqual(policy.error, "")
        self.assertEqual(decide(policy, [("app/auth/a.py", 1, 0)], 0, "ticket", LOW)[0], "asks")
        looser = self.load(self.rule(override="{ percentile = 100, confidence = 1 }"))
        self.assertEqual(len(decide(looser, [("src/a.py", 1, 0)], 6, "ticket", LOW | {"confidence": 7})[1]), 2)

    def test_a_file_that_doesnt_load_asks_and_says_why(self):
        for text in (
            "not toml [", '[[rule]]\npurpose = "typo"\n', "rules = 1\n", self.rule("allows"), self.rule(paths="[]"), self.rule(paths='["src/"]'),
            self.rule(paths='["/src/**"]'), self.rule(paths='["*.{js,ts}"]'), self.rule() + "overide = 1\n", self.rule(override="{}"),
            self.rule(override="{ percentile = 101 }"), self.rule(override="{ confidence = 8.5 }"), '[[rules]]\npaths = ["a"]\nverdict = "comments"\n',
        ):
            verdict, why = decide(self.load(text), SMALL, 0, "ticket", LOW)
            self.assertEqual((verdict, "didn't load" in why[0]), ("asks", True), text)
        self.assertTrue(load_policy(self.root / "missing.toml").error)
        self.assertEqual(load_policy(None), Policy(BUILT_IN))

    def test_the_file_is_the_first_beside_the_prompt_folders(self):
        repo = self.root / "repo"
        self.assertIsNone(approvals_source(repo, "nobody"))
        (repo / ".workshop").mkdir(parents=True)
        (repo / ".workshop" / "approvals.toml").write_text("")
        self.assertEqual(approvals_source(repo, "nobody"), repo / ".workshop" / "approvals.toml")


class Decide(unittest.TestCase):
    def test_all_of_it_in_order_passes(self):
        self.assertEqual(decide(Policy(), SMALL, 5, "ticket", LOW), ("passes", []))

    def test_each_condition_alone_makes_it_ask(self):
        for change in (
            {"files": [("auth.py", 1, 0)]},
            {"files": []},
            {"policy": Policy(rules=())},
            {"policy": Policy(error="broken")},
            {"ranked": None},
            {"ranked": 5.1},
            {"reviewer": None},
            {"reviewer": LOW | {"risk": "medium"}},
            {"reviewer": LOW | {"safe": []}},
            {"reviewer": LOW | {"confidence": 7}},
        ):
            given = {"policy": Policy(), "files": SMALL, "ranked": 5, "source": "ticket", "reviewer": LOW} | change
            verdict, why = decide(**given)
            self.assertEqual((verdict, len(why)), ("asks", 1), change)

    def test_every_reason_is_listed(self):
        why = decide(Policy(), [("auth.py", 1, 0)], 90, "ticket", {"risk": "high", "safe": [], "confidence": 2})[1]
        self.assertEqual(len(why), 5)

    def test_each_source_has_its_bar(self):
        for source, bar in (("deps", 20), ("docs", 20), ("backlog", 20), ("ticket", 5), ("logs", 5)):
            self.assertEqual(decide(Policy(), SMALL, bar, source, LOW)[0], "passes", source)
            self.assertEqual(decide(Policy(), SMALL, bar + 1, source, LOW)[0], "asks", source)

    def test_only_a_small_or_unsized_work_item_can_pass(self):
        for size in ("S", ""):
            self.assertEqual(decide(Policy(), SMALL, 5, "ticket", LOW, size), ("passes", []))
        for size in ("M", "L"):
            self.assertEqual(decide(Policy(), SMALL, 5, "ticket", LOW, size), ("asks", [f"it's sized {size}, and only S is a candidate"]))

    def test_a_gate_goes_by_the_source_alone(self):
        self.assertEqual((at_gate("ticket")[0], at_gate("docs")), ("asks", ("passes", [])))


if __name__ == "__main__":
    unittest.main()
