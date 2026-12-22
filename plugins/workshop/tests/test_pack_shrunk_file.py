import isolation  # noqa: F401
import unittest

from test_pack import Repo, section

from workshop import pack


class Shrunk(Repo):
    def test_a_script_cut_below_the_size_limit_lists_its_function(self):
        self.base = self.commit({"big.sh": "go() {\n  date\n}\n" + "#" * pack.BIG_FILE + "\n"})
        text = self.built({"big.sh": "go() {\n  date -u\n}\n"})
        self.assertIn("go", section(text, "Changed functions"))

    def test_a_script_grown_past_the_limit_keeps_the_callers_of_what_it_lost(self):
        self.base = self.commit({"big.sh": "go() {\n  date\n}\n", "use.sh": "go\n"})
        text = self.built({"big.sh": "#" * pack.BIG_FILE + "\n"})
        self.assertIn("use.sh:", section(text, "Callers"))


if __name__ == "__main__":
    unittest.main()
