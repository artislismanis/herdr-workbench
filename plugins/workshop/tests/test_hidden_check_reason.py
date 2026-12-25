import isolation  # noqa: F401
import unittest

from test_engine_proof_hidden import CODE, ENTRIES, Hidden


class QuotingReason(Hidden):
    writes_notes = True

    def test_a_reason_that_quotes_a_test_stays_out_of_what_the_builder_reads(self):
        quoting = {"line": 3, "reason": f"Left out, as `{CODE.strip()}` sees it."}
        self.both(self.to_proof(entries=[*ENTRIES[:2], quoting]))
        for name in ("proof.md", "evidence.md"):
            text = self.file(name)
            self.assertNotIn(CODE.strip(), text, name)
            self.assertIn("The message reads well.", text, name)


if __name__ == "__main__":
    unittest.main()
