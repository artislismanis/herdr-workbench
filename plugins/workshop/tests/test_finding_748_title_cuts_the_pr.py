import isolation  # noqa: F401

from board_fakes import run
from test_shipped import PR, Case, delivery

REPO = "data-platform-pipelines-and-exports"


class TitleKeepsThePr(Case):
    def test_a_title_does_not_cut_the_pr_number(self):
        one = run("DATA-1234", "finished", landed="merged", pr=PR.format(1234))
        one.repo = REPO
        self.store.save(one)
        (self.store.files(one) / "work-item.md").write_text("# DATA-1234: Add the filter\n", encoding="utf-8")
        self.log(*({**e, "repo": REPO} for e in delivery("DATA-1234", 1234)))
        for width in (55, 56, 60):
            found = [line for line in self.view(width) if "$1.00   1r" in line]
            self.assertIn("/DATA-1234 #1234", found[0], width)
