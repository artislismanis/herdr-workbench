import isolation  # noqa: F401
import unittest

import test_properties


class Reads(unittest.TestCase):
    """The `tasks` step loses its work item where one denied command holds all its first reads."""

    texts = test_properties.Prompts.texts
    says = test_properties.Prompts.says

    def test_the_plan_leaves_the_copy_of_the_work_item_closed(self):
        self.says("tasks.md", "Don't open `ticket.json` in any run folder")

    def test_the_plan_reads_each_work_item_in_a_call_of_its_own(self):
        self.says("tasks.md", "Read each work item with the Read tool, by its full path, one file a call", "Do the same for the work items of other plans, each listed as a `Brief`")


if __name__ == "__main__":
    unittest.main()
