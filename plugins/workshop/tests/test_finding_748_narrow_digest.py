import isolation  # noqa: F401

from board_fakes import joined
from test_shipped import PR, Case, delivery, event


class NarrowDigest(Case):
    def test_a_phone_wide_digest_keeps_the_cost_and_each_reverted_pr(self):
        events = [*delivery("1163", 1169, usd=12.34), *delivery("1162", 1170), *delivery("3", 3), event("reverted", "1163", pr=PR.format(1169)), event("reverted", "1162", pr=PR.format(1170))]
        self.log(*({**e, "repo": "herdr-workshop"} for e in events))
        lines = self.board().lines(56)
        digest = joined(lines[: [line.text for line in lines].index("")])
        for wanted in ("$12.34", "#1169", "#1170"):
            self.assertIn(wanted, digest)
