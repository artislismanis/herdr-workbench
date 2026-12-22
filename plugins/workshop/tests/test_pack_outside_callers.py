import isolation  # noqa: F401
import unittest

from test_pack import CHANGE, Repo, section

CALL = "python3 -c 'from app.money import total; total([1])'\n"
SCRIPT = "#!/usr/bin/env python3\nfrom app.money import total\nprint(total([1]))\n"


class OutsideCallers(Repo):
    def test_callers_and_tests_outside_py_files_are_listed(self):
        self.base = self.commit({"bin/report": SCRIPT, "run.sh": CALL, "tests/money.bats": CALL})
        text = self.built({"app/money.py": CHANGE["app/money.py"]})
        self.assertIn("bin/report:", section(text, "Callers"))
        self.assertIn("run.sh:", section(text, "Callers"))
        self.assertIn("tests/money.bats:", section(text, "Tests that name a changed function"))

    def test_a_cmake_file_that_runs_a_changed_script_is_a_caller(self):
        self.base = self.commit({"CMakeLists.txt": "add_custom_target(d COMMAND ./deploy.sh)\n"})
        text = self.built({"deploy.sh": CHANGE["deploy.sh"]})
        self.assertIn("CMakeLists.txt:", section(text, "Callers"))


if __name__ == "__main__":
    unittest.main()
