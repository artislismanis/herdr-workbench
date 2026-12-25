import isolation  # noqa: F401

from board_fakes import run
from test_shipped import PR, Case, delivery, event

REPO = "data-platform-pipelines-and-exports"
WIDTHS = range(52, 81)


class OneRule(Case):
    def put(self, *events):
        self.log(*({**e, "repo": REPO} for e in events))

    def found(self, width, text):
        return next(line for line in self.view(width) if text in line)

    def test_a_title_takes_only_the_room_the_name_leaves(self):
        self.put(*delivery("DATA-1234", 1234))
        bare = {width: self.found(width, "$1.00   1r") for width in WIDTHS}
        one = run("DATA-1234", "finished", landed="merged", pr=PR.format(1234))
        one.repo = REPO
        self.store.save(one)
        (self.store.files(one) / "work-item.md").write_text("# DATA-1234: Add the filter\n", encoding="utf-8")
        for width in WIDTHS:
            with self.subTest(width=width):
                titled = self.found(width, "$1.00   1r")
                name = bare[width].partition("$")[0].rstrip()
                self.assertTrue(name.endswith("/DATA-1234 #1234"), name)
                self.assertTrue(titled.startswith(f"{name} "), titled)

    def test_the_dearest_line_keeps_the_work_item(self):
        self.put(*delivery("DATA-1234", 1234), *delivery("DATA-1235", 1235), *delivery("DATA-1236", 1236, usd=123.45))
        for width in WIDTHS:
            with self.subTest(width=width):
                self.assertRegex(self.found(width, "Dearest"), r"/DATA-1236( |$)")

    def test_the_reverted_line_cuts_no_pr_number(self):
        for n in range(1240, 1252):
            self.put(*delivery(f"DATA-{n}", n), event("reverted", f"DATA-{n}", pr=PR.format(n)))
        for width in WIDTHS:
            with self.subTest(width=width):
                self.assertNotRegex(self.found(width, "Reverted"), r"#\d*…")
