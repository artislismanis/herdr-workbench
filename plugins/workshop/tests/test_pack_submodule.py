import isolation  # noqa: F401
import unittest

from test_pack import CHANGE, Repo


class Submodule(Repo):
    def link(self, commit):
        self.git("update-index", "--add", "--cacheinfo", f"160000,{commit},vendor")
        self.git("commit", "-qm", "x")
        return self.git("rev-parse", "HEAD^{tree}")

    def test_a_bumped_submodule_still_gives_a_pack(self):
        before = self.link("1" * 40)
        self.write({"app/money.py": CHANGE["app/money.py"]})
        self.git("add", "app/money.py")
        self.base, after = before, self.link("2" * 40)

        from workshop import pack

        self.assertIn("### app/money.py:5 total", pack.build(self.work, before, after))


if __name__ == "__main__":
    unittest.main()
