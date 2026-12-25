"""A base failure because the code under test isn't there counts as "can't run", in each form the tools print it."""

import isolation  # noqa: F401
import unittest

import test_pre_existing_tests as base

PATCHED = "AttributeError: <module 'a' from '/w/a.py'> does not have the attribute 'rows'"  # by mock.patch
NODE = "  ReferenceError [Error]: rows is not defined"  # by node --test


class NotThere(base.Old):
    def test_the_branch_side_does_not_run_and_no_work_item_is_filed(self):
        for output in (PATCHED, NODE):
            with self.subTest(output):
                self.setUp()
                self.start().raised()
                self.ran(1, output)
                self.assertEqual((len(self.tools.commands), self.by(), self.held()), (1, [{"old": ["F1"]}], []))


if __name__ == "__main__":
    unittest.main()
