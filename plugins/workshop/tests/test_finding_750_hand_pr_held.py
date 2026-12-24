"""A PR with no run of its own is held under the name the config gives its repo, as the merge is."""

import isolation  # noqa: F401

import subprocess

import test_board_needs_you_only as needs_you

PR = "https://github.com/o/named-otherwise/pull/927"


class HeldPROpenedByHand(needs_you.Numbered):
    repo_extra = 'second_check = ["medium", "high"]'

    def test_nothing_is_recommended_where_github_has_another_name(self):
        subprocess.run(["git", "init", "-q"], cwd=self.tmp, check=True)
        subprocess.run(["git", "remote", "add", "origin", "https://github.com/o/named-otherwise.git"], cwd=self.tmp, check=True)
        self.pr(927, mine=True, state="approved", repo="named-otherwise", url=PR)
        (self.store.root / "second-checks.json").write_text("{cut", encoding="utf-8")
        (one,) = [one for one in self.decisions() if one["ref"] == PR]
        self.assertIsNone(one["recommendation"]["option"])
