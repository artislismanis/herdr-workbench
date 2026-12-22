import isolation  # noqa: F401
import unittest

from test_pack import Repo, section


def twins(first: str, second: str) -> str:
    one, two = ("    def f():\n" + "".join(f"        {call}()\n" for call in calls) for calls in (first, second))
    return f"import sys\n\nif sys.platform == 'win32':\n{one}else:\n{two}"


class MovedTwin(Repo):
    def assert_first_listed(self, old: str, new: str) -> None:
        self.base = self.commit({"app/t.py": old})
        text = self.built({"app/t.py": new})
        self.assertIn("### app/t.py:4 f", section(text, "Changed functions"))

    def test_a_line_moved_to_the_twin(self):
        self.assert_first_listed(twins("ab", "a"), twins("a", "ab"))

    def test_both_twins_cut_so_one_matches_the_other_as_it_was(self):
        self.assert_first_listed(twins("abc", "ab"), twins("ab", "a"))


    def test_a_namesake_further_down_is_removed_as_the_first_is_cut_to_match_it(self):
        def branches(*bodies: str) -> str:
            found = ("    def f():\n" + "".join(f"        {call}()\n" for call in calls) for calls in bodies)
            return "import sys\n\nif sys.platform == 'p0':\n" + "".join(f"{body}elif sys.platform == 'p{at}':\n" for at, body in enumerate(found, 1)) + "    pass\n"

        old = branches("abc", "q", "ab", "z")
        new = old.replace("        c()\n", "").replace("elif sys.platform == 'p2':\n    def f():\n        a()\n        b()\n", "")
        self.assert_first_listed(old, new)


if __name__ == "__main__":
    unittest.main()
