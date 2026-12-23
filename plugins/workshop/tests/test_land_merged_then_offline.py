"""A merge of the tick is logged once GitHub can be read again."""

import isolation  # noqa: F401
import unittest

import test_land
from workshop.merging import finish_merges
from workshop.shell import Offline


class MergedThenOffline(test_land.Lands):
    def test_it_is_logged_once_github_answers(self):
        for waited in (False, True):
            with self.subTest(a_saved_merge=waited):
                self.setUp()
                if waited:
                    self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", test_land.RUNNING))
                    self.tick()
                    self.tools.ci, self.now = test_land.GREEN, self.now + 200
                real, down = self.tools.pr_state, []

                def merge(url, admin, sha):
                    self.tools.pr["state"] = "MERGED"
                    down.append(url)
                    raise Offline("gh couldn't reach GitHub")

                def pr_state(url, fresh=False):
                    if down:
                        raise Offline("gh couldn't reach GitHub")
                    return real(url, fresh=fresh)

                self.tools.merge, self.tools.pr_state = merge, pr_state
                finish_merges(self.engine, self.cfg())
                if not waited:
                    self.tick()
                down.clear()
                for _ in range(2):
                    finish_merges(self.engine, self.cfg())
                    self.tick()
                self.assertEqual((self.tools.notes, [e["pr"] for e in self.kinds("landed_by_tick")]), ([], [test_land.URL]))


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(MergedThenOffline, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
