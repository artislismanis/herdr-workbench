import isolation  # noqa: F401
import re
import unittest
from pathlib import Path

import test_properties

ROOT = Path(__file__).resolve().parents[3]
PAGE = ROOT / "docs" / "how-to" / "run-an-experiment.md"


def asked() -> list[str]:
    """The parts the `tasks` prompt asks for, as it names them."""
    said = re.search(r"a bullet each for the (.+?)\.", (ROOT / "plugins/workshop/workshop/prompts/tasks.md").read_text(encoding="utf-8"))
    return re.split(r", | and ", said[1]) if said else []


class Experiments(unittest.TestCase):
    texts = test_properties.Prompts.texts
    says = test_properties.Prompts.says

    def test_the_plan_of_a_change_to_workshop_states_its_experiment(self):
        self.says("tasks.md", "the repo of workshop itself", "its prompts, the model a step runs on, its steps or its board", "`## Experiment` section", "`docs/how-to/run-an-experiment.md`", "a bullet each for the story, hypothesis, measure, test and bar", "set before any run")

    def test_the_ask_blocks_no_run_and_plans_no_paid_one(self):
        self.says("tasks.md", "A missing hypothesis alone never blocks a run", "No other work item gets the section", "Nor does a bug fix that only restores documented behaviour", "no leave to run it or to plan it into the build")

    def test_the_template_of_the_page_has_the_parts_the_prompt_asks_for(self):
        template = re.search(r"^```markdown\n## Experiment\n(.*?)^```", PAGE.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(template)
        self.assertEqual([name.lower() for name in re.findall(r"^- (\w+):", template[1], re.MULTILINE)], asked())
        self.assertEqual(asked(), ["story", "hypothesis", "measure", "test", "bar"])

    def test_the_page_is_listed_wherever_a_reader_looks(self):
        for index, link in (("docs/index.md", "how-to/run-an-experiment.md"), ("docs/how-to/index.md", "run-an-experiment.md"), ("plugins/workshop/README.md", "../../docs/how-to/run-an-experiment.md")):
            with self.subTest(index=index):
                self.assertIn(f"]({link})", (ROOT / index).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
