import isolation  # noqa: F401
import unittest

import test_properties
from workshop.pipeline import contract_text


class Reads(unittest.TestCase):
    """The `tasks` step loses its work item where one denied command holds all its first reads."""

    texts = test_properties.Prompts.texts
    says = test_properties.Prompts.says

    def test_the_plan_leaves_the_copy_of_the_work_item_closed(self):
        self.says("tasks.md", "Don't open `ticket.json` in any run folder")

    def test_the_plan_reads_each_work_item_in_a_call_of_its_own(self):
        self.says("tasks.md", "Read each work item with the Read tool, by its full path, one file a call", "Do the same for the work items of other plans, each listed as a `Work item`")


class OneName(unittest.TestCase):
    def test_the_prompts_name_a_work_item_one_way(self):
        for name in ("tasks.md", "plan-clash.md", "weigh-clash.md", "proposals.md"):
            with self.subTest(prompt=name):
                text = contract_text(name)
                self.assertIn("work item", text)
                self.assertNotRegex(text.replace("ticket.json", "").replace('{"ticket": ', ""), r"(?i)(?<![a-z])(ticket|brief)s?(?![a-z])")


if __name__ == "__main__":
    unittest.main()
