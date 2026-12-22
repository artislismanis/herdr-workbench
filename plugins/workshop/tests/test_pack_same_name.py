import isolation  # noqa: F401
import unittest

from test_pack import Repo, section

PROPERTY = "class C:\n    @property\n    def v(self):\n        return self._v\n\n    @v.setter\n    def v(self, value):\n        self._v = value\n"


class SameName(Repo):
    def test_a_getter_is_not_listed_when_only_its_setter_changed(self):
        self.base = self.commit({"app/c.py": PROPERTY})
        said = section(self.built({"app/c.py": PROPERTY.replace("= value", "= value + 1")}), "Changed functions")
        self.assertIn("### app/c.py:6 C.v", said)
        self.assertNotIn("### app/c.py:2 C.v", said)


if __name__ == "__main__":
    unittest.main()
